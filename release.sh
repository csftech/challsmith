#!/bin/sh
# Imports the challenges of a Git repository or a backup archive, publishes every challenge to CTFd and, once all of
# them are published, runs the pre-export cleanup, through app.cli.release in the api container, which prints a summary
# at the end. docker compose runs as the account that runs the stack: aps on Ubuntu, root on Alpine.
# Usage: ./release.sh --git <URL> [--branch <branch>] [--dir <folder>]
#        ./release.sh <backup.tar.gz>
# A private repository takes its login from the environment: export CHALLSMITH_GIT_USER and CHALLSMITH_GIT_TOKEN first.
# no cd: a backup archive's path is relative to the folder release.sh is run from
here=$(dirname "$(readlink -f "$0")")
. "$here/infra/install/lib.sh"
os=$(system_id /etc/os-release) || exit 1
. "$here/infra/install/$os.sh"
# for dc_in, in infra/install/lib.sh, which shellcheck does not read: this folder is the install folder
DEST=$here
# shellcheck disable=SC2034
ENVF="$DEST/challsmith.env"
if [ "$(id -u)" -ne 0 ]; then
  id -nG | tr ' ' '\n' | grep -qx docker || { printf '%s\n' "Run as $COMPOSE_USER_HINT: this user is not in the docker group." >&2; exit 1; }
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
    exec < "$1"
    set -- --archive -
    ;;
esac
# -e with a name only: compose takes the value from this environment, so the login is on no command line
dc_in exec -T -e CHALLSMITH_GIT_USER -e CHALLSMITH_GIT_TOKEN api python -m app.cli.release "$@"
