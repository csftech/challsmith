#!/bin/sh
# Boot-time: puts CTFd's address, which host-ip.sh found, on the login screen below the system's own lines of
# /etc/issue. The CTFd line and everything after it are rewritten on every run.
dir="${HOST_IP_DIR:-/etc/challsmith/net}"
issue="${ISSUE_FILE:-/etc/issue}"

address=$(cat "$dir/host-ip" 2>/dev/null)
# the api can write to $dir: only an IPv4 address reaches the console
case "$address" in
  *[!0-9.]*) address= ;;
esac
if [ -n "$address" ]; then
  line="CTFd: http://$address:8000"
else
  line="CTFd: this VM has no network address. Check its network adapter, then restart it."
fi

# the system's lines come before the first CTFd line; the command substitution drops the empty lines at their end
system_lines=$(awk '/^CTFd: / { exit } { print }' "$issue" 2>/dev/null)
if [ -n "$system_lines" ]; then
  printf '%s\n\n%s\n\n' "$system_lines" "$line" > "$issue"
else
  printf '%s\n\n' "$line" > "$issue"
fi
