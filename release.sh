#!/bin/sh
# Imports the challenges of a Git repository or a backup archive, publishes every challenge to CTFd and, once all of
# them are published, runs the pre-export cleanup, through app.cli.release in the api container, which prints a summary
# at the end. Alpine only, run as root or by a member of the docker group: on Ubuntu Desktop, the web app publishes.
# Usage: ./release.sh --git <URL> [--branch <branch>] [--dir <folder>]
#        ./release.sh <backup.tar.gz>
# A private repository takes its login from the environment: export CHALLSMITH_GIT_USER and CHALLSMITH_GIT_TOKEN first.
# no cd: a backup archive's path is relative to the folder release.sh is run from
here=$(dirname "$(readlink -f "$0")")
. "$here/infra/install/lib.sh"
os=$(system_id /etc/os-release) || exit 1
if [ "$os" != alpine ]; then
  echo "release.sh is for Alpine: on Ubuntu Desktop, publish from the web app." >&2
  exit 1
fi
. "$here/infra/install/alpine.sh"
# for dc_in, in infra/install/lib.sh, which shellcheck does not read: this folder is the install folder
DEST=$here
# shellcheck disable=SC2034
ENVF="$DEST/challsmith.env"
if [ "$(id -u)" -ne 0 ]; then
  id -nG | tr ' ' '\n' | grep -qx docker || { echo "Run as root: this user is not in the docker group." >&2; exit 1; }
fi

usage() {
  echo "Usage: ./release.sh --git <URL> [--branch <branch>] [--dir <folder>]" >&2
  echo "       ./release.sh <backup.tar.gz>" >&2
  echo "A private repository: export CHALLSMITH_GIT_USER and CHALLSMITH_GIT_TOKEN first." >&2
  exit 2
}

# check_options <arguments...>: the Git form takes --git, --branch and --dir, each with a value, and nothing else.
# app.cli.release checks the values.
check_options() {
  while [ $# -gt 0 ]; do
    case "$1" in
      --git|--branch|--dir)
        [ $# -ge 2 ] || usage
        shift 2
        ;;
      *)
        usage
        ;;
    esac
  done
}

# release_ended: whether app.cli.release has ended in the api container, asked every second for 60 seconds at most
release_ended() {
  deadline=$(( $(date +%s) + 60 ))
  while dc exec -T api pgrep -f app.cli.release >/dev/null 2>&1; do
    if [ "$(date +%s)" -ge "$deadline" ]; then
      return 1
    fi
    sleep 1
  done
}

# pass_sigint: SIGINT to app.cli.release in the api container. Right after release.sh has started, compose may not have
# started python yet, so when pkill finds nothing it tries once more a second later.
pass_sigint() {
  if dc exec -T api pkill -INT -f app.cli.release >/dev/null 2>&1; then
    return 0
  fi
  sleep 1
  dc exec -T api pkill -INT -f app.cli.release >/dev/null 2>&1
}

# stop_release: the trap of Ctrl-C, TERM and a hang-up. Compose ending does not end the release it started in the api
# container, so SIGINT goes on to it there, and the release ends its bulk publish as interrupted.
stop_release() {
  # a second signal ends release.sh at once instead of coming back here
  trap - INT TERM HUP
  if pass_sigint && release_ended; then
    echo "Release interrupted: run release.sh again to finish it." >&2
  else
    printf '%s\n' "The release may still be running in the api container. To stop it, run in $DEST:" >&2
    echo "  docker compose --env-file challsmith.env -f infra/compose.yaml exec -T api pkill -INT -f app.cli.release" >&2
  fi
  exit 130
}

input=/dev/null
case "${1:-}" in
  "")
    usage
    ;;
  -*)
    check_options "$@"
    ;;
  *)
    [ $# -eq 1 ] || usage
    if [ ! -f "$1" ] || [ ! -r "$1" ]; then
      printf '%s\n' "Cannot read the backup archive $1." >&2
      exit 1
    fi
    # stdin carries the archive: the api container cannot see the host's files
    input=$1
    set -- --archive -
    ;;
esac
trap stop_release INT TERM HUP
# In the background, since wait lets the trap run at once, where a command in the foreground holds it until the command
# ends. A command in the background reads /dev/null unless given its stdin. -e with a name only: compose takes the value
# from this environment, so the login is on no command line.
dc_in exec -T -e CHALLSMITH_GIT_USER -e CHALLSMITH_GIT_TOKEN api python -m app.cli.release "$@" < "$input" &
wait "$!"
