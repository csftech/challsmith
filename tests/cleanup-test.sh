#!/bin/sh
# Tests which account cleanup.sh runs docker compose as, with fake id, docker and sudo commands. No network needed.
# The system is the one the test runs on: root on Ubuntu switches to aps through sudo, root on Alpine runs compose
# itself, members of the docker group run it themselves, and anyone else is turned away with words for that system.
repo="$(cd "$(dirname "$0")/.." && pwd)"
work="$(mktemp -d)" || exit 1
trap 'rm -rf "$work"' EXIT
mkdir -p "$work/bin" "$work/app/infra/install"
cp "$repo/cleanup.sh" "$work/app/cleanup.sh"
cp "$repo/infra/install/"*.sh "$work/app/infra/install/"
failed=0

# docker and sudo write the command line they get to $CALL_LOG; id answers for the user in $FAKE_UID and $FAKE_GROUPS
cat > "$work/bin/docker" <<'FAKE'
#!/bin/sh
echo "docker $*" > "$CALL_LOG"
FAKE
cat > "$work/bin/sudo" <<'FAKE'
#!/bin/sh
echo "sudo $*" > "$CALL_LOG"
FAKE
cat > "$work/bin/id" <<'FAKE'
#!/bin/sh
case "$*" in
  -u) echo "$FAKE_UID" ;;
  -nG) echo "$FAKE_GROUPS" ;;
  *) echo "fake id: unexpected arguments: $*" >&2; exit 2 ;;
esac
FAKE
chmod +x "$work/bin/docker" "$work/bin/sudo" "$work/bin/id"

check() { # $1 = case name, $2 = expected, $3 = actual
  if [ "$2" != "$3" ]; then
    printf '%s\n' "FAIL: $1 (want '$2', got '$3')"
    failed=1
  fi
}

run_cleanup() { # $1 = uid, $2 = groups; sets $out, $code and $call
  rm -f "$work/call"
  out=$(PATH="$work/bin:$PATH" CALL_LOG="$work/call" FAKE_UID="$1" FAKE_GROUPS="$2" \
    sh "$work/app/cleanup.sh" --dry-run 2>&1 </dev/null)
  code=$?
  call=$(cat "$work/call" 2>/dev/null)
}

app=$(cd "$work/app" && pwd -P)
compose="docker compose -p challsmith --env-file $app/challsmith.env -f $app/infra/compose.yaml exec -T api python -m app.cli.cleanup --dry-run"

run_cleanup 1000 "users docker"
check "a member of the docker group runs compose itself" "$compose" "$call"

run_cleanup 1000 users
check "anyone else is turned away: exit code" 1 "$code"
if grep -qx 'ID=alpine' /etc/os-release; then
  check "anyone else is turned away on Alpine, which has no aps" \
    "Run as root: this user is not in the docker group." "$out"
else
  check "anyone else is turned away on Ubuntu" "Run as aps (or root): this user is not in the docker group." "$out"
fi

run_cleanup 0 root
if grep -qx 'ID=alpine' /etc/os-release; then
  check "root on Alpine runs compose itself" "$compose" "$call"
else
  check "root on Ubuntu switches to aps" "sudo -u aps sh $app/cleanup.sh --dry-run" "$call"
fi

if [ "$failed" -eq 0 ]; then
  echo "cleanup test: PASS"
else
  exit 1
fi
