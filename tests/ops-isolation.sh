#!/usr/bin/env bash
# Check that ops cannot reach the service containers, chall-manager or the registry,
# but can reach CTFd and the challenge instances. Run on the installed VM: sudo tests/ops-isolation.sh
set -u
[ "$(id -u)" -eq 0 ] || { echo "Run as root: sudo $0" >&2; exit 1; }
fail=0
open_as() { sudo -u "$1" timeout 3 bash -c "</dev/tcp/$2/$3" 2>/dev/null; }
expect() { # $1 = open|closed for ops, $2 = host, $3 = port, $4 = label
  local got=closed
  open_as ops "$2" "$3" && got=open
  if [ "$got" = "$1" ]; then echo "ok   ops $4 $2:$3 $got"; else echo "FAIL ops $4 $2:$3 $got, want $1"; fail=1; fi
}
# closed for ops but open for root, so "closed" means filtered, not down
blocked() {
  open_as root "$1" "$2" || { echo "FAIL root $3 $1:$2 unreachable, cannot test"; fail=1; return; }
  expect closed "$@"
}
ips() { docker inspect -f '{{range .NetworkSettings.Networks}}{{.IPAddress}} {{end}}' "$1"; }

for svc in ctfd:8000 ctfd-db:3306 ctfd-redis:6379 chall-manager:8080 registry:5000 api:8000 app-db:5432 web:3000; do
  name=${svc%:*} port=${svc#*:}
  c=$(docker ps -q -f label=com.docker.compose.project=challsmith -f label=com.docker.compose.service="$name")
  [ -n "$c" ] || { echo "FAIL $name is not running"; fail=1; continue; }
  for ip in $(ips "$c"); do blocked "$ip" "$port" "$name"; done
done
blocked 127.0.0.1 5000 registry
expect open 127.0.0.1 8000 ctfd
blocked 127.0.0.1 3000 web
open_as aps 127.0.0.1 3000 && echo "ok   aps web 127.0.0.1:3000 open" || { echo "FAIL aps web 127.0.0.1:3000 closed"; fail=1; }

# default deny: ops cannot reach the internet. Per target root must connect (so "closed" means filtered, not offline)
# and ops must fail fast (< 1 s), which proves reject, not drop.
ext=0
for t in 1.1.1.1:443 8.8.8.8:53; do
  h=${t%:*} p=${t#*:}
  open_as root "$h" "$p" || continue
  ext=1
  s0=$(date +%s%N); expect closed "$h" "$p" external; ms=$(( ($(date +%s%N) - s0) / 1000000 ))
  if [ "$ms" -lt 1000 ]; then echo "ok   ops external $h:$p failed fast (${ms} ms)"; else echo "FAIL ops external $h:$p took ${ms} ms, drop instead of reject?"; fail=1; fi
done
[ "$ext" = 1 ] || echo "note: no internet, external check skipped"

# defense in depth: the host's own non-loopback address must not reach the web app or the registry either.
# Those ports bind 127.0.0.1, so nothing listens on $hip; where the port is free there, start a temporary root
# listener so the check can fail: root must connect (positive control), ops must not.
hip=$(ip -4 -o addr show scope global | awk '$2 !~ /^(docker0|br-|veth|chal-)/ {sub("/.*","",$4); print $4; exit}')
hdir=$(mktemp -d)
chmod 755 "$hdir"
hpids=
lis_clean() {
  if [ -n "${lport:-}" ]; then
    pkill -u ops -f "http.server $lport" 2>/dev/null
  fi
  if [ -n "${rs_ops_port:-}" ]; then
    pkill -u ops -f "http.server $rs_ops_port" 2>/dev/null
  fi
  if [ -n "$hpids" ]; then
    kill $hpids 2>/dev/null
  fi
  rm -rf "${ldir:-}" "$hdir"
}
trap lis_clean EXIT
if [ -n "$hip" ]; then
  for p in 3000 5000; do
    # taken = a listener on $hip or on a wildcard address
    # the local address field is compared exactly, so the dots in $hip are not regex wildcards
    if ss -ltnH "sport = :$p" | awk -v a="$hip:$p" -v w="0.0.0.0:$p" -v s="*:$p" -v v6="[::]:$p" \
        '$4 == a || $4 == w || $4 == s || $4 == v6 { found = 1 } END { exit !found }'; then
      if open_as root "$hip" "$p"; then
        expect closed "$hip" "$p" "host-address (defense in depth)"
      else
        echo "FAIL root cannot reach $hip:$p, cannot test"
        fail=1
      fi
      continue
    fi
    python3 -m http.server "$p" --bind "$hip" --directory "$hdir" >/dev/null 2>&1 &
    hpids="$hpids $!"
    sleep 1
    if open_as root "$hip" "$p"; then
      expect closed "$hip" "$p" "host-address (root listener open)"
    else
      echo "FAIL root cannot reach its own listener on $hip:$p, cannot test"
      fail=1
    fi
  done
else
  echo "note: no global IPv4 address, host-address check skipped"
fi

# loopback stays open for ops: a listener on a free port below Docker's ephemeral range (Burp's proxy and browser use such ports)
ldir=$(mktemp -d)
lport=
for _ in $(seq 20); do
  c=$((20000 + RANDOM % 12000))
  ss -ltn "sport = :$c" | grep -q LISTEN || { lport=$c; break; }
done
if [ -z "$lport" ]; then echo "FAIL no free port for the loopback listener"; fail=1
else
  chmod 755 "$ldir"
  trap lis_clean EXIT
  sudo -u ops python3 -m http.server "$lport" --bind 127.0.0.1 --directory "$ldir" >/dev/null 2>&1 &
  sleep 1
  # the server must really be up (ss sees it listening), else a bind failure could be a false pass or a false fail
  if ss -ltn "sport = :$lport" | grep -q LISTEN; then expect open 127.0.0.1 "$lport" loopback-listener
  else echo "FAIL loopback listener did not start on $lport"; fail=1; fi
fi

# ops must not answer on the web app, registry and CTFd ports. Compose binds them on 127.0.0.1 only, so [::1] is free:
# a listener there is up (ss shows it), and root's connection is refused only if the firewall rejects ops' replies
if ! ip -6 addr show dev lo | grep -q 'inet6 ::1/'; then
  echo "note: lo has no ::1 (IPv6 disabled), the [::1] listener checks are skipped"
else
  for p in 3000 5000 8000; do
    sudo -u ops python3 -m http.server "$p" --bind ::1 --directory "$ldir" >/dev/null 2>&1 &
    sleep 1
    if ! ss -ltnH "sport = :$p" | grep -q '\[::1\]'; then
      echo "FAIL ops listener did not start on [::1]:$p, cannot test"; fail=1
    elif open_as root ::1 "$p"; then
      echo "FAIL ops serves [::1]:$p"; fail=1
    else
      echo "ok   ops cannot serve [::1]:$p"
    fi
    pkill -u ops -f "http.server $p" 2>/dev/null || true
  done
fi

# instance networks: a container on a challenge-* network must not reach any platform service
iso_clean() {
  docker rm -f challenge-isocheck-c challenge-isocheck-ctl challenge-isocheck-srv challenge-isocheck-p3000 challenge-isocheck-p5000 >/dev/null 2>&1
  docker network rm challenge-isocheck >/dev/null 2>&1
}
iso_clean
trap 'iso_clean; lis_clean' EXIT
IMG=${ISOCHECK_IMAGE:-alpine:latest}
iso_ok=1
# the chal- bridge name puts the probe network under the instance firewall, like a real instance;
# --dns and --dns-opt make the probe resolve names the way a scenario container does;
# -ctl sits on Docker's default bridge, which the instance rules do not match, so it is the "open" control;
# srv uses nc -k so it never has a respawn gap that would look like a closed port
if ! docker network create -o com.docker.network.bridge.name=chal-isocheck challenge-isocheck >/dev/null \
  || ! docker run -d --name challenge-isocheck-srv --network challenge-isocheck "$IMG" \
    nc -lk -p 9999 -e cat >/dev/null \
  || ! docker run -d --name challenge-isocheck-c --network challenge-isocheck --dns 127.0.0.1 --dns-opt timeout:1 --dns-opt attempts:1 "$IMG" sleep infinity >/dev/null \
  || ! docker run -d --name challenge-isocheck-ctl --network bridge "$IMG" sleep infinity >/dev/null; then
  echo "FAIL cannot start the challenge-isocheck containers"
  fail=1
  iso_ok=0
fi
if [ "$iso_ok" = 1 ]; then
  sleep 1
  # positive control: the same nc command must reach a listener on the same network, else "blocked" proves nothing
  if docker exec challenge-isocheck-c nc -z -w 3 $(ips challenge-isocheck-srv) 9999 >/dev/null 2>&1; then
    echo "ok   instance network control: probe reaches a listener on its own network"
  else echo "FAIL instance network control: probe cannot reach a listener on its own network"; fail=1; iso_ok=0; fi
fi
if [ "$iso_ok" = 1 ]; then
  # not timed like the egress checks below: Docker's own isolation may drop these before the instance rules reject them
  for svc in ctfd:8000 chall-manager:8080 ctfd-redis:6379 ctfd-db:3306 api:8000 app-db:5432 web:3000 registry:5000; do
    name=${svc%:*} port=${svc#*:}
    c=$(docker ps -q -f label=com.docker.compose.project=challsmith -f label=com.docker.compose.service="$name")
    [ -n "$c" ] || { echo "FAIL $name is not running (instance network check)"; fail=1; continue; }
    for ip in $(ips "$c"); do
      docker exec challenge-isocheck-c true 2>/dev/null || { echo "FAIL probe container is not running"; fail=1; break 2; }
      if docker exec challenge-isocheck-c nc -z -w 3 "$ip" "$port" 2>/dev/null; then echo "FAIL instance network reaches $name $ip:$port"; fail=1
      else echo "ok   instance network blocked from $name $ip:$port"; fi
    done
  done
fi

# instance egress: what a container on a chal-* network may reach. Every "closed" has a control that is open
# (the -ctl container or root on the host), else the check prints a note and is skipped.
probe_reaches() { docker exec challenge-isocheck-c nc -z -w 3 "$1" "$2" >/dev/null 2>&1; }
control_reaches() { docker exec challenge-isocheck-ctl nc -z -w 3 "$1" "$2" >/dev/null 2>&1; }

# the rules reject, so a blocked probe fails at once; one that takes longer ran into its timeout (a drop or a hang)
failed_fast() { # $1 = what was blocked, $2 = start time from date +%s%N
  local ms=$(( ($(date +%s%N) - $2) / 1000000 ))
  if [ "$ms" -le 2000 ]; then
    echo "ok   $1 (${ms} ms)"
  else
    echo "FAIL $1 only after ${ms} ms, drop or hang instead of reject?"
    fail=1
  fi
}

instance_must_not_reach() { # $1 = label, $2 = host, $3 = port
  local s0
  s0=$(date +%s%N)
  if probe_reaches "$2" "$3"; then
    echo "FAIL instance reaches $1 $2:$3"
    fail=1
  else
    failed_fast "instance blocked from $1 $2:$3" "$s0"
  fi
}

instance_must_reach() { # $1 = label, $2 = host, $3 = port
  if probe_reaches "$2" "$3"; then
    echo "ok   instance reaches $1 $2:$3"
  else
    echo "FAIL instance cannot reach $1 $2:$3"
    fail=1
  fi
}

check_external() {
  local ip
  ip=$(getent ahostsv4 github.com | awk '{print $1; exit}')
  if [ -z "$ip" ]; then
    echo "note: the host cannot resolve github.com, external check skipped"
    return
  fi
  if ! control_reaches "$ip" 443; then
    echo "note: control container cannot reach github.com $ip:443, external check skipped"
    return
  fi
  instance_must_not_reach github.com "$ip" 443
}

check_gateway_sshd() {
  if [ -z "$iso_gw" ]; then
    echo "note: no gateway address for challenge-isocheck, sshd check skipped"
    return
  fi
  if ! open_as root "$iso_gw" 22; then
    echo "note: root cannot reach $iso_gw:22 (no sshd on the host?), sshd check skipped"
    return
  fi
  instance_must_not_reach "bridge gateway sshd" "$iso_gw" 22
}

free_port() {
  local candidate
  for _ in $(seq 20); do
    candidate=$((20000 + RANDOM % 12000))
    if ! ss -ltn "sport = :$candidate" | grep -q LISTEN; then
      echo "$candidate"
      return 0
    fi
  done
  return 1
}

# a reverse shell calls back to a port on the VM address, opened by root or by ops: both must stay reachable
check_reverse_shell() {
  local root_port ops_port
  if [ -z "$hip" ]; then
    echo "note: no global IPv4 address, reverse shell check skipped"
    return
  fi
  if ! root_port=$(free_port); then
    echo "FAIL no free port for the root listener"
    fail=1
    return
  fi
  python3 -m http.server "$root_port" --bind "$hip" --directory "$hdir" >/dev/null 2>&1 &
  hpids="$hpids $!"
  sleep 1
  if ! ops_port=$(free_port); then
    echo "FAIL no free port for the ops listener"
    fail=1
    return
  fi
  rs_ops_port=$ops_port
  sudo -u ops python3 -m http.server "$ops_port" --bind "$hip" --directory "$hdir" >/dev/null 2>&1 &
  sleep 1
  for entry in "root:$root_port" "ops:$ops_port"; do
    if open_as root "$hip" "${entry#*:}"; then
      instance_must_reach "${entry%:*} listener" "$hip" "${entry#*:}"
    else
      echo "FAIL ${entry%:*} listener did not start on $hip:${entry#*:}, cannot test"
      fail=1
    fi
  done
}

# nothing listens on these ports for the VM address or the gateway (they bind 127.0.0.1), so there is no control
check_platform_ports() {
  local host port
  for host in "$hip" "$iso_gw"; do
    [ -n "$host" ] || continue
    for port in 8000 3000 5000; do
      instance_must_not_reach "platform service" "$host" "$port"
    done
  done
}

resolves_in() { # $1 = container, $2 = name, $3 = optional DNS server to ask directly
  timeout 5 docker exec "$1" nslookup "$2" ${3:+"$3"} 2>/dev/null | grep -q '^Name:'
}

dns_must_fail() { # $1 = label, $2 = optional DNS server
  local s0
  if ! resolves_in challenge-isocheck-ctl github.com ${2:+"$2"}; then
    echo "note: control container cannot resolve github.com via $1, DNS check skipped"
    return
  fi
  s0=$(date +%s%N)
  if resolves_in challenge-isocheck-c github.com ${2:+"$2"}; then
    echo "FAIL instance resolves github.com via $1"
    fail=1
  else
    failed_fast "instance cannot resolve github.com via $1" "$s0"
  fi
}

# challenge code resolves through the C library (musl), which waits for its timeout on a SERVFAIL
# unless the resolver options cap it, so the lookup is timed like the other blocked probes
libc_dns_must_fail() {
  local s0
  if ! timeout 5 docker exec challenge-isocheck-ctl getent ahosts github.com >/dev/null 2>&1; then
    echo "note: control container cannot resolve github.com through the C library, DNS check skipped"
    return
  fi
  s0=$(date +%s%N)
  if timeout 5 docker exec challenge-isocheck-c getent ahosts github.com >/dev/null 2>&1; then
    echo "FAIL instance resolves github.com through the C library"
    fail=1
  else
    failed_fast "instance C library cannot resolve github.com via the built-in DNS" "$s0"
  fi
}

check_dns() {
  local nat_gw
  # the built-in DNS must still answer for names on the probe's own network; the trailing dot stops
  # busybox nslookup from trying only the name with the host's search domain appended
  if resolves_in challenge-isocheck-c challenge-isocheck-srv.; then
    echo "ok   instance DNS control: probe resolves challenge-isocheck-srv on its own network"
    dns_must_fail "the built-in DNS"
    libc_dns_must_fail
  else
    echo "FAIL instance DNS control: probe cannot resolve challenge-isocheck-srv on its own network"
    fail=1
  fi
  nat_gw=$(ip -4 route show default | awk '{print $3; exit}')
  if [ -z "$nat_gw" ]; then
    echo "note: no default route, NAT gateway DNS check skipped"
    return
  fi
  dns_must_fail "the NAT gateway $nat_gw" "$nat_gw"
}

# only the pools install.sh sets hand out /24s (Docker's defaults are /16s in 172.17-172.31, then /20s in 192.168)
check_address_pool() {
  local subnet
  subnet=$(docker network inspect -f '{{(index .IPAM.Config 0).Subnet}}' challenge-isocheck)
  case $subnet in
    172.1[6-9].*/24 | 172.2[0-9].*/24 | 172.3[01].*/24)
      echo "ok   instance network subnet $subnet is a /24 in 172.16.0.0/12, from the address pools"
      ;;
    *)
      echo "FAIL instance network subnet $subnet is not a /24 in 172.16.0.0/12, the address pools are not in effect"
      fail=1
      ;;
  esac
}

if [ "$iso_ok" = 1 ]; then
  iso_gw=$(docker network inspect -f '{{(index .IPAM.Config 0).Gateway}}' challenge-isocheck)
  if ! docker exec challenge-isocheck-ctl true 2>/dev/null; then
    echo "FAIL control container is not running"
    fail=1
  else
    check_external
    check_gateway_sshd
    check_reverse_shell
    check_platform_ports
    check_dns
  fi
  # ops vs a chal-* container IP is covered by check_published_port below: Docker drops host connections to unpublished ports, so root could not serve as the control here
  check_address_pool
fi

# instances whose container port is 3000 or 5000: the firewall matches the port as dialed (the published one),
# so ops must reach them through the VM address and loopback, while the container IP stays blocked.
# Each probe is a temporary plain container, removed right after its checks so the instance loop below
# only sees real challenge instances. nc -lk keeps listening, so there is no respawn gap that could look closed.
check_published_port() { # $1 = container port
  local p=$1 name=challenge-isocheck-p$1 hport ip
  if ! docker run -d --name "$name" --network challenge-isocheck -p "0.0.0.0::$p" "$IMG" nc -lk -p "$p" -e cat >/dev/null; then
    echo "FAIL cannot start $name"
    fail=1
    return
  fi
  sleep 1
  hport=$(docker port "$name" "$p/tcp" | head -n 1)
  hport=${hport##*:}
  if open_as root "$hip" "$hport"; then
    echo "ok   root $name $hip:$hport open"
    expect open "$hip" "$hport" "$name"
    expect open 127.0.0.1 "$hport" "$name"
    for ip in $(ips "$name"); do
      blocked "$ip" "$p" "$name"
    done
  else
    echo "FAIL root $name $hip:$hport unreachable, cannot test"
    fail=1
  fi
  docker rm -f "$name" >/dev/null 2>&1
}

if [ "$iso_ok" = 1 ] && [ -n "$hip" ]; then
  for p in 3000 5000; do
    check_published_port "$p"
  done
elif [ -z "$hip" ]; then
  echo "note: no global IPv4 address, 3000/5000 instance check skipped"
fi

# a challenge instance must sit only on chal-* networks, the ones the instance firewall matches,
# and ask 127.0.0.1 for outside names like the scenarios set it, so those lookups fail
check_instance_network() { # $1 = container name
  local net bridge dns dnsopts
  for net in $(docker inspect -f '{{range $name, $endpoint := .NetworkSettings.Networks}}{{$name}} {{end}}' "$1"); do
    bridge=$(docker network inspect -f '{{index .Options "com.docker.network.bridge.name"}}' "$net")
    case $bridge in
      chal-*) echo "ok   instance $1 network $net has bridge $bridge" ;;
      *) echo "FAIL instance $1 network $net has no chal- bridge name${bridge:+ ($bridge)}"; fail=1 ;;
    esac
  done
  dnsopts=$(docker inspect -f '{{.HostConfig.DnsOptions}}' "$1")
  dns=$(docker inspect -f '{{.HostConfig.Dns}}' "$1")
  if [ "$dns" = "[127.0.0.1]" ]; then
    echo "ok   instance $1 DNS $dns"
  else
    echo "FAIL instance $1 DNS $dns, want [127.0.0.1]"
    fail=1
  fi
  if [ "$dnsopts" = "[timeout:1 attempts:1]" ]; then
    echo "ok   instance $1 DNS options $dnsopts"
  else
    echo "FAIL instance $1 DNS options $dnsopts, want [timeout:1 attempts:1]"
    fail=1
  fi
}

# challenge instances: containers outside the compose project; published port open, container IP closed
n=0
for c in $(docker ps -q); do
  project=$(docker inspect -f '{{index .Config.Labels "com.docker.compose.project"}}' "$c")
  if [ "$project" = challsmith ]; then
    continue
  fi
  name=$(docker inspect -f '{{.Name}}' "$c")
  case $name in
    /challenge-isocheck-*) ;; # this script's own probes; -ctl sits on the default bridge on purpose
    /challenge-*) check_instance_network "${name#/}" ;;
  esac
  while read -r cport _ host; do  # "80/tcp -> 127.0.0.1:32781"
    bind=${host%:*}
    port=${host##*:}
    case $bind in
      *[!0-9.]*|"") continue ;; # IPv6 bindings such as [::]
    esac
    n=$((n+1))
    case $bind in
      0.0.0.0)
        expect open 127.0.0.1 "$port" instance
        if [ -n "$hip" ]; then
          expect open "$hip" "$port" instance
        fi
        ;;
      *)
        expect open "$bind" "$port" instance
        ;;
    esac
    for ip in $(ips "$c"); do
      blocked "$ip" "${cport%/tcp}" instance
    done
  done < <(docker port "$c")
done
if [ "$n" -eq 0 ]; then
  echo "note: no challenge instance running, instance checks skipped"
fi

[ "$fail" -eq 0 ] && echo "ops isolation: PASS" || echo "ops isolation: FAIL"
exit "$fail"
