#!/bin/sh
# Remove challsmith from this VM. Run as root: sudo ./uninstall.sh [--volumes] [--yes]
#   Removes every Docker container, image and network and the build cache (all of Docker, not only
#   challsmith's), the challsmith services and firewalls, /etc/challsmith and /opt/challsmith.
#   daemon.json keeps its address pools. Docker volumes stay, and so does /opt/challsmith/challsmith.env, whose passwords match their data.
#   --volumes  also remove every Docker volume and that challsmith.env (cannot be undone)
#   --yes      do not ask for confirmation
# The services, and what stays, differ between systems: os_uninstall and os_uninstall_kept in infra/install/<system>.sh.
set -eu

SRC="$(cd "$(dirname "$0")" && pwd)"
. "$SRC/infra/install/lib.sh"
os=$(system_id /etc/os-release) || exit 1
. "$SRC/infra/install/$os.sh"

DEST=/opt/challsmith
VOLUMES=0 YES=0
for a in "$@"; do
  case $a in
    --volumes) VOLUMES=1 ;;
    -y|--yes) YES=1 ;;
    *) printf '%s\n' "usage: ${SUDO_HINT}./uninstall.sh [--volumes] [--yes]" >&2; exit 2 ;;
  esac
done
[ "$(id -u)" -eq 0 ] || { printf '%s\n' "Run as root: ${SUDO_HINT}./uninstall.sh" >&2; exit 1; }
DOCKER=0; ! docker info >/dev/null 2>&1 || DOCKER=1
if [ "$DOCKER" -eq 0 ] && command -v docker >/dev/null; then
  printf '%s\n' "Docker is installed but not running, so its containers would stay without their firewalls. Start it ($DOCKER_START_HINT) and rerun. If Docker still does not start, see \"Docker does not start\" in docs/en/troubleshooting.md. Nothing was changed." >&2
  exit 1
fi

echo "This removes:"
echo "  - every Docker container, image and network, and the build cache (all of Docker, not only challsmith)"
if [ "$VOLUMES" -eq 1 ]; then
  echo "  - every Docker volume: the challenges, CTFd users and solves, the registry. This cannot be undone."
  printf '%s\n' "  - $DEST, /etc/challsmith (including the Nexus login), $SERVICES_TEXT"
else
  printf '%s\n' "  - $DEST except challsmith.env, /etc/challsmith (including the Nexus login), $SERVICES_TEXT"
fi
if [ "$YES" -eq 0 ]; then
  # the prompt goes to stderr, and only when someone types the answer
  [ ! -t 0 ] || printf 'Type yes to continue: ' >&2
  ans=; read -r ans || true
  [ "$ans" = yes ] || { echo "Aborted, nothing removed."; exit 1; }
fi

# services first, so the boot reset does not run against a half-removed stack
os_uninstall

if [ "$DOCKER" -eq 1 ]; then
  ids="$(docker ps -aq)"
  [ -z "$ids" ] || docker rm -f $ids >/dev/null
  # through a variable rather than a pipe, so a failed prune still stops the uninstall
  pruned="$(docker system prune -a -f)"
  printf '%s\n' "$pruned" | tail -n1
  if [ "$VOLUMES" -eq 1 ]; then
    pruned="$(docker volume prune -a -f)"
    printf '%s\n' "$pruned" | tail -n1
  fi
else
  echo "WARNING: Docker is not running, so no Docker resources were removed." >&2
fi

# after the Docker block: if removing the containers fails, set -e stops the uninstall with the rules still loaded
nft delete table inet challsmith_ops 2>/dev/null || true
nft delete table inet challsmith_instances 2>/dev/null || true
nft delete table inet challsmith_instance_host 2>/dev/null || true
rm -rf /etc/challsmith /run/challsmith-build.*
if [ "$VOLUMES" -eq 1 ]; then
  rm -rf "$DEST"
elif [ -d "$DEST" ]; then
  find "$DEST" -mindepth 1 -maxdepth 1 ! -name challsmith.env -exec rm -rf {} +
fi

echo
echo "challsmith removed. Kept (remove by hand if you no longer need them):"
if [ "$VOLUMES" -eq 0 ]; then
  if [ "$DOCKER" -eq 1 ]; then printf '%s\n' "  - Docker volumes: $(docker volume ls -q | tr '\n' ' ')"; fi
  [ ! -f "$DEST/challsmith.env" ] || printf '%s\n' "  - $DEST/challsmith.env (the generated passwords for those volumes; a reinstall reuses it)"
  printf '%s\n' "    Remove both with: ${SUDO_HINT}./uninstall.sh --volumes"
fi
os_uninstall_kept
echo "  - this repository, with your challsmith.env"
