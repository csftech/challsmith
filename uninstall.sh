#!/usr/bin/env bash
# Remove challsmith from this VM. Run: sudo ./uninstall.sh [--volumes] [--yes]
#   Removes every Docker container, image and network and the build cache (all of Docker, not only
#   challsmith's), the challsmith systemd units, the ops and instance firewalls, /etc/challsmith and /opt/challsmith.
#   daemon.json keeps its address pools. Docker volumes stay, and so does /opt/challsmith/challsmith.env, whose passwords match their data.
#   --volumes  also remove every Docker volume and that challsmith.env (cannot be undone)
#   --yes      do not ask for confirmation
set -euo pipefail

DEST=/opt/challsmith
VOLUMES=0 YES=0
for a in "$@"; do
  case $a in
    --volumes) VOLUMES=1 ;;
    -y|--yes) YES=1 ;;
    *) echo "usage: sudo ./uninstall.sh [--volumes] [--yes]" >&2; exit 2 ;;
  esac
done
[ "$(id -u)" -eq 0 ] || { echo "Run as root: sudo ./uninstall.sh" >&2; exit 1; }
DOCKER=0; ! docker info >/dev/null 2>&1 || DOCKER=1
if [ "$DOCKER" -eq 0 ] && command -v docker >/dev/null; then
  echo "Docker is installed but not running, so its containers would stay without their firewalls. Start it (sudo systemctl start challsmith-instance-firewall docker) and rerun. If Docker still does not start, see \"Docker does not start\" in docs/en/troubleshooting.md. Nothing was changed." >&2
  exit 1
fi

echo "This removes:"
echo "  - every Docker container, image and network, and the build cache (all of Docker, not only challsmith)"
if [ "$VOLUMES" -eq 1 ]; then
  echo "  - every Docker volume: the challenges, CTFd users and solves, the registry. This cannot be undone."
  echo "  - $DEST, /etc/challsmith (including the Nexus login), the challsmith systemd units and the ops and instance firewalls"
else
  echo "  - $DEST except challsmith.env, /etc/challsmith (including the Nexus login), the challsmith systemd units and the ops and instance firewalls"
fi
if [ "$YES" -eq 0 ]; then
  ans=; read -r -p "Type yes to continue: " ans || true
  [ "$ans" = yes ] || { echo "Aborted, nothing removed."; exit 1; }
fi

# units first, so the boot reset does not run against a half-removed stack
for u in challsmith-boot-reset.service challsmith-ops-firewall.service challsmith-instance-firewall.service; do
  systemctl disable --now "$u" >/dev/null 2>&1 || true
  rm -f "/etc/systemd/system/$u"
done
rm -f /etc/systemd/system/docker.service.d/challsmith-instance-firewall.conf
systemctl daemon-reload

if [ "$DOCKER" -eq 1 ]; then
  ids="$(docker ps -aq)"
  [ -z "$ids" ] || docker rm -f $ids >/dev/null
  docker system prune -a -f | tail -n1
  [ "$VOLUMES" -eq 0 ] || docker volume prune -a -f | tail -n1
else
  echo "WARNING: Docker is not running, so no Docker resources were removed." >&2
fi

# after the Docker block: if removing the containers fails, set -e stops the uninstall with the rules still loaded
nft delete table inet challsmith_ops 2>/dev/null || true
nft delete table inet challsmith_instances 2>/dev/null || true
rm -rf /etc/challsmith /run/challsmith-build.*
if [ "$VOLUMES" -eq 1 ]; then
  rm -rf "$DEST"
elif [ -d "$DEST" ]; then
  find "$DEST" -mindepth 1 -maxdepth 1 ! -name challsmith.env -exec rm -rf {} +
fi

echo
echo "challsmith removed. Kept (remove by hand if you no longer need them):"
if [ "$VOLUMES" -eq 0 ]; then
  if [ "$DOCKER" -eq 1 ]; then echo "  - Docker volumes: $(docker volume ls -q | tr '\n' ' ')"; fi
  [ ! -f "$DEST/challsmith.env" ] || echo "  - $DEST/challsmith.env (the generated passwords for those volumes; a reinstall reuses it)"
  echo "    Remove both with: sudo ./uninstall.sh --volumes"
fi
echo "  - Docker Engine, compose and buildx (packages)"
for f in /etc/systemd/system/docker.service.d/http-proxy.conf /etc/docker/daemon.json /etc/docker/daemon.json.bak \
  /etc/apt/apt.conf.d/90challsmith-proxy /opt/BurpSuite /usr/share/applications/burpsuite.desktop \
  /etc/firefox/policies/policies.json; do
  [ ! -e "$f" ] || echo "  - $f"
done
echo "  - the packages the installer added: curl gettext-base rsync openssl python3 nftables"
for u in aps ops; do
  ! id "$u" >/dev/null 2>&1 || echo "  - user $u and /home/$u ($(id -nG "$u" | tr ' ' ','))"
done
echo "  - this repository, with your challsmith.env"
