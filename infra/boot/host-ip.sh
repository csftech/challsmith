#!/bin/sh
# Boot-time detection of the VM's own IPv4 address, shared with chall-manager (scenarios read it) through
# $HOST_IP_DIR/host-ip. Always exits 0: without an address CTFd just shows VM-IP to trainees.
dir="${HOST_IP_DIR:-/etc/challsmith/net}"
wait_seconds="${HOST_IP_WAIT:-30}"

find_address() {
  # Docker's own interfaces (instance networks are chal-*) are skipped; the first remaining line is the primary NIC
  ip -4 -o addr show scope global | awk '$2 !~ /^(docker0|br-|veth|chal-)/ { sub("/.*", "", $4); print $4; exit }'
}

mkdir -p "$dir" && chmod 755 "$dir"

attempt=0
address=$(find_address)
while [ -z "$address" ] && [ "$attempt" -lt "$wait_seconds" ]; do
  sleep 1
  attempt=$((attempt + 1))
  address=$(find_address)
done

if [ -z "$address" ]; then
  rm -f "$dir/host-ip"
  echo "no host IP address found; CTFd will show VM-IP" >&2
  exit 0
fi

# same-directory temp file and rename, so a reader never sees a half-written file
tmp=$(mktemp "$dir/host-ip.XXXXXX") &&
  echo "$address" > "$tmp" &&
  chmod 644 "$tmp" &&
  mv -f "$tmp" "$dir/host-ip"
if [ $? -ne 0 ]; then
  [ -n "$tmp" ] && rm -f "$tmp"
  echo "could not write $dir/host-ip; the old file, if any, stays (CTFd shows VM-IP without one)" >&2
  exit 0
fi
echo "$address"
exit 0
