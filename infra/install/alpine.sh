#!/bin/sh
# shellcheck disable=SC2034
# The Alpine part of install.sh and uninstall.sh, and the helpers of finalize.sh, sourced after infra/install/lib.sh:
# apk with the community repository, OpenRC, and Docker's settings in /etc/conf.d/docker. Alpine runs the stack as
# root, without the web app, aps, ops, Firefox or Burp Suite. The file of another system defines the same names.
# The settings below, and $changed set by os_docker_proxy, are read by the scripts that source this file, which is
# why shellcheck is told not to report them as unused.

OWNER=root               # owns /opt/challsmith and runs docker compose
ROOT_HINT='./install.sh' # how to run the installer as root
PROFILES=                # the compose profiles to start: none, there is no web app
CTFD_BIND=0.0.0.0        # the address CTFd's port 8000 is published on: every one, for the trainees' machines
CTFD_INDEX=index-alpine.md # CTFd's home page, a file of infra/ctfd: it sends trainees to CTFd from their Kali VM

# words of the messages of install.sh, uninstall.sh and cleanup.sh
SUDO_HINT=
DOCKER_START_HINT='rc-service docker start'
SERVICES_TEXT='the challsmith OpenRC services, the challsmith block of /etc/conf.d/docker and the instance firewall'
COMPOSE_USER_HINT=root

# apparmor comes last, from os_last_step
APK_PACKAGES='docker docker-cli-compose docker-cli-buildx nftables python3 curl git zerofree open-vm-tools'

# the files of the AppArmor step, which the tests replace with their own
APPARMOR_ENABLED_FILE=/sys/module/apparmor/parameters/enabled # holds Y once the running kernel has AppArmor on
LSM_FILE=/sys/kernel/security/lsm                             # the running security modules
APPARMOR_PROFILES_DIR=/etc/apparmor.d                         # the folder the apparmor service loads profiles from
GRUB_DEFAULTS=/etc/default/grub
GRUB_CFG=/boot/grub/grub.cfg

# the install folder, which finalize.sh works in and never deletes; the tests replace it with their own
INSTALL_DIR=/opt/challsmith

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

# apparmor_enabled: whether the running kernel has AppArmor on; the kernel turns it on at boot only
apparmor_enabled() {
  [ "$(cat "$APPARMOR_ENABLED_FILE" 2>/dev/null)" = Y ]
}

# lsm_with_apparmor <running security modules>: the kernel parameter lsm= that keeps the running modules and adds
# apparmor. lsm= replaces the kernel's own list. capability is left out: the kernel always runs it first.
lsm_with_apparmor() {
  printf '%s\n' "$1" | awk -F, '
    {
      for (i = 1; i <= NF; i++) {
        if ($i != "capability" && $i != "apparmor") {
          list = list $i ","
        }
      }
      print "lsm=" list "apparmor"
    }
  '
}

# grub_add_apparmor <GRUB settings file> <running security modules>: makes the kernel parameters of
# GRUB_CMDLINE_LINUX_DEFAULT turn AppArmor on, and prints changed or unchanged. apparmor joins the last lsm= parameter,
# the one the kernel takes; without one, lsm_with_apparmor's parameter is added, and a file without the variable gets a
# line for it. Only lines of the form GRUB_CMDLINE_LINUX_DEFAULT="..." are changed: when a line that is not a comment
# sets the variable in another form, the file stays and the status is 1, since a line added at the end would replace
# its value. The new file is written next to the old one and then renamed, so the boot settings are never half written.
grub_add_apparmor() {
  local lsm temp
  # the last grep has -v, since one line that sets it in another form, comments aside, is enough to stop
  if grep 'GRUB_CMDLINE_LINUX_DEFAULT=' "$1" | grep -v '^[[:space:]]*#' \
    | grep -qv '^GRUB_CMDLINE_LINUX_DEFAULT="[^"]*"$'; then
    printf '%s\n' "Cannot change $1: only lines of the form GRUB_CMDLINE_LINUX_DEFAULT=\"...\" can be changed." >&2
    return 1
  fi
  lsm="$(lsm_with_apparmor "$2")" || return 1
  temp="$(mktemp "$1.XXXXXX")" || return 1
  # a copy first, so the new file keeps the mode and owner of the old one
  cp -p "$1" "$temp" || { rm -f "$temp"; return 1; }
  LSM="$lsm" awk '
    BEGIN { prefix = "GRUB_CMDLINE_LINUX_DEFAULT=\"" }
    index($0, prefix) == 1 {
      found = 1
      # the parameters between the quotes; a changed line gets one space between them
      params = substr($0, length(prefix) + 1, length($0) - length(prefix) - 1)
      n = split(params, words, " ")
      last = 0
      for (i = 1; i <= n; i++) {
        if (substr(words[i], 1, 4) == "lsm=") last = i
      }
      if (last == 0) {
        n++
        words[n] = ENVIRON["LSM"]
      # commas around both, so that a module whose name only contains apparmor does not count
      } else if (index("," substr(words[last], 5) ",", ",apparmor,") == 0) {
        words[last] = words[last] ",apparmor"
      } else {
        print
        next
      }
      line = prefix words[1]
      for (i = 2; i <= n; i++) line = line " " words[i]
      print line "\""
      next
    }
    { print }
    END {
      if (!found) print prefix ENVIRON["LSM"] "\""
    }
  ' "$1" > "$temp" || { rm -f "$temp"; return 1; }
  if cmp -s "$1" "$temp"; then
    rm -f "$temp"
    echo unchanged
    return 0
  fi
  mv -f "$temp" "$1" || { rm -f "$temp"; return 1; }
  echo changed
}

# apk_repositories_to_cdn <repositories file> <NEXUS_APK_URL>: the repositories under the Nexus URL, given with or
# without a / at the end, move to the same path on Alpine's CDN; the other lines stay as they are. Without a URL the
# file stays. The URL is matched with a / after it, so a repository whose name only starts the same stays.
apk_repositories_to_cdn() {
  local temp
  [ -n "$2" ] || return 0
  temp="$(mktemp "$1.XXXXXX")" || return 1
  NEXUS="${2%/}/" awk '
    index($0, ENVIRON["NEXUS"]) == 1 {
      print "https://dl-cdn.alpinelinux.org/alpine/" substr($0, length(ENVIRON["NEXUS"]) + 1)
      next
    }
    { print }
  ' "$1" > "$temp" || { rm -f "$temp"; return 1; }
  cat "$temp" > "$1"
  rm -f "$temp"
}

# check_source_dir <path>: whether finalize.sh may delete the path as the folder install.sh ran from: a folder with
# install.sh and infra/install/lib.sh, other than / and the install folder. Both sides are compared without symlinks,
# so another way to write / or the install folder is refused too.
check_source_dir() {
  local real install
  if [ -z "$1" ] || [ ! -f "$1/install.sh" ] || [ ! -f "$1/infra/install/lib.sh" ]; then
    return 1
  fi
  real="$(cd "$1" && pwd -P)" || return 1
  install="$(cd "$INSTALL_DIR" 2>/dev/null && pwd -P)"
  [ "$real" != / ] && [ "$real" != "$install" ]
}

# root_fs_type <mounts file>: the file system type of /, from the last line for / (a later mount hides an earlier one)
root_fs_type() {
  awk '$2 == "/" { type = $3 } END { print type }' "$1"
}

# root_device <mounts file>: the device of /, from the same line as root_fs_type
root_device() {
  awk '$2 == "/" { device = $1 } END { print device }' "$1"
}

# clear_upstream_settings <env file>: empties the proxy and Nexus settings. The delivered VM reaches neither, and a
# proxy URL may carry a login.
clear_upstream_settings() {
  local key
  for key in HTTP_PROXY HTTPS_PROXY NO_PROXY NEXUS_APK_URL NEXUS_PYPI_URL NEXUS_NPM_URL NEXUS_GOPROXY NEXUS_GOSUMDB; do
    set_env_value "$1" "$key" "" || return 1
  done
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

# the service that loads the instance firewall, in the boot runlevel, and the rules that keep instances away from the
# VM itself, which only Alpine has
os_firewall_service() {
  install -D -m 644 "$SRC/infra/firewall/instance-host.nft" /etc/challsmith/instance-host.nft
  install -m 755 "$SRC/infra/openrc/challsmith-firewall" /etc/init.d/challsmith-firewall
  rc-update add challsmith-firewall boot
  # a running service reloads the rules: restarting it would restart Docker too, which needs it
  if rc-service challsmith-firewall status >/dev/null 2>&1; then
    rc-service challsmith-firewall reload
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

# the folder install.sh runs from, for finalize.sh to delete, written without symlinks so that finalize.sh deletes the
# folder and not a link to it. A repository cloned into the install folder itself is not written down: finalize.sh
# keeps the install folder.
os_extras() {
  if check_source_dir "$SRC"; then
    (cd "$SRC" && pwd -P) > /etc/challsmith/source-dir
  fi
}

# AppArmor, which Alpine's kernel has but does not turn on: the package with its profiles folder, its service, which
# loads the profiles at boot, and, unless AppArmor is on already, apparmor in the kernel's lsm= parameter through GRUB,
# all in effect from the next boot. Without GRUB, the parameter to add by hand is printed. install.sh runs this in an ||
# list, where set -e does not apply.
os_last_step() {
  local modules lsm
  if ! apk add apparmor; then
    printf '%s\n' "Installing apparmor failed (see above): fix the cause and rerun $ROOT_HINT." >&2
    return 1
  fi
  # the package leaves it out, and without it the service reports an installation problem at boot and at shutdown
  mkdir -p "$APPARMOR_PROFILES_DIR" || return 1
  if ! rc-update add apparmor boot; then
    printf '%s\n' "Adding the apparmor service to the boot runlevel failed (see above): fix the cause and rerun $ROOT_HINT." >&2
    return 1
  fi
  # on already, as after the fix by hand that the messages below ask for: the boot settings need nothing, whatever form
  # they have
  if apparmor_enabled; then
    return 0
  fi
  modules="$(cat "$LSM_FILE")"
  if [ -z "$modules" ]; then
    printf '%s\n' "Cannot read the running security modules from $LSM_FILE, so AppArmor is not turned on." >&2
    return 1
  fi
  lsm="$(lsm_with_apparmor "$modules")" || return 1
  if ! command -v grub-mkconfig >/dev/null || [ ! -f "$GRUB_CFG" ]; then
    printf '%s\n' "This system does not boot with GRUB (no grub-mkconfig or $GRUB_CFG), so AppArmor is not turned on: add $lsm to the kernel parameters of its boot loader, then reboot." >&2
    return 1
  fi
  if ! grub_add_apparmor "$GRUB_DEFAULTS" "$modules" >/dev/null; then
    printf '%s\n' "AppArmor is not turned on: add $lsm to GRUB_CMDLINE_LINUX_DEFAULT in $GRUB_DEFAULTS, run grub-mkconfig -o $GRUB_CFG, then reboot." >&2
    return 1
  fi
  # until AppArmor runs, every run writes GRUB's configuration again: a run after a failed grub-mkconfig completes it
  if ! grub-mkconfig -o "$GRUB_CFG"; then
    printf '%s\n' "grub-mkconfig failed (see above), so AppArmor is not turned on: fix the cause, run grub-mkconfig -o $GRUB_CFG, then reboot." >&2
    return 1
  fi
}

# os_done_message <exit code of os_last_step>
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
  # a reboot does not turn AppArmor on when the last step failed
  if [ "$1" -ne 0 ]; then
    echo "AppArmor is not turned on: fix the error above first."
  elif ! apparmor_enabled; then
    echo "Reboot to load AppArmor: reboot"
  fi
  echo "Then publish the challenges: cd /opt/challsmith, then ./release.sh --git <URL> or ./release.sh <backup.tar.gz>"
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
  printf '%s\n' "  - the packages the installer added: $APK_PACKAGES apparmor"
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
