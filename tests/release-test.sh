#!/bin/sh
# Tests what release.sh hands docker compose, with fake id and docker commands. No network needed. The backup archive
# must reach compose's stdin unchanged; the Git login must reach compose through the environment, never as an argument;
# arguments release.sh does not take, and a user outside the docker group, start nothing.
repo="$(cd "$(dirname "$0")/.." && pwd)"
work="$(mktemp -d)" || exit 1
trap 'rm -rf "$work"' EXIT
mkdir -p "$work/bin" "$work/app/infra/install"
cp "$repo/release.sh" "$work/app/release.sh"
cp "$repo/infra/install/"*.sh "$work/app/infra/install/"
failed=0

# docker writes its arguments, one per line, to $CALL_LOG, the Git token of its environment to $TOKEN_LOG and its stdin
# to $STDIN_LOG; id answers for uid 1000 in the groups of $FAKE_GROUPS
cat > "$work/bin/docker" <<'FAKE'
#!/bin/sh
printf '%s\n' "$@" > "$CALL_LOG"
printf '%s\n' "${CHALLSMITH_GIT_TOKEN:-}" > "$TOKEN_LOG"
cat > "$STDIN_LOG"
FAKE
cat > "$work/bin/id" <<'FAKE'
#!/bin/sh
case "$*" in
  -u) echo 1000 ;;
  -nG) echo "$FAKE_GROUPS" ;;
  *) echo "fake id: unexpected arguments: $*" >&2; exit 2 ;;
esac
FAKE
chmod +x "$work/bin/docker" "$work/bin/id"

check() { # $1 = case name, $2 = expected, $3 = actual
  if [ "$2" != "$3" ]; then
    printf '%s\n' "FAIL: $1 (want '$2', got '$3')"
    failed=1
  fi
}

groups="users docker"
run_release() { # release.sh's arguments, run from $work by a user in $groups; sets $code
  rm -f "$work/call" "$work/token" "$work/stdin"
  (
    cd "$work" || exit 99
    PATH="$work/bin:$PATH" CALL_LOG="$work/call" TOKEN_LOG="$work/token" STDIN_LOG="$work/stdin" FAKE_GROUPS="$groups" \
      sh "$work/app/release.sh" "$@"
  ) > "$work/out" 2>&1
  code=$?
}

compose_ran() { # prints yes when the last run_release started docker
  if [ -e "$work/call" ]; then
    echo yes
  else
    echo no
  fi
}

usage_shown() { # prints yes when the last run_release printed the usage
  if grep -qxF -- "Usage: ./release.sh --git <URL> [--branch <branch>] [--dir <folder>]" "$work/out"; then
    echo yes
  else
    echo no
  fi
}

app=$(cd "$work/app" && pwd -P)
compose_call() { # the arguments compose gets, one per line, ending with those given
  printf '%s\n' compose --env-file "$app/challsmith.env" -f "$app/infra/compose.yaml" exec -T \
    -e CHALLSMITH_GIT_USER -e CHALLSMITH_GIT_TOKEN api python -m app.cli.release "$@"
}

# random bytes, so that every byte value has to come through, in a file whose name has a space
head -c 65536 /dev/urandom > "$work/my backup.tar.gz"
run_release "$work/my backup.tar.gz" </dev/null
check "a backup archive: exit code" 0 "$code"
check "a backup archive: compose's arguments" "$(compose_call --archive -)" "$(cat "$work/call" 2>/dev/null)"
if ! cmp -s "$work/my backup.tar.gz" "$work/stdin"; then
  echo "FAIL: a backup archive reaches compose's stdin unchanged"
  failed=1
fi

run_release "my backup.tar.gz" </dev/null
check "a backup archive given relative to the folder release.sh runs in: exit code" 0 "$code"
if ! cmp -s "$work/my backup.tar.gz" "$work/stdin" 2>/dev/null; then
  echo "FAIL: a backup archive given relative to the folder release.sh runs in reaches compose's stdin"
  failed=1
fi

token=fake-token-5f2a
export CHALLSMITH_GIT_USER=trainer CHALLSMITH_GIT_TOKEN="$token"
run_release --git https://git.example/challenges.git --branch dev --dir chals </dev/null
unset CHALLSMITH_GIT_USER CHALLSMITH_GIT_TOKEN
check "Git: exit code" 0 "$code"
check "Git: compose's arguments" \
  "$(compose_call --git https://git.example/challenges.git --branch dev --dir chals)" "$(cat "$work/call" 2>/dev/null)"
if grep -qF "$token" "$work/call"; then
  echo "FAIL: Git: the token is one of compose's arguments"
  failed=1
fi
check "Git: the token reaches compose through its environment" "$token" "$(cat "$work/token" 2>/dev/null)"

run_release --git https://git.example/challenges.git --verbose </dev/null
check "an option release.sh does not take: exit code" 2 "$code"
check "an option release.sh does not take: the usage" yes "$(usage_shown)"
check "an option release.sh does not take: compose is not run" no "$(compose_ran)"

run_release --git </dev/null
check "--git without a URL: exit code" 2 "$code"
check "--git without a URL: the usage" yes "$(usage_shown)"
check "--git without a URL: compose is not run" no "$(compose_ran)"

run_release </dev/null
check "no arguments: exit code" 2 "$code"
check "no arguments: the usage" yes "$(usage_shown)"
check "no arguments: compose is not run" no "$(compose_ran)"

run_release "$work/missing.tar.gz" </dev/null
check "a backup archive that does not exist: exit code" 1 "$code"
check "a backup archive that does not exist: compose is not run" no "$(compose_ran)"

groups=users
run_release "$work/my backup.tar.gz" </dev/null
check "a user outside the docker group: exit code" 1 "$code"
check "a user outside the docker group: compose is not run" no "$(compose_ran)"

if [ "$failed" -eq 0 ]; then
  echo "release test: PASS"
else
  exit 1
fi
