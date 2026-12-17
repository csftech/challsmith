#!/bin/sh
# The last step on Alpine, after release.sh and before the VM is exported, and it cannot be undone: the pre-export
# cleanup once more, the proxy and Nexus settings cleared (setup-alpine's /etc/profile.d/proxy.sh included), the folder
# install.sh ran from and root's shell history deleted, the firewall that blocks the internet turned on, then the
# services stopped, the root file system made read-only, its free space zeroed with zerofree, and the VM powered off.
# Every step can run again: after a failure, fix the cause and run it again.
# Usage: ./finalize.sh [--yes]   (as root, in /opt/challsmith)
here=$(dirname "$(readlink -f "$0")")
. "$here/infra/install/lib.sh"
os=$(system_id /etc/os-release) || exit 1
if [ "$os" != alpine ]; then
  echo "finalize.sh is for Alpine: it prepares the VM that is delivered." >&2
  exit 1
fi
. "$here/infra/install/alpine.sh"
# The installed copy only: its files come from the same install as the firewall service, and a copy in the folder
# install.sh ran from would delete itself in step 3, before the steps that may fail and need a run again.
if [ "$here" != "$INSTALL_DIR" ]; then
  printf '%s\n' "Run the installed copy: cd $INSTALL_DIR, then ./finalize.sh" >&2
  exit 1
fi
# for dc, in infra/install/lib.sh
DEST=$INSTALL_DIR
ENVF="$DEST/challsmith.env"
# the folder install.sh ran from, written down by os_extras in infra/install/alpine.sh
RECORD=/etc/challsmith/source-dir

case "$*" in
  "")
    yes=0
    ;;
  --yes)
    yes=1
    ;;
  *)
    echo "Usage: ./finalize.sh [--yes]" >&2
    exit 2
    ;;
esac
[ "$(id -u)" -eq 0 ] || { echo "Run as root: ./finalize.sh" >&2; exit 1; }

# the last chance to notice: a VM delivered without AppArmor shows no sign of it
if ! apparmor_enabled; then
  echo "AppArmor is not turned on. If install.sh printed an AppArmor error, fix that first; then reboot and run ./finalize.sh again. Nothing was changed." >&2
  exit 1
fi

# zerofree handles ext2, ext3 and ext4 only
fs_type=$(root_fs_type /proc/mounts)
case "$fs_type" in
  ext2|ext3|ext4)
    ;;
  *)
    printf '%s\n' "The root file system is ${fs_type:-unknown}, but zerofree handles ext2, ext3 and ext4 only. Nothing was changed." >&2
    exit 1
    ;;
esac
if ! command -v zerofree >/dev/null; then
  echo "zerofree is not installed: run apk add zerofree, then ./finalize.sh again. Nothing was changed." >&2
  exit 1
fi
# step 3 has nothing to delete when the folder is gone already, or none was written down
source_dir=
if [ -f "$RECORD" ]; then
  source_dir=$(cat "$RECORD")
fi
if [ -e "$source_dir" ] && ! check_source_dir "$source_dir"; then
  printf '%s\n' "$source_dir, written in $RECORD as the folder install.sh ran from, is not a copy of challsmith that finalize.sh may delete. Check it, remove $RECORD to delete no folder, then run ./finalize.sh again. Nothing was changed." >&2
  exit 1
fi

echo "This prepares the VM for delivery, and cannot be undone:"
echo "  1. the pre-export cleanup runs once more"
echo "  2. the proxy and Nexus settings are cleared, setup-alpine's /etc/profile.d/proxy.sh included"
if [ -e "$source_dir" ]; then
  printf '%s\n' "  3. $source_dir, the folder install.sh ran from, and root's shell history are deleted"
else
  printf '%s\n' "  3. root's shell history is deleted, but no folder: $RECORD names no folder that still exists"
fi
echo "  4. the firewall that blocks the internet is turned on"
echo "  5. the services stop, the free space of the root file system is zeroed, and the VM powers off"
if [ "$yes" -eq 0 ]; then
  # the prompt goes to stderr, and only when someone types the answer
  [ ! -t 0 ] || printf 'Type finalize to continue: ' >&2
  answer=; read -r answer || true
  [ "$answer" = finalize ] || { echo "Aborted, nothing was changed."; exit 1; }
fi

current_step=0

# step <number> <what>: the line each step starts with
step() {
  current_step=$1
  printf '\n%s\n' "Step $1 of 5: $2"
}

# failed: the end of a failed step from 1 to 4, which can all run again
failed() {
  printf '%s\n' "Step $current_step failed (see above): fix the cause, then run ./finalize.sh again." >&2
  exit 1
}

# failed_in_step_5 <what went wrong>: the end of a failed step 5, which may have stopped services the steps need
failed_in_step_5() {
  printf '%s\n' "Step 5 failed: $1 Reboot to start the services again, then run ./finalize.sh again." >&2
  exit 1
}

step 1 "the pre-export cleanup"
"$DEST/cleanup.sh" --yes || failed

step 2 "clearing the proxy and Nexus settings"
# read the way install.sh reads it: a value may be quoted
nexus_apk_url=$(. "$ENVF" && printf '%s' "${NEXUS_APK_URL:-}") || failed
apk_repositories_to_cdn /etc/apk/repositories "$nexus_apk_url" || failed
clear_upstream_settings "$ENVF" || failed
write_docker_confd /etc/conf.d/docker "" "" "" || failed
# setup-alpine's answer to its proxy question, which every root shell exports and which may hold a login
rm -f /etc/profile.d/proxy.sh || failed
# the api reads the proxy from these files
rm -f /etc/challsmith/secrets/upstream_http_proxy /etc/challsmith/secrets/upstream_https_proxy \
  /etc/challsmith/secrets/upstream_no_proxy || failed
# a container keeps the environment it was created with, so a new api container leaves the old values behind
dc up -d --no-deps api || failed

step 3 "deleting the folder install.sh ran from and root's shell history"
if [ -e "$source_dir" ]; then
  rm -rf -- "$source_dir" || failed
else
  echo "No folder to delete."
fi
rm -f "$RECORD" || failed
# every command typed as root, an export of a Git token included; busybox ash adds each one as it runs, so this runs
# every time, the folder gone or not
rm -f /root/.ash_history || failed

step 4 "turning on the firewall that blocks the internet"
install -m 644 "$DEST/infra/firewall/lockdown.nft" /etc/challsmith/lockdown.nft || failed
# a reload, not a restart: Docker needs the service, so a restart would restart Docker too
rc-service challsmith-firewall reload || failed

step 5 "stopping the services, zeroing the free space of the root file system and powering off"
for service in challsmith-boot docker containerd open-vm-tools crond ntpd chronyd acpid syslog; do
  # a service this VM does not have, or has not started, is skipped
  if rc-service "$service" status >/dev/null 2>&1; then
    rc-service "$service" stop || failed_in_step_5 "$service did not stop (see above)."
  fi
done
sync
mount -o remount,ro / \
  || failed_in_step_5 "the root file system cannot be made read-only (see above): a process still writes to it."
device=$(root_device /proc/mounts)
printf '%s\n' "zerofree on $device: this can take some minutes."
zerofree "$device" || failed_in_step_5 "zerofree did not finish (see above)."
echo "Powering off."
poweroff || failed_in_step_5 "poweroff did not start (see above)."
