#!/bin/sh
# Tests the Alpine helpers of infra/install/alpine.sh on temp files: the community repository and the challsmith block
# of Docker's OpenRC settings, then the firewall service, with fake install, rc-update, rc-service and nft commands,
# and the rules of instance-host.nft. No root and no network needed.
set -u
repo="$(cd "$(dirname "$0")/.." && pwd)"
work="$(mktemp -d)" || exit 1
trap 'rm -rf "$work"' EXIT
failed=0

. "$repo/infra/install/lib.sh"
. "$repo/infra/install/alpine.sh"

check() { # $1 = case name, $2 = expected, $3 = actual
  if [ "$2" != "$3" ]; then
    printf '%s\n' "FAIL: $1 (want '$2', got '$3')"
    failed=1
  fi
}

same_bytes() { # prints whether files $1 and $2 are equal
  if cmp -s "$1" "$2"; then echo same; else echo different; fi
}

# --- the words of the messages

check "no sudo in the words of the messages on Alpine" "" \
  "$(printf '%s\n' "$ROOT_HINT" "$SUDO_HINT" "$DOCKER_START_HINT" "$SERVICES_TEXT" "$COMPOSE_USER_HINT" | grep -i sudo)"

# --- enable_community

repos="$work/repositories"
main=http://mirror.example.test/alpine/v3.25/main
community=http://mirror.example.test/alpine/v3.25/community

# as Alpine's installer leaves the file
printf '%s\n' '#/media/cdrom/apks' "$main" "#$community" > "$repos"
enable_community "$repos"
check "enable_community: the commented community line is enabled, the other lines stay" "#/media/cdrom/apks
$main
$community" "$(cat "$repos")"

cp "$repos" "$work/enabled"
enable_community "$repos"
check "enable_community: with community enabled the file stays byte for byte" same \
  "$(same_bytes "$work/enabled" "$repos")"

printf '%s\n' '#/media/cdrom/apks' "$main" > "$repos"
enable_community "$repos"
check "enable_community: without a community line, one is added for the main line's mirror and version" \
  "#/media/cdrom/apks
$main
$community" "$(cat "$repos")"

printf '%s\n' "$main" '#http://mirror.example.test/alpine/edge/community' > "$repos"
enable_community "$repos"
check "enable_community: the community line of another version stays commented" "$main
#http://mirror.example.test/alpine/edge/community
$community" "$(cat "$repos")"

printf '%s\n' '/media/cdrom/apks' > "$repos"
cp "$repos" "$work/cdrom"
enable_community "$repos" 2>/dev/null
code=$?
check "enable_community without a main line: exit code" 1 "$code"
check "enable_community without a main line: the file stays" same "$(same_bytes "$work/cdrom" "$repos")"

# --- write_docker_confd and remove_docker_confd

confd="$work/docker"
printf '%s\n' '# /etc/conf.d/docker: config file for /etc/init.d/docker' '' 'DOCKER_OPTS=""' > "$confd"
cp "$confd" "$work/docker.before"
before="$(cat "$confd")"

proxy_values() { # prints the three proxy variables that a process started with the settings file gets
  (
    unset HTTP_PROXY HTTPS_PROXY NO_PROXY
    . "$confd"
    sh -c 'printf "%s\n" "${HTTP_PROXY-unset}" "${HTTPS_PROXY-unset}" "${NO_PROXY-unset}"'
  )
}

# values with quotes, $, & and spaces, as a proxy login can have
http="http://us er:p'a\$s&w@proxy.example.test:3128"
https="https://proxy.example.test:3129/?a=1&b='2'"
no_proxy_value="localhost,127.0.0.1,registry,\$HOME,.example.test"
write_docker_confd "$confd" "$http" "$https" "$no_proxy_value"
check "write_docker_confd: reading the file back gives the values verbatim, exported" "$http
$https
$no_proxy_value" "$(proxy_values)"

write_docker_confd "$confd" http://proxy.example.test:3128 "" localhost
check "write_docker_confd twice: one block at the end, with the values of the second run that are not empty" "$before
# challsmith begin
rc_need=\"challsmith-firewall\"
export HTTP_PROXY='http://proxy.example.test:3128'
export NO_PROXY='localhost'
# challsmith end" "$(cat "$confd")"

write_docker_confd "$confd" "" "" ""
check "write_docker_confd without a proxy: the block holds rc_need only" "$before
# challsmith begin
rc_need=\"challsmith-firewall\"
# challsmith end" "$(cat "$confd")"

remove_docker_confd "$confd"
check "remove_docker_confd: the file is as it was before challsmith" same "$(same_bytes "$work/docker.before" "$confd")"

# --- os_firewall_service and the challsmith-firewall service, with fake commands that only write down their command
# line; the command line given as $FAIL fails

mkdir "$work/bin"
cat > "$work/bin/fake" <<'FAKE'
#!/bin/sh
echo "${0##*/} $*" >> "$CALLS"
[ "${0##*/} $*" != "$FAIL" ]
FAKE
chmod +x "$work/bin/fake"
for command in install rc-update rc-service nft; do
  ln -s fake "$work/bin/$command"
done

with_fakes() { # $1 = the command line that fails, or "", then a command: runs it with the fakes; sets $code and $calls
  : > "$work/calls"
  (
    PATH="$work/bin:$PATH"
    CALLS="$work/calls"
    FAIL="$1"
    export CALLS FAIL
    shift
    "$@"
  ) > /dev/null 2>&1
  code=$?
  calls="$(cat "$work/calls")"
}

# read by os_firewall_service
# shellcheck disable=SC2034
SRC="$repo"
with_fakes "" os_firewall_service
check "os_firewall_service: the rules that keep instances away from the VM, then the service, which loads them" \
  "install -D -m 644 $repo/infra/firewall/instance-host.nft /etc/challsmith/instance-host.nft
install -m 755 $repo/infra/openrc/challsmith-firewall /etc/init.d/challsmith-firewall
rc-update add challsmith-firewall boot
rc-service challsmith-firewall status
rc-service challsmith-firewall reload" "$calls"

# the service, with its rules files in a folder of the test
mkdir "$work/rules"
sed "s|/etc/challsmith/|$work/rules/|g" "$repo/infra/openrc/challsmith-firewall" > "$work/challsmith-firewall"
. "$work/challsmith-firewall"

with_fakes "" load_rules
check "challsmith-firewall: the instance firewall, then the rules that keep instances away from the VM" \
  "nft -f $work/rules/instance-firewall.nft
nft -f $work/rules/instance-host.nft" "$calls"

# as after finalize.sh
: > "$work/rules/lockdown.nft"
with_fakes "" load_rules
check "challsmith-firewall with lockdown.nft: the firewall that blocks the internet comes last" \
  "nft -f $work/rules/instance-firewall.nft
nft -f $work/rules/instance-host.nft
nft -f $work/rules/lockdown.nft" "$calls"

# Docker needs the service, so it does not start without these rules
with_fakes "nft -f $work/rules/instance-host.nft" load_rules
check "challsmith-firewall when the rules that keep instances away from the VM fail: exit code" 1 "$code"

# --- the rules of instance-host.nft: nft -c checks that they load, not that they are the intended ones

chain_rules() { # $1 = the name of a chain of instance-host.nft: prints its lines, without comments and indentation
  awk -v chain="$1" '
    $1 == "chain" && $2 == chain { inside = 1; next }
    inside && $1 == "}" { exit }
    inside && NF && $1 !~ /^#/ { sub(/^ +/, ""); print }
  ' "$repo/infra/firewall/instance-host.nft"
}

check "instance-host.nft: the input chain lets through only the replies from instances" \
  'type filter hook input priority 0; policy accept;
iifname "chal-*" ct state established,related ct direction reply accept
iifname "chal-*" meta l4proto tcp reject with tcp reset
iifname "chal-*" reject with icmpx admin-prohibited' "$(chain_rules input)"

check "instance-host.nft: the forward chain refuses what instances send to the VM's published ports, which Docker translated" \
  'type filter hook forward priority 0; policy accept;
iifname "chal-*" ct direction original ct status dnat meta l4proto tcp reject with tcp reset
iifname "chal-*" ct direction original ct status dnat reject with icmpx admin-prohibited' "$(chain_rules forward)"

if [ "$failed" -eq 0 ]; then
  echo "alpine install test: PASS"
else
  exit 1
fi
