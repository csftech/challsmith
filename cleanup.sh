#!/bin/sh
# Pre-export cleanup (instances, trainee users, sessions, unused images). Runs app.cli.cleanup inside the api container
# as the account that runs the stack: aps on Ubuntu Desktop, root on Alpine.
# Usage: ./cleanup.sh [--yes] [--dry-run] [--instances-only]   (asks for confirmation; see docs/en/release.md)
self=$(readlink -f "$0"); cd "$(dirname "$self")" || exit 1
. ./infra/install/lib.sh
if [ "$(id -u)" -eq 0 ]; then
  os=$(detect_os /etc/os-release) || exit 1
  if [ "$os" = ubuntu ]; then exec sudo -u aps sh "$self" "$@"; fi
else
  id -nG | tr ' ' '\n' | grep -qx docker || { echo "Run as aps (or root): this user is not in the docker group." >&2; exit 1; }
fi
t=; [ -t 0 ] || t=-T
exec docker compose -p challsmith --env-file "$PWD/challsmith.env" -f "$PWD/infra/compose.yaml" exec $t api python -m app.cli.cleanup "$@"
