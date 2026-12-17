#!/bin/sh
# Tests the helpers finalize.sh takes from infra/install/alpine.sh, on temp files: the apk repositories moved from Nexus
# to Alpine's CDN, the check of the folder finalize.sh deletes, the file system and device of /, and the proxy and
# Nexus settings cleared. finalize.sh itself never runs here: it deletes a folder, turns on a firewall and powers the
# machine off. The lines of it that no helper holds are read instead: the AppArmor check, and the files that may hold a
# login. No root and no network needed.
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

# --- apk_repositories_to_cdn

repos="$work/repositories"
nexus=http://nexus.example/repository/alpine
mirror=http://mirror.example.test/alpine/v3.25/main

write_repositories() { # Nexus's repositories, a commented one, another mirror's and the CD-ROM's comment
  printf '%s\n' '#/media/cdrom/apks' "$nexus/v3.25/main" "$nexus/v3.25/community" "#$nexus/edge/testing" "$mirror" \
    > "$repos"
}
on_the_cdn="#/media/cdrom/apks
https://dl-cdn.alpinelinux.org/alpine/v3.25/main
https://dl-cdn.alpinelinux.org/alpine/v3.25/community
#$nexus/edge/testing
$mirror"

write_repositories
apk_repositories_to_cdn "$repos" "$nexus"
check "apk_repositories_to_cdn: exit code" 0 "$?"
check "apk_repositories_to_cdn: Nexus's lines move to the CDN, the comments and the other mirror stay" \
  "$on_the_cdn" "$(cat "$repos")"

write_repositories
apk_repositories_to_cdn "$repos" "$nexus/"
check "apk_repositories_to_cdn with a / at the end of the URL: the same lines" "$on_the_cdn" "$(cat "$repos")"

write_repositories
cp "$repos" "$work/repositories.before"
apk_repositories_to_cdn "$repos" ""
check "apk_repositories_to_cdn without a URL: exit code" 0 "$?"
check "apk_repositories_to_cdn without a URL: the file stays byte for byte" same \
  "$(same_bytes "$work/repositories.before" "$repos")"

# --- check_source_dir

verdict() { # prints whether check_source_dir lets finalize.sh delete the path given
  if check_source_dir "$1"; then echo delete; else echo keep; fi
}

make_program() { # makes the folder $1 look like a copy of challsmith
  mkdir -p "$1/infra/install"
  : > "$1/install.sh"
  : > "$1/infra/install/lib.sh"
}

check "the install folder finalize.sh keeps is /opt/challsmith" /opt/challsmith "$INSTALL_DIR"
# a stand-in for the install folder, which has install.sh and infra/install/lib.sh like the folder install.sh ran from
INSTALL_DIR="$work/opt/challsmith"
make_program "$INSTALL_DIR"
ln -s "$INSTALL_DIR" "$work/link to the install folder"
make_program "$work/my challsmith"
mkdir -p "$work/no install.sh/infra/install"
: > "$work/no install.sh/infra/install/lib.sh"

check "check_source_dir /" keep "$(verdict /)"
check "check_source_dir with an empty path" keep "$(verdict "")"
check "check_source_dir on the install folder" keep "$(verdict "$INSTALL_DIR")"
check "check_source_dir on the install folder with a / at the end" keep "$(verdict "$INSTALL_DIR/")"
check "check_source_dir on a link to the install folder" keep "$(verdict "$work/link to the install folder")"
check "check_source_dir on a folder without install.sh" keep "$(verdict "$work/no install.sh")"
check "check_source_dir on a copy of challsmith whose path has a space" delete "$(verdict "$work/my challsmith")"

# --- root_fs_type and root_device

mounts="$work/mounts"
# as on Alpine with LVM, where /boot is a partition of its own
printf '%s\n' 'proc /proc proc rw,nosuid,nodev,noexec,relatime 0 0' '/dev/mapper/vg0-lv_root / ext4 rw,relatime 0 0' \
  '/dev/sda1 /boot vfat rw,relatime,fmask=0022,dmask=0022 0 0' > "$mounts"
check "root_fs_type with LVM" ext4 "$(root_fs_type "$mounts")"
check "root_device with LVM" /dev/mapper/vg0-lv_root "$(root_device "$mounts")"

printf '%s\n' 'devtmpfs /dev devtmpfs rw,nosuid 0 0' '/dev/sda2 / xfs rw,relatime 0 0' 'tmpfs /run tmpfs rw 0 0' > "$mounts"
check "root_fs_type on xfs" xfs "$(root_fs_type "$mounts")"

# --- clear_upstream_settings

envf="$work/challsmith.env"
cat > "$envf" <<'ENV'
CTFD_ADMIN_NAME=admin
HTTP_PROXY=http://user:p&ss@proxy.example.test:3128
HTTPS_PROXY=http://user:p&ss@proxy.example.test:3128
NO_PROXY=.example.test,10.0.0.0/8
NEXUS_APK_URL=http://nexus.example/repository/alpine
NEXUS_PYPI_URL=http://nexus.example/repository/pypi/simple
NEXUS_NPM_URL=http://nexus.example/repository/npm/
NEXUS_GOPROXY=http://nexus.example/repository/go/
NEXUS_GOSUMDB="sum.golang.org http://nexus.example/repository/gosum/"
CTFD_ADMIN_PASSWORD=p&q|r
CTFD_BIND=0.0.0.0
ENV
cat > "$work/cleared.env" <<'ENV'
CTFD_ADMIN_NAME=admin
HTTP_PROXY=
HTTPS_PROXY=
NO_PROXY=
NEXUS_APK_URL=
NEXUS_PYPI_URL=
NEXUS_NPM_URL=
NEXUS_GOPROXY=
NEXUS_GOSUMDB=
CTFD_ADMIN_PASSWORD=p&q|r
CTFD_BIND=0.0.0.0
ENV
clear_upstream_settings "$envf"
check "clear_upstream_settings: the eight keys are empty, the other keys keep their values" \
  "$(cat "$work/cleared.env")" "$(cat "$envf")"

# --- finalize.sh itself, read but never run

step_lines() { # $1 = a step's number: prints that step of finalize.sh, from its step line to the next step's
  awk -v n="$1" '
    $1 == "step" && $2 == n { inside = 1 }
    $1 == "step" && $2 == n + 1 { exit }
    inside { print }
  ' "$repo/finalize.sh"
}

checks_first() { # prints the lines of finalize.sh before it lists its steps, the checks that stop it unchanged; nothing
  # when it lists no steps, so that a check cannot pass on a line after the list
  awk '
    /^echo "This prepares the VM/ { printf "%s", before; exit }
    { before = before $0 "\n" }
  ' "$repo/finalize.sh"
}

check "finalize.sh step 2 deletes the proxy settings setup-alpine wrote, which may hold a login" 1 \
  "$(step_lines 2 | grep -c '^rm -f /etc/profile\.d/proxy\.sh ')"
# at the start of a line, so outside the if of the folder: the history goes on a run after the folder is gone too
check "finalize.sh step 3 deletes root's shell history on every run" 1 \
  "$(step_lines 3 | grep -c '^rm -f /root/\.ash_history ')"
check "finalize.sh checks that AppArmor is on before it changes anything" 1 \
  "$(checks_first | grep -c '^if ! apparmor_enabled; then$')"
check "finalize.sh without AppArmor: says that nothing was changed" 1 \
  "$(checks_first | grep -c 'AppArmor is not turned on.*Nothing was changed\.')"

if [ "$failed" -eq 0 ]; then
  echo "finalize test: PASS"
else
  exit 1
fi
