#!/bin/sh
# Tests infra/boot/host-ip.sh against a fake `ip` command. No root needed.
script="$(dirname "$0")/../infra/boot/host-ip.sh"
work="$(mktemp -d)" || exit 1
trap 'rm -rf "$work"' EXIT
mkdir "$work/bin" "$work/net"
failed=0

# The fake ip ignores its arguments and prints the lines of $work/ip-output.
cat > "$work/bin/ip" <<'FAKE'
#!/bin/sh
cat "$(dirname "$0")/../ip-output"
FAKE
chmod +x "$work/bin/ip"

addr_line() { # $1 = index, $2 = interface, $3 = address/prefix
  printf '%s: %s    inet %s brd 0.0.0.0 scope global %s\       valid_lft forever preferred_lft forever\n' "$1" "$2" "$3" "$2"
}

run_script() {
  PATH="$work/bin:$PATH" HOST_IP_DIR="$work/net" HOST_IP_WAIT=1 sh "$script" >/dev/null 2>&1
}

check() { # $1 = case name, $2 = expected, $3 = actual
  if [ "$2" != "$3" ]; then
    echo "FAIL: $1 (want '$2', got '$3')"
    failed=1
  fi
}

host_ip_content() {
  if [ -f "$work/net/host-ip" ]; then cat "$work/net/host-ip"; else echo "(missing)"; fi
}

rm -f "$work/net/host-ip"
{
  addr_line 3 docker0 172.17.0.1/16
  addr_line 4 br-1a2b 172.18.0.1/16
  addr_line 7 chal-0123456789 172.16.0.1/24
  addr_line 2 ens33 192.168.56.20/24
} > "$work/ip-output"
run_script
code=$?
check "virtual interfaces first" "192.168.56.20" "$(host_ip_content)"
check "exit code of a normal run" "0" "$code"

mode="$(stat -c %a "$work/net/host-ip")"
check "file mode" "644" "$mode"
check "one line" "1" "$(wc -l < "$work/net/host-ip" | tr -d ' ')"

rm -f "$work/net/host-ip"
{
  addr_line 2 ens33 192.168.56.20/24
  addr_line 5 ens34 10.1.1.5/24
} > "$work/ip-output"
run_script
check "ens33 before ens34" "192.168.56.20" "$(host_ip_content)"

echo 10.9.9.9 > "$work/net/host-ip"
{
  addr_line 3 docker0 172.17.0.1/16
  addr_line 6 veth9 172.19.0.1/16
  addr_line 7 chal-0123456789 172.16.0.1/24
} > "$work/ip-output"
run_script
code=$?
check "stale file removed" "(missing)" "$(host_ip_content)"
check "exit code with no address" "0" "$code"

# a missing directory is created with mode 755, and a run leaves no temp files behind
{
  addr_line 2 ens33 192.168.56.20/24
} > "$work/ip-output"
PATH="$work/bin:$PATH" HOST_IP_DIR="$work/fresh/net" HOST_IP_WAIT=1 sh "$script" >/dev/null 2>&1
check "missing directory created" "192.168.56.20" "$(cat "$work/fresh/net/host-ip" 2>/dev/null)"
check "created directory mode" "755" "$(stat -c %a "$work/fresh/net")"
check "no temp files left" "host-ip" "$(ls "$work/fresh/net")"

# a failing write (fake mv) keeps the old file, leaves no temp file, prints nothing on stdout and still exits 0
mkdir "$work/failbin" "$work/failnet"
printf '#!/bin/sh
exit 1
' > "$work/failbin/mv"
chmod +x "$work/failbin/mv"
echo 10.9.9.9 > "$work/failnet/host-ip"
{
  addr_line 2 ens33 192.168.56.20/24
} > "$work/ip-output"
fail_stdout=$(PATH="$work/failbin:$work/bin:$PATH" HOST_IP_DIR="$work/failnet" HOST_IP_WAIT=1 sh "$script" 2>/dev/null)
fail_code=$?
check "write failure exit code" "0" "$fail_code"
check "write failure stdout" "" "$fail_stdout"
check "write failure keeps old file" "10.9.9.9" "$(cat "$work/failnet/host-ip")"
check "write failure leaves no temp file" "host-ip" "$(ls "$work/failnet")"

if [ "$failed" -eq 0 ]; then
  echo "host-ip test: PASS"
else
  exit 1
fi
