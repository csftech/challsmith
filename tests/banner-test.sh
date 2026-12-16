#!/bin/sh
# Tests infra/boot/banner.sh, which puts CTFd's address on the login screen, on temp files. No root needed.
script="$(dirname "$0")/../infra/boot/banner.sh"
work="$(mktemp -d)" || exit 1
trap 'rm -rf "$work"' EXIT
mkdir "$work/net"
failed=0

check() { # $1 = case name, $2 = expected, $3 = actual
  if [ "$2" != "$3" ]; then
    printf '%s\n' "FAIL: $1 (want '$2', got '$3')"
    failed=1
  fi
}

run_banner() { # sets $code
  HOST_IP_DIR="$work/net" ISSUE_FILE="$work/issue" sh "$script" >/dev/null 2>&1
  code=$?
}

# the lines of Alpine's own /etc/issue, which ends with an empty line
alpine_lines='Welcome to Alpine Linux 3.25
Kernel \r on \m (\l)'
printf '%s\n\n' "$alpine_lines" > "$work/issue"
no_address="CTFd: this VM has no network address. Check its network adapter, then restart it."

echo 192.0.2.10 > "$work/net/host-ip"
run_banner
check "with an address: exit code" 0 "$code"
check "with an address: Alpine's lines, then CTFd's address" "$alpine_lines

CTFd: http://192.0.2.10:8000" "$(cat "$work/issue")"

run_banner
check "every boot: still one CTFd line" "$alpine_lines

CTFd: http://192.0.2.10:8000" "$(cat "$work/issue")"

rm "$work/net/host-ip"
run_banner
check "without an address: exit code" 0 "$code"
check "without an address: a line says so, in place of the address" "$alpine_lines

$no_address" "$(cat "$work/issue")"
check "without an address: the kernel line stays as it is" 1 "$(grep -cFx 'Kernel \r on \m (\l)' "$work/issue")"

# the api can write to the address folder: what reaches the console must be an address
printf '\033[2J192.0.2.10\n' > "$work/net/host-ip"
run_banner
check "a host-ip that is not an address is taken as none" "$alpine_lines

$no_address" "$(cat "$work/issue")"

if [ "$failed" -eq 0 ]; then
  echo "banner test: PASS"
else
  exit 1
fi
