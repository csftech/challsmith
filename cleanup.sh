#!/bin/sh
# Pre-export cleanup (instances, trainee users, sessions, unused images). Runs app.cli.cleanup inside the api container
# as the account that runs the stack: aps on Ubuntu, root on Alpine.
# Usage: ./cleanup.sh [--yes] [--dry-run] [--instances-only]   (asks for confirmation; see docs/en/release.md)
self=$(readlink -f "$0"); cd "$(dirname "$self")" || exit 1
. ./infra/install/lib.sh
os=$(system_id /etc/os-release) || exit 1
. "./infra/install/$os.sh"
if [ "$(id -u)" -eq 0 ]; then
  if [ "$os" = ubuntu ]; then exec sudo -u aps sh "$self" "$@"; fi
else
  id -nG | tr ' ' '\n' | grep -qx docker || { printf '%s\n' "Run as $COMPOSE_USER_HINT: this user is not in the docker group." >&2; exit 1; }
fi
t=; [ -t 0 ] || t=-T
exec docker compose -p challsmith --env-file "$PWD/challsmith.env" -f "$PWD/infra/compose.yaml" exec $t api python -m app.cli.cleanup "$@"
