#!/bin/sh
# shellcheck disable=SC2034
# The Alpine part of install.sh and uninstall.sh, sourced after infra/install/lib.sh: apk with the community
# repository, OpenRC, and Docker's settings in /etc/conf.d/docker. Alpine runs the stack as root, without the web app,
# aps, ops, Firefox or Burp Suite. The file of another system defines the same names. The settings below, and $changed
# set by os_docker_proxy, are read by the scripts that source this file, which is why shellcheck is told not to report
# them as unused.

OWNER=root               # owns /opt/challsmith and runs docker compose
ROOT_HINT='./install.sh' # how to run the installer as root
PROFILES=                # the compose profiles to start: none, there is no web app
CTFD_BIND=0.0.0.0        # the address CTFd's port 8000 is published on: every one, for the trainees' machines

# words of the messages of install.sh, uninstall.sh and cleanup.sh
SUDO_HINT=
DOCKER_START_HINT='rc-service docker start'
SERVICES_TEXT='the challsmith OpenRC services, the challsmith block of /etc/conf.d/docker and the instance firewall'
COMPOSE_USER_HINT=root

APK_PACKAGES='docker docker-cli-compose docker-cli-buildx nftables apparmor python3 curl git zerofree open-vm-tools'

# enable_community <repositories file>: enables Alpine's community repository, where Docker is, for the mirror and
# version of the first enabled main repository: uncomments its line, or adds one when there is none. A file with
# community enabled already stays as it is.
enable_community() {
  local main community temp
  if grep -q '^[^#].*/community$' "$1"; then
    return 0
  fi
  main="$(awk '/^[^#]/ && /\/main$/ { print; exit }' "$1")"
  if [ -z "$main" ]; then
    printf '%s\n' "Cannot enable the community repository: $1 has no enabled main repository." >&2
    return 1
  fi
  community="${main%main}community"
  temp="$(mktemp "$1.XXXXXX")" || return 1
  C="$community" awk '
    !done {
      line = $0
      sub(/^# */, "", line)
      if (line == ENVIRON["C"]) { print line; done = 1; next }
    }
    { print }
    END { if (!done) print ENVIRON["C"] }
  ' "$1" > "$temp" || { rm -f "$temp"; return 1; }
  cat "$temp" > "$1"
  rm -f "$temp"
}

# remove_docker_confd <file>: removes the challsmith block from Docker's OpenRC settings; the other lines stay as they
# are
remove_docker_confd() {
  local temp
  [ -f "$1" ] || return 0
  temp="$(mktemp "$1.XXXXXX")" || return 1
  awk '
    $0 == "# challsmith begin" { inside = 1; next }
    $0 == "# challsmith end" { inside = 0; next }
    !inside { print }
  ' "$1" > "$temp" || { rm -f "$temp"; return 1; }
  cat "$temp" > "$1"
  rm -f "$temp"
}

# single_quoted <value>: the value in single quotes, with each ' in it written as '\'', so sh reads it back verbatim
single_quoted() {
  local escaped
  escaped="$(printf '%s' "$1" | sed "s/'/'\\\\''/g")"
  printf "'%s'" "$escaped"
}

# write_docker_confd <file> <HTTP_PROXY> <HTTPS_PROXY> <NO_PROXY>: one challsmith block at the end of Docker's OpenRC
# settings, in place of an earlier one; the other lines stay as they are. OpenRC reads the file into Docker's
# dependencies and environment: Docker needs the instance firewall service, and gets the proxy values that are not
# empty.
write_docker_confd() {
  remove_docker_confd "$1" || return 1
  {
    echo '# challsmith begin'
    echo 'rc_need="challsmith-firewall"'
    [ -z "$2" ] || printf 'export HTTP_PROXY=%s\n' "$(single_quoted "$2")"
    [ -z "$3" ] || printf 'export HTTPS_PROXY=%s\n' "$(single_quoted "$3")"
    [ -z "$4" ] || printf 'export NO_PROXY=%s\n' "$(single_quoted "$4")"
    echo '# challsmith end'
  } >> "$1"
}

# the community repository and the packages; apk takes the proxy from http_proxy, https_proxy and no_proxy, which
# install.sh exports
os_packages() {
  enable_community /etc/apk/repositories
  apk update
  apk add $APK_PACKAGES
  rc-update add open-vm-tools default
  # on another hypervisor the tools do not start, which is no reason to stop the install
  rc-service open-vm-tools start || echo "WARNING: open-vm-tools did not start (this may not be a VMware VM)." >&2
}

# Docker's proxy and its need for the instance firewall, in /etc/conf.d/docker; sets changed=1 when the file changes.
# As on Ubuntu, without a proxy Docker gets no proxy setting at all, NO_PROXY included.
os_docker_proxy() {
  local before
  before="$(cat /etc/conf.d/docker 2>/dev/null || true)"
  if [ -n "$HTTP_PROXY$HTTPS_PROXY" ]; then
    write_docker_confd /etc/conf.d/docker "$HTTP_PROXY" "$HTTPS_PROXY" "$NO_PROXY_ALL"
  else
    write_docker_confd /etc/conf.d/docker "" "" ""
  fi
  if [ "$(cat /etc/conf.d/docker)" != "$before" ]; then
    changed=1
  fi
}

# the service that loads the instance firewall, in the boot runlevel
os_firewall_service() {
  install -m 755 "$SRC/infra/openrc/challsmith-firewall" /etc/init.d/challsmith-firewall
  rc-update add challsmith-firewall boot
  # a running service gets the rules loaded directly: restarting it would restart Docker too, which needs it
  if rc-service challsmith-firewall status >/dev/null 2>&1; then
    nft -f /etc/challsmith/instance-firewall.nft
  else
    rc-service challsmith-firewall start
  fi
}

os_docker_start() {
  rc-update add docker default
  rc-service docker start
  wait_for_docker
}

os_docker_restart() {
  rc-service docker restart
  wait_for_docker
}

# OpenRC is done once dockerd runs, which is before it answers
wait_for_docker() {
  local waited=0
  until docker info >/dev/null 2>&1; do
    if [ "$waited" -ge 60 ]; then
      echo "Docker did not answer within 60 seconds, see /var/log/docker.log." >&2
      return 1
    fi
    sleep 1
    waited=$((waited + 1))
  done
}

# nothing to do: root runs the stack, and there is no aps or ops
os_accounts() {
  :
}

# the login screen's CTFd address and the instance reset, at boot and on every Docker start (added, not started now)
os_boot_service() {
  install -m 755 "$SRC/infra/openrc/challsmith-boot" /etc/init.d/challsmith-boot
  rc-update add challsmith-boot default
}

# nothing to do
os_extras() {
  :
}

# nothing to do
os_last_step() {
  :
}

os_done_message() {
  local address url
  address="$(cat /etc/challsmith/net/host-ip 2>/dev/null || true)"
  if [ -n "$address" ]; then
    url="http://$address:8000"
  else
    url="http://VM-IP:8000 (this VM has no network address yet)"
  fi
  cat <<MSG

challsmith installed. CTFd: $url
CTFd admin password: grep CTFD_ADMIN_PASSWORD $ENVF
MSG
  # a generated password is shown once, by the install that created it
  case "$NEW_SECRETS" in
    *" CTFD_ADMIN_PASSWORD "*)
      printf '%s\n' "Generated CTFD_ADMIN_PASSWORD: $(env_value "$ENVF" CTFD_ADMIN_PASSWORD)"
      ;;
  esac
  cat <<'MSG'
Reboot to load AppArmor: reboot
Then publish the challenges: cd /opt/challsmith, then ./release.sh --git <URL> or ./release.sh <backup.tar.gz>
MSG
}

# the OpenRC services and the challsmith block of /etc/conf.d/docker. zap marks the firewall service stopped without
# running anything, so Docker, which started with a need for it, keeps running; the rules stay loaded until
# uninstall.sh deletes them.
os_uninstall() {
  remove_docker_confd /etc/conf.d/docker
  rc-service challsmith-boot stop >/dev/null 2>&1 || true
  rc-update del challsmith-boot default >/dev/null 2>&1 || true
  rc-service challsmith-firewall zap >/dev/null 2>&1 || true
  rc-update del challsmith-firewall boot >/dev/null 2>&1 || true
  rm -f /etc/init.d/challsmith-boot /etc/init.d/challsmith-firewall
}

# what uninstall.sh leaves in place, besides the Docker volumes and this repository
os_uninstall_kept() {
  printf '%s\n' "  - the packages the installer added: $APK_PACKAGES"
  if [ -e /etc/docker/daemon.json ]; then
    echo "  - /etc/docker/daemon.json"
  fi
  if grep -q '^[^#].*/community$' /etc/apk/repositories 2>/dev/null; then
    echo "  - the community repository in /etc/apk/repositories"
  fi
  if grep -q 'lsm=[^ "]*apparmor' /etc/default/grub 2>/dev/null; then
    echo "  - apparmor in the lsm= kernel parameter of /etc/default/grub"
  fi
  if grep -q '^CTFd: ' /etc/issue 2>/dev/null; then
    echo "  - the CTFd line of the login screen, /etc/issue"
  fi
}
