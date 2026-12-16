#!/bin/sh
# Tests the shared install functions of infra/install/lib.sh on temp files, with a fake dpkg-query.
# No root and no network needed.
set -u
repo="$(cd "$(dirname "$0")/.." && pwd)"
work="$(mktemp -d)" || exit 1
trap 'rm -rf "$work"' EXIT
mkdir "$work/bin"
failed=0

. "$repo/infra/install/lib.sh"

check() { # $1 = case name, $2 = expected, $3 = actual
  if [ "$2" != "$3" ]; then
    printf '%s\n' "FAIL: $1 (want '$2', got '$3')"
    failed=1
  fi
}

exists() { # prints whether path $1 exists
  if [ -e "$1" ]; then echo present; else echo missing; fi
}

# --- detect_os and system_id

# Answers dpkg-query -W -f='${db:Status-Abbrev}\n' 'ubuntu-desktop*' for the packages listed in $PACKAGES
# ("name status" lines): one status line per matching package, and exit 1 when none matches, as dpkg-query does.
cat > "$work/bin/dpkg-query" <<'FAKE'
#!/bin/sh
if [ "$*" != '-W -f=${db:Status-Abbrev}\n ubuntu-desktop*' ]; then
  echo "fake dpkg-query: unexpected arguments: $*" >&2
  exit 2
fi
found=1
while read -r name status; do
  case $name in
    ubuntu-desktop*)
      printf '%s \n' "$status"
      found=0
      ;;
  esac
done < "$PACKAGES"
if [ "$found" -eq 1 ]; then
  echo "dpkg-query: no packages found matching ubuntu-desktop*" >&2
fi
exit "$found"
FAKE
chmod +x "$work/bin/dpkg-query"

os_release() { # $1 = ID, $2 = VERSION_ID, $3 = PRETTY_NAME
  printf 'PRETTY_NAME="%s"\nVERSION_ID="%s"\nID=%s\n' "$3" "$2" "$1" > "$work/os-release"
}

detect() { # $1 = detect_os or system_id, $2 = the installed packages, one "name status" per line; sets $out, $code and $err
  printf '%s\n' "$2" > "$work/packages"
  out=$(
    PATH="$work/bin:$PATH"
    PACKAGES="$work/packages"
    export PACKAGES
    "$1" "$work/os-release" 2> "$work/stderr"
  )
  code=$?
  err=$(cat "$work/stderr")
}

for version in 26.04 24.04; do
  os_release ubuntu "$version" "Ubuntu $version LTS"

  detect detect_os "ubuntu-desktop-minimal ii
ubuntu-desktop un"
  check "Ubuntu $version with ubuntu-desktop-minimal: system" ubuntu "$out"
  check "Ubuntu $version with ubuntu-desktop-minimal: exit code" 0 "$code"

  detect detect_os "ubuntu-desktop ii"
  check "Ubuntu $version with ubuntu-desktop only: system" ubuntu "$out"
  check "Ubuntu $version with ubuntu-desktop only: exit code" 0 "$code"

  detect detect_os "ubuntu-desktop-minimal rc
ubuntu-server ii"
  check "Ubuntu $version, a removed desktop package: exit code" 1 "$code"
  check "Ubuntu $version, a removed desktop package: nothing printed" "" "$out"
  check "Ubuntu $version, a removed desktop package: message" \
    "Ubuntu Desktop required: no ubuntu-desktop package is installed on Ubuntu $version LTS." "$err"

  detect detect_os "ubuntu-server ii"
  check "Ubuntu Server $version: exit code" 1 "$code"
  check "Ubuntu Server $version: message" \
    "Ubuntu Desktop required: no ubuntu-desktop package is installed on Ubuntu $version LTS." "$err"

  # uninstall.sh and the boot reset (cleanup.sh) still need to know the system there
  detect system_id "ubuntu-server ii"
  check "system_id on Ubuntu $version without a desktop package: system" ubuntu "$out"
  check "system_id on Ubuntu $version without a desktop package: exit code" 0 "$code"
done

os_release alpine 3.23.0 "Alpine Linux v3.23"
for detector in detect_os system_id; do
  detect "$detector" ""
  check "$detector on Alpine: system" alpine "$out"
  check "$detector on Alpine: exit code" 0 "$code"
done

os_release debian 13 "Debian GNU/Linux 13 (trixie)"
for detector in detect_os system_id; do
  detect "$detector" ""
  check "$detector on Debian: exit code" 1 "$code"
  check "$detector on Debian: nothing printed" "" "$out"
  check "$detector on Debian: message" \
    "Unsupported system (Debian GNU/Linux 13 (trixie)): challsmith installs on Ubuntu Desktop or Alpine." "$err"
done

# --- set_env_value

printf 'A=1\nK=old\nK2=keep\n' > "$work/env"
chmod 600 "$work/env"
set_env_value "$work/env" K new
check "set_env_value: an existing key is replaced in place" "A=1
K=new
K2=keep" "$(cat "$work/env")"

set_env_value "$work/env" B 2
check "set_env_value: a missing key is added at the end" "A=1
K=new
K2=keep
B=2" "$(cat "$work/env")"

value='p&q|r$s'"'"'"\ x'
set_env_value "$work/env" K "$value"
check "set_env_value: the value is written verbatim" "$value" "$(sed -n 's/^K=//p' "$work/env")"
check "set_env_value: the file keeps its mode" 600 "$(stat -c %a "$work/env")"
check "set_env_value: no temp file is left" "" "$(find "$work" -maxdepth 1 -name 'env.*')"

# --- fill_secret

NEW_SECRETS=" "
printf 'S=fromold\n' > "$work/old.env"
printf 'S=\nOTHER=x\n' > "$work/installed.env"
chmod 600 "$work/installed.env"

fill_secret "$work/installed.env" "$work/old.env" S 2> "$work/stderr"
check "fill_secret: the previous install's value is used" fromold "$(sed -n 's/^S=//p' "$work/installed.env")"
check "fill_secret: a value of the previous install is not new" " " "$NEW_SECRETS"
check "fill_secret: no warning when challsmith.env leaves it empty" "" "$(cat "$work/stderr")"

printf 'S=fromuser\n' > "$work/installed.env"
fill_secret "$work/installed.env" "$work/old.env" S 2> "$work/stderr"
check "fill_secret: a different value in challsmith.env is ignored" fromold "$(sed -n 's/^S=//p' "$work/installed.env")"
check "fill_secret: a different value in challsmith.env is reported" \
  "WARNING: S in challsmith.env differs from the installed value; ignored, keeping the installed one." \
  "$(cat "$work/stderr")"

printf 'S=fromuser\n' > "$work/installed.env"
fill_secret "$work/installed.env" /dev/null S
check "fill_secret: a first install keeps the value of challsmith.env" fromuser "$(sed -n 's/^S=//p' "$work/installed.env")"
check "fill_secret: a value of challsmith.env is not new" " " "$NEW_SECRETS"

printf 'S=\nOTHER=x\n' > "$work/installed.env"
fill_secret "$work/installed.env" /dev/null S
generated=$(sed -n 's/^S=//p' "$work/installed.env")
check "fill_secret: 32 bytes give 64 characters" 64 "${#generated}"
check "fill_secret: only hex characters" "" "$(printf '%s' "$generated" | tr -d '0-9a-f')"
check "fill_secret: a generated key is listed as new" " S " "$NEW_SECRETS"

fill_secret "$work/installed.env" /dev/null T 16
generated=$(sed -n 's/^T=//p' "$work/installed.env")
check "fill_secret: 16 bytes give 32 characters" 32 "${#generated}"
check "fill_secret: every generated key is listed" " S T " "$NEW_SECRETS"
check "fill_secret: the file keeps its mode" 600 "$(stat -c %a "$work/installed.env")"

# a previous env file that cannot be read must not lead to a new secret
printf 'U=\n' > "$work/installed.env"
fill_secret "$work/installed.env" "$work/missing.env" U 2>/dev/null
code=$?
check "fill_secret: an unreadable previous env file fails" 1 "$code"
check "fill_secret: an unreadable previous env file changes nothing" "U=" "$(cat "$work/installed.env")"

# --- render_setup_yaml

cat > "$work/setup.yaml.tmpl" <<'TEMPLATE'
admin:
  name: ${CTFD_ADMIN_NAME}
  email: ${CTFD_ADMIN_EMAIL}
  password: ${CTFD_ADMIN_PASSWORD}
other: ${CTFD_SECRET_KEY}
TEMPLATE
name='a&b|c/d'
email='x$y"z'"'"'@example.com'
password='p\1&q/${CTFD_ADMIN_NAME}'
(
  export CTFD_ADMIN_NAME="$name" CTFD_ADMIN_EMAIL="$email" CTFD_ADMIN_PASSWORD="$password"
  export CTFD_SECRET_KEY=not-for-the-template
  render_setup_yaml "$work/setup.yaml.tmpl" "$work/setup.yaml"
)
check "render_setup_yaml: the three values verbatim, other placeholders untouched" "admin:
  name: $name
  email: $email
  password: $password
other: \${CTFD_SECRET_KEY}" "$(cat "$work/setup.yaml")"

# --- copy_tree

src="$work/src"
dest="$work/dest"
mkdir -p "$src/.git" "$src/.superpowers" "$src/infra/scenarios/bin" "$src/infra/boot" \
  "$src/backend/app/__pycache__" "$src/backend/.pytest_cache" "$src/frontend/node_modules/pkg" "$src/frontend/.next"
for f in .git/config .superpowers/notes.md infra/scenarios/bin/oras backend/app/__pycache__/main.pyc \
  backend/.pytest_cache/state frontend/node_modules/pkg/index.js frontend/.next/build .env nexus.credentials \
  backend/app/main.py frontend/page.tsx challsmith.env infra/boot/host-ip.sh; do
  echo data > "$src/$f"
done
chmod 644 "$src/backend/app/main.py"
chmod 755 "$src/infra/boot/host-ip.sh"
mkdir -p "$dest/backend" "$dest/frontend"
echo old > "$dest/backend/stale.py"
echo old > "$dest/frontend/stale.js"
echo kept > "$dest/kept.txt"

copy_tree "$src" "$dest"
code=$?
check "copy_tree: exit code" 0 "$code"
for p in .git .superpowers infra/scenarios/bin backend/app/__pycache__ backend/.pytest_cache \
  frontend/node_modules frontend/.next .env nexus.credentials; do
  check "copy_tree: $p is not copied" missing "$(exists "$dest/$p")"
done
for p in backend/app/main.py frontend/page.tsx challsmith.env infra/boot/host-ip.sh; do
  check "copy_tree: $p is copied" data "$(cat "$dest/$p" 2>/dev/null)"
done
check "copy_tree: a backend file the source no longer has is removed" missing "$(exists "$dest/backend/stale.py")"
check "copy_tree: a frontend file the source no longer has is removed" missing "$(exists "$dest/frontend/stale.js")"
check "copy_tree: other files of the destination stay" kept "$(cat "$dest/kept.txt" 2>/dev/null)"
check "copy_tree: a script stays executable, without permissions for others" 750 "$(stat -c %a "$dest/infra/boot/host-ip.sh")"
check "copy_tree: nothing is open to others" "" "$(find "$dest" \( -perm -004 -o -perm -002 -o -perm -001 \) -print)"

# the repository cloned into the install folder itself
copy_tree "$src" "$src"
code=$?
check "copy_tree onto itself: exit code" 0 "$code"
check "copy_tree onto itself: backend stays" data "$(cat "$src/backend/app/main.py" 2>/dev/null)"
check "copy_tree onto itself: frontend stays" data "$(cat "$src/frontend/page.tsx" 2>/dev/null)"

if [ "$failed" -eq 0 ]; then
  echo "install lib test: PASS"
else
  exit 1
fi
