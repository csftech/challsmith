#!/bin/sh
# Tests the AppArmor step of infra/install/alpine.sh on temp files: apparmor in the lsm= kernel parameter of GRUB's
# settings, the reboot reminder of the closing message, and os_last_step with fake apk, rc-update and grub-mkconfig
# commands. No root and no network needed.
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

# --- grub_add_apparmor

grub="$work/grub"
# as on Alpine: the kernel has AppArmor, but it is not among the running modules
running=lockdown,capability,landlock,yama

grub_add() { # runs grub_add_apparmor on $grub with the running modules above; sets $out and $code
  out="$(grub_add_apparmor "$grub" "$running" 2>/dev/null)"
  code=$?
}

printf '%s\n' 'GRUB_TIMEOUT=2' 'GRUB_CMDLINE_LINUX_DEFAULT="modules=sd-mod quiet"' 'GRUB_CMDLINE_LINUX="console=ttyS0"' \
  > "$grub"
chmod 640 "$grub"
grub_add
check "without lsm=: output" changed "$out"
check "without lsm=: exit code" 0 "$code"
check "without lsm=: lsm= lists the running modules except capability, then apparmor; the rest stays" 'GRUB_TIMEOUT=2
GRUB_CMDLINE_LINUX_DEFAULT="modules=sd-mod quiet lsm=lockdown,landlock,yama,apparmor"
GRUB_CMDLINE_LINUX="console=ttyS0"' "$(cat "$grub")"
check "the file keeps its mode" 640 "$(stat -c %a "$grub")"

cp "$grub" "$work/first-run"
inode="$(stat -c %i "$grub")"
grub_add
check "the same file again: output" unchanged "$out"
check "the same file again: the file stays byte for byte" same "$(same_bytes "$work/first-run" "$grub")"
check "the same file again: the file is not replaced" "$inode" "$(stat -c %i "$grub")"
check "no temp file is left, after a change or none" "" "$(find "$work" -name 'grub.*')"

printf '%s\n' 'GRUB_CMDLINE_LINUX_DEFAULT="modules=sd-mod lsm=landlock,yama quiet"' > "$grub"
grub_add
check "lsm= without apparmor: output" changed "$out"
check "lsm= without apparmor: apparmor is added to its list" \
  'GRUB_CMDLINE_LINUX_DEFAULT="modules=sd-mod lsm=landlock,yama,apparmor quiet"' "$(cat "$grub")"

printf '%s\n' 'GRUB_CMDLINE_LINUX_DEFAULT="quiet lsm=landlock,apparmor,yama"' > "$grub"
cp "$grub" "$work/with-apparmor"
grub_add
check "lsm= with apparmor: output" unchanged "$out"
check "lsm= with apparmor: the file stays byte for byte" same "$(same_bytes "$work/with-apparmor" "$grub")"

# the kernel takes the last lsm= parameter
printf '%s\n' 'GRUB_CMDLINE_LINUX_DEFAULT="lsm=landlock,apparmor quiet lsm=yama"' > "$grub"
grub_add
check "two lsm= parameters: apparmor is added to the last one" \
  'GRUB_CMDLINE_LINUX_DEFAULT="lsm=landlock,apparmor quiet lsm=yama,apparmor"' "$(cat "$grub")"

printf '%s\n' 'GRUB_TIMEOUT=2' '#GRUB_CMDLINE_LINUX_DEFAULT="quiet"' > "$grub"
grub_add
check "without GRUB_CMDLINE_LINUX_DEFAULT: output" changed "$out"
check "without GRUB_CMDLINE_LINUX_DEFAULT: a line with lsm= only is added, the commented one stays" 'GRUB_TIMEOUT=2
#GRUB_CMDLINE_LINUX_DEFAULT="quiet"
GRUB_CMDLINE_LINUX_DEFAULT="lsm=lockdown,landlock,yama,apparmor"' "$(cat "$grub")"

printf '%s\n' 'GRUB_CMDLINE_LINUX_DEFAULT=""' > "$grub"
grub_add
check "an empty GRUB_CMDLINE_LINUX_DEFAULT gets lsm= only" \
  'GRUB_CMDLINE_LINUX_DEFAULT="lsm=lockdown,landlock,yama,apparmor"' "$(cat "$grub")"

# the line Alpine's installer writes
printf '%s\n' 'GRUB_CMDLINE_LINUX_DEFAULT="modules=sd-mod,usb-storage,ext4 quiet rootfstype=ext4"' > "$grub"
grub_add
check "Alpine's own line: output" changed "$out"
check "Alpine's own line: lsm= is added at the end, the other parameters stay" \
  'GRUB_CMDLINE_LINUX_DEFAULT="modules=sd-mod,usb-storage,ext4 quiet rootfstype=ext4 lsm=lockdown,landlock,yama,apparmor"' \
  "$(cat "$grub")"

# a line added at the end would replace a value set in another form, with the parameters Alpine needs to boot
for line in "GRUB_CMDLINE_LINUX_DEFAULT='quiet'" '  GRUB_CMDLINE_LINUX_DEFAULT="quiet"' \
  'export GRUB_CMDLINE_LINUX_DEFAULT="quiet"'; do
  printf '%s\n' "$line" > "$grub"
  cp "$grub" "$work/other-form"
  grub_add
  check "$line: exit code" 1 "$code"
  check "$line: no output" "" "$out"
  check "$line: the file stays byte for byte" same "$(same_bytes "$work/other-form" "$grub")"
done

check "lsm_with_apparmor: apparmor once, at the end, when it runs already" "lsm=landlock,yama,apparmor" \
  "$(lsm_with_apparmor capability,apparmor,landlock,yama)"

# --- the reboot reminder of the closing message, which gets the exit code of os_last_step

APPARMOR_ENABLED_FILE="$work/enabled"

lines_with() { # $1 = text, $2 = exit code of os_last_step; prints how many lines of the closing message have the text
  ENVF=/opt/challsmith/challsmith.env os_done_message "$2" | grep -c "$1"
}

echo N > "$APPARMOR_ENABLED_FILE"
check "closing message, AppArmor not running yet: asks for a reboot" 1 "$(lines_with Reboot 0)"
check "closing message after a failed last step: no reboot" 0 "$(lines_with Reboot 1)"
check "closing message after a failed last step: the error above first" 1 "$(lines_with 'fix the error above' 1)"
echo Y > "$APPARMOR_ENABLED_FILE"
check "closing message, AppArmor running: no reboot" 0 "$(lines_with Reboot 0)"

# --- os_last_step, with fake apk, rc-update and grub-mkconfig that only write down their arguments

mkdir "$work/bin"
cat > "$work/bin/fake" <<'FAKE'
#!/bin/sh
echo "${0##*/} $*" >> "$CALLS"
FAKE
chmod +x "$work/bin/fake"
for command in apk rc-update grub-mkconfig; do
  ln -s fake "$work/bin/$command"
done
LSM_FILE="$work/lsm"
GRUB_DEFAULTS="$work/defaults"
GRUB_CFG="$work/boot-grub.cfg"
APPARMOR_PROFILES_DIR="$work/apparmor.d"
printf '%s' "$running" > "$LSM_FILE"
: > "$GRUB_CFG"

last_step() { # runs os_last_step with the fake commands; sets $code, $calls and $mkconfig, the number of grub-mkconfig runs
  : > "$work/calls"
  (
    PATH="$work/bin:$PATH"
    CALLS="$work/calls"
    export CALLS
    os_last_step
  ) > "$work/last-step-output" 2>&1
  code=$?
  calls="$(cat "$work/calls")"
  mkconfig="$(grep -c '^grub-mkconfig ' "$work/calls")"
}

folder_exists() { # prints whether the folder $1 exists
  if [ -d "$1" ]; then echo yes; else echo no; fi
}

echo N > "$APPARMOR_ENABLED_FILE"
printf '%s\n' 'GRUB_CMDLINE_LINUX_DEFAULT="quiet"' > "$GRUB_DEFAULTS"
last_step
check "os_last_step: exit code" 0 "$code"
check "os_last_step: the package, its service, then GRUB's configuration" "apk add apparmor
rc-update add apparmor boot
grub-mkconfig -o $GRUB_CFG" "$calls"
check "os_last_step: the profiles folder, which the package leaves out" yes "$(folder_exists "$APPARMOR_PROFILES_DIR")"

# the settings file has apparmor now, as after a run whose grub-mkconfig failed
last_step
check "os_last_step again before the reboot: grub-mkconfig runs again" 1 "$mkconfig"

# AppArmor on already, as after the fix by hand that a message of this step asks for: the boot settings stay as they are
echo Y > "$APPARMOR_ENABLED_FILE"
rmdir "$APPARMOR_PROFILES_DIR"
printf '%s\n' 'GRUB_CMDLINE_LINUX_DEFAULT="quiet"' > "$GRUB_DEFAULTS"
cp "$GRUB_DEFAULTS" "$work/defaults-before"
last_step
check "os_last_step with AppArmor running: exit code" 0 "$code"
check "os_last_step with AppArmor running: the package and its service only" "apk add apparmor
rc-update add apparmor boot" "$calls"
check "os_last_step with AppArmor running: GRUB's settings stay byte for byte" same \
  "$(same_bytes "$work/defaults-before" "$GRUB_DEFAULTS")"
check "os_last_step with AppArmor running: the profiles folder too" yes "$(folder_exists "$APPARMOR_PROFILES_DIR")"

printf '%s\n' "GRUB_CMDLINE_LINUX_DEFAULT='quiet'" > "$GRUB_DEFAULTS"
last_step
check "os_last_step with AppArmor running and GRUB's settings in a form it cannot change: exit code" 0 "$code"

rm "$GRUB_CFG"
last_step
check "os_last_step with AppArmor running, without GRUB: exit code" 0 "$code"

echo N > "$APPARMOR_ENABLED_FILE"
last_step
check "os_last_step without GRUB: exit code" 1 "$code"
check "os_last_step without GRUB: no grub-mkconfig" 0 "$mkconfig"
check "os_last_step without GRUB: the kernel parameter to add by hand is printed" 1 \
  "$(grep -c 'add lsm=lockdown,landlock,yama,apparmor to the kernel parameters' "$work/last-step-output")"

if [ "$failed" -eq 0 ]; then
  echo "alpine apparmor test: PASS"
else
  exit 1
fi
