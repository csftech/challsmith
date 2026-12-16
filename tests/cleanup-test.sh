#!/bin/sh
# Tests which account cleanup.sh runs docker compose as, with fake docker and sudo commands. No network needed.
# What it can check depends on who runs it: root on Alpine and members of the docker group run compose themselves,
# anyone else is turned away. Root on Ubuntu switches to aps through sudo, which needs a real Ubuntu Desktop.
repo="$(cd "$(dirname "$0")/.." && pwd)"
work="$(mktemp -d)" || exit 1
trap 'rm -rf "$work"' EXIT
mkdir -p "$work/bin" "$work/app/infra/install"
cp "$repo/cleanup.sh" "$work/app/cleanup.sh"
cp "$repo/infra/install/lib.sh" "$work/app/infra/install/lib.sh"
failed=0

# the fakes write the command line they get to $CALL_LOG
cat > "$work/bin/docker" <<'FAKE'
#!/bin/sh
echo "docker $*" > "$CALL_LOG"
FAKE
cat > "$work/bin/sudo" <<'FAKE'
#!/bin/sh
echo "sudo $*" > "$CALL_LOG"
FAKE
chmod +x "$work/bin/docker" "$work/bin/sudo"

check() { # $1 = case name, $2 = expected, $3 = actual
  if [ "$2" != "$3" ]; then
    printf '%s\n' "FAIL: $1 (want '$2', got '$3')"
    failed=1
  fi
}

out=$(PATH="$work/bin:$PATH" CALL_LOG="$work/call" sh "$work/app/cleanup.sh" --dry-run 2>&1 </dev/null)
code=$?
call=$(cat "$work/call" 2>/dev/null)
app=$(cd "$work/app" && pwd -P)
compose="docker compose -p challsmith --env-file $app/challsmith.env -f $app/infra/compose.yaml exec -T api python -m app.cli.cleanup --dry-run"

if [ "$(id -u)" -ne 0 ]; then
  if id -nG | tr ' ' '\n' | grep -qx docker; then
    check "a member of the docker group runs compose itself" "$compose" "$call"
  else
    check "anyone else is turned away: exit code" 1 "$code"
    check "anyone else is turned away: message" \
      "Run as aps (or root): this user is not in the docker group." "$(printf '%s\n' "$out" | tail -n 1)"
  fi
elif grep -qx 'ID=alpine' /etc/os-release; then
  check "root on Alpine runs compose itself" "$compose" "$call"
else
  echo "cleanup test: SKIP (root, but not on Alpine)"
  exit 0
fi

if [ "$failed" -eq 0 ]; then
  echo "cleanup test: PASS"
else
  exit 1
fi
