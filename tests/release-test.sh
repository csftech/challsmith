#!/bin/sh
# Tests what release.sh hands docker compose, with fake id and docker commands. No network needed. The backup archive
# must reach compose's stdin unchanged; the Git login must reach compose through the environment, never as an argument;
# arguments release.sh does not take, and a user outside the docker group, start nothing; a TERM (as a Ctrl-C) must go
# on to the release in the api container as SIGINT. These run on Alpine; on Ubuntu, release.sh must refuse to run.
repo="$(cd "$(dirname "$0")/.." && pwd)"
work="$(mktemp -d)" || exit 1
trap 'rm -rf "$work"' EXIT
mkdir -p "$work/bin" "$work/app/infra/install"
cp "$repo/release.sh" "$work/app/release.sh"
cp "$repo/infra/install/"*.sh "$work/app/infra/install/"
failed=0

# docker plays compose running the release in the api container: it writes its arguments, one per line, to $CALL_LOG,
# the Git token of its environment to $TOKEN_LOG and its stdin to $STDIN_LOG. With FAKE_RUNS_UNTIL_STOPPED set, the
# release goes on until pkill stops it, 20 s at most, and pgrep finds it until then; pkill adds its arguments to
# $STOP_LOG and finds nothing every time with FAKE_PKILL_FAILS=always, the first time with FAKE_PKILL_FAILS=once. id
# answers for uid 1000 in the groups of $FAKE_GROUPS.
cat > "$work/bin/docker" <<'FAKE'
#!/bin/sh
case "$*" in
  *" exec -T api pkill -INT -f app.cli.release")
    printf '%s\n' "$*" >> "$STOP_LOG"
    case "${FAKE_PKILL_FAILS:-}" in
      always)
        exit 1
        ;;
      once)
        # as when compose has not started python yet
        if [ ! -e "$WORK/pkill-tried" ]; then
          : > "$WORK/pkill-tried"
          exit 1
        fi
        ;;
    esac
    : > "$WORK/stopped"
    exit 0
    ;;
  *" exec -T api pgrep -f app.cli.release")
    [ -e "$WORK/running" ]
    exit
    ;;
esac
printf '%s\n' "$@" > "$CALL_LOG"
printf '%s\n' "${CHALLSMITH_GIT_TOKEN:-}" > "$TOKEN_LOG"
cat > "$STDIN_LOG"
if [ -n "${FAKE_RUNS_UNTIL_STOPPED:-}" ]; then
  : > "$WORK/running"
  waited=0
  while [ ! -e "$WORK/stopped" ] && [ "$waited" -lt 20 ]; do
    sleep 1
    waited=$((waited + 1))
  done
  rm -f "$WORK/running"
  exit 1
fi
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
  rm -f "$work/call" "$work/token" "$work/stdin" "$work/stop" "$work/stopped" "$work/running"
  (
    cd "$work" || exit 99
    PATH="$work/bin:$PATH" CALL_LOG="$work/call" TOKEN_LOG="$work/token" STDIN_LOG="$work/stdin" STOP_LOG="$work/stop" \
      WORK="$work" FAKE_GROUPS="$groups" sh "$work/app/release.sh" "$@"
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

printed() { # prints yes when release.sh printed the line given, in its last run
  if grep -qxF -- "$1" "$work/out"; then
    echo yes
  else
    echo no
  fi
}
usage="Usage: ./release.sh --git <URL> [--branch <branch>] [--dir <folder>]"

# Ctrl-C reaches release.sh and compose, while the release that compose started in the api container goes on: release.sh
# passes it on as SIGINT and waits for the release to end. A background job of a script ignores SIGINT, so TERM, which
# release.sh takes the same way, stands for it here. Every wait is bounded.
pkill_fails=
interrupt_release() { # runs release.sh with a release that goes on until stopped, then sends release.sh TERM; sets $code
  rm -f "$work/stop" "$work/stopped" "$work/running" "$work/pkill-tried"
  (
    cd "$work" || exit 99
    exec env PATH="$work/bin:$PATH" CALL_LOG="$work/call" TOKEN_LOG="$work/token" STDIN_LOG="$work/stdin" \
      STOP_LOG="$work/stop" WORK="$work" FAKE_GROUPS="$groups" FAKE_RUNS_UNTIL_STOPPED=1 FAKE_PKILL_FAILS="$pkill_fails" \
      sh "$work/app/release.sh" "$work/my backup.tar.gz"
  ) > "$work/out" 2>&1 </dev/null &
  release=$!
  waited=0
  while [ ! -e "$work/running" ] && [ "$waited" -lt 10 ]; do
    sleep 1
    waited=$((waited + 1))
  done
  kill -TERM "$release"
  waited=0
  while kill -0 "$release" 2>/dev/null && [ "$waited" -lt 30 ]; do
    sleep 1
    waited=$((waited + 1))
  done
  if kill -0 "$release" 2>/dev/null; then
    echo "FAIL: release.sh still runs 30 s after TERM"
    kill -KILL "$release"
    failed=1
  fi
  wait "$release"
  code=$?
  # ends a fake release that pkill did not stop
  : > "$work/stopped"
}

app=$(cd "$work/app" && pwd -P)
compose_call() { # the arguments compose gets, one per line, ending with those given
  printf '%s\n' compose --env-file "$app/challsmith.env" -f "$app/infra/compose.yaml" exec -T \
    -e CHALLSMITH_GIT_USER -e CHALLSMITH_GIT_TOKEN api python -m app.cli.release "$@"
}

finish() { # reports the result and ends the test
  if [ "$failed" -eq 0 ]; then
    echo "release test: PASS"
    exit 0
  fi
  exit 1
}

# release.sh runs on Alpine only, the system the cases below run on: on the Ubuntu Desktop that the test also runs on,
# it says why and starts nothing
if ! grep -qx 'ID=alpine' /etc/os-release; then
  run_release --git https://git.example/challenges.git </dev/null
  check "Ubuntu: exit code" 1 "$code"
  check "Ubuntu: the reason" yes "$(printed "release.sh is for Alpine: on Ubuntu Desktop, publish from the web app.")"
  check "Ubuntu: compose is not run" no "$(compose_ran)"
  finish
fi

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
check "an option release.sh does not take: the usage" yes "$(printed "$usage")"
check "an option release.sh does not take: compose is not run" no "$(compose_ran)"

run_release --git </dev/null
check "--git without a URL: exit code" 2 "$code"
check "--git without a URL: the usage" yes "$(printed "$usage")"
check "--git without a URL: compose is not run" no "$(compose_ran)"

run_release </dev/null
check "no arguments: exit code" 2 "$code"
check "no arguments: the usage" yes "$(printed "$usage")"
check "no arguments: compose is not run" no "$(compose_ran)"

run_release "$work/missing.tar.gz" </dev/null
check "a backup archive that does not exist: exit code" 1 "$code"
check "a backup archive that does not exist: compose is not run" no "$(compose_ran)"

interrupt_release
check "TERM: release.sh passes SIGINT on to the release in the api container" \
  "compose --env-file $app/challsmith.env -f $app/infra/compose.yaml exec -T api pkill -INT -f app.cli.release" \
  "$(cat "$work/stop" 2>/dev/null)"
check "TERM: exit code" 130 "$code"
check "TERM: the release was interrupted" yes "$(printed "Release interrupted: run release.sh again to finish it.")"

pkill_fails=once
interrupt_release
pkill_fails=
check "TERM before python has started: pkill tries again" 2 "$(grep -c . "$work/stop")"
check "TERM before python has started: exit code" 130 "$code"
check "TERM before python has started: the release was interrupted" yes \
  "$(printed "Release interrupted: run release.sh again to finish it.")"

pkill_fails=always
interrupt_release
pkill_fails=
check "TERM, pkill failing: exit code" 130 "$code"
check "TERM, pkill failing: the command to stop the release by hand" yes \
  "$(printed "  docker compose --env-file challsmith.env -f infra/compose.yaml exec -T api pkill -INT -f app.cli.release")"

groups=users
run_release "$work/my backup.tar.gz" </dev/null
check "a user outside the docker group: exit code" 1 "$code"
check "a user outside the docker group: compose is not run" no "$(compose_ran)"

finish
