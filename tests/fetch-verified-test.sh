#!/bin/sh
# Tests fetch_verified (infra/install/lib.sh) against a fake curl: the download skips TLS certificate checks only when
# GIT_SSL_NO_VERIFY is exactly "true", and the checksum is verified either way. No root and no network needed.
repo="$(cd "$(dirname "$0")/.." && pwd)"
work="$(mktemp -d)" || exit 1
trap 'rm -rf "$work"' EXIT
mkdir "$work/bin"
failed=0

# The fake curl appends its arguments to $CURL_LOG and writes the file named after -o:
# the checksum list when the name ends in .sums, the asset otherwise.
cat > "$work/bin/curl" <<'FAKE'
#!/bin/sh
echo "$*" >> "$CURL_LOG"
out=
while [ $# -gt 0 ]; do
  if [ "$1" = -o ]; then out=$2; fi
  shift
done
case "$out" in
  *.sums) echo "$LISTED_SHA256  ${LISTED_NAME:-asset.tar.gz}" > "$out" ;;
  *) echo payload > "$out" ;;
esac
FAKE
chmod +x "$work/bin/curl"

good_sha256="$(echo payload | sha256sum | cut -d' ' -f1)"
wrong_sha256=0000000000000000000000000000000000000000000000000000000000000000

check() { # $1 = case name, $2 = expected, $3 = actual
  if [ "$2" != "$3" ]; then
    echo "FAIL: $1 (want '$2', got '$3')"
    failed=1
  fi
}

# Runs fetch_verified with GIT_SSL_NO_VERIFY set to $1 ("unset" leaves it out) and $2 as the listed checksum.
# Sets $code; the curl arguments are then in $work/curl.log and stderr in $work/stderr.
fetch() {
  rm -f "$work/curl.log" "$work/out.bin" "$work/out.bin.sums"
  (
    if [ "$1" = unset ]; then unset GIT_SSL_NO_VERIFY; else export GIT_SSL_NO_VERIFY="$1"; fi
    PATH="$work/bin:$PATH" CURL_LOG="$work/curl.log" LISTED_SHA256="$2" \
      sh -c 'set -euo pipefail; . "$1"; fetch_verified https://example.test/dl/asset.tar.gz asset.tar.gz sums.txt "" "$2"' \
      fetch "$repo/infra/install/lib.sh" "$work/out.bin" 2> "$work/stderr"
  )
  code=$?
}

count() { # how many lines of file $2 contain $1
  grep -c -- "$1" "$2"
}

fetch true "$good_sha256"
check "true: exit code" "0" "$code"
check "true: both downloads skip the certificate check" "2" "$(count ' -k ' "$work/curl.log")"
check "true: the checksum list is fetched next to the asset" "1" "$(count 'https://example.test/dl/sums.txt' "$work/curl.log")"
check "true: the notice" "1" "$(count 'without TLS certificate checks' "$work/stderr")"

for value in unset "" 1 TRUE; do
  fetch "$value" "$good_sha256"
  check "'$value': exit code" "0" "$code"
  check "'$value': two downloads" "2" "$(wc -l < "$work/curl.log" | tr -d ' ')"
  check "'$value': certificates are checked" "0" "$(count ' -k ' "$work/curl.log")"
  check "'$value': no notice" "0" "$(count 'without TLS certificate checks' "$work/stderr")"
done

# sha256sum run on ./asset.tar.gz lists the name with the ./ in front
LISTED_NAME=./asset.tar.gz; export LISTED_NAME
fetch unset "$good_sha256"
check "a name listed as ./asset.tar.gz: exit code" "0" "$code"
unset LISTED_NAME

fetch true "$wrong_sha256"
check "true with a wrong checksum: exit code" "1" "$code"
check "true with a wrong checksum: reported" "1" "$(count 'Checksum mismatch' "$work/stderr")"

if [ "$failed" -eq 0 ]; then
  echo "fetch_verified test: PASS"
else
  exit 1
fi
