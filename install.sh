#!/usr/bin/env bash
# challsmith one-shot installer. Run: sudo ./install.sh (safe to re-run).
set -euo pipefail

SRC="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
DEST=/opt/challsmith
ENVF="$DEST/challsmith.env"
export DEBIAN_FRONTEND=noninteractive

# 1. preconditions
[ "$(id -u)" -eq 0 ] || { echo "Run as root: sudo ./install.sh" >&2; exit 1; }
. /etc/os-release
[ "${ID:-}" = ubuntu ] && [ "${VERSION_ID:-}" = 26.04 ] || { echo "Ubuntu 26.04 required (found ${PRETTY_NAME:-unknown})" >&2; exit 1; }
[ -f "$SRC/challsmith.env" ] || { echo "Missing challsmith.env: copy challsmith.env.example to challsmith.env and fill it in first." >&2; exit 1; }

# values may be single-quoted (e.g. URLs containing &), which sourcing handles
set -a; . "$SRC/challsmith.env"; set +a
[ -z "${GOPROXY:-}${GOSUMDB:-}" ] || echo "WARNING: GOPROXY and GOSUMDB in challsmith.env are no longer used; set NEXUS_GOPROXY and NEXUS_GOSUMDB instead." >&2
[ -z "${ORAS_TARBALL:-}${ORAS_CHECKSUMS:-}" ] || echo "WARNING: ORAS_TARBALL and ORAS_CHECKSUMS in challsmith.env are no longer used: the api builds and pushes the scenarios." >&2
[ -z "${DOCKER_REGISTRY_MIRROR:-}" ] || echo "WARNING: DOCKER_REGISTRY_MIRROR in challsmith.env is no longer used: images are pulled through HTTP_PROXY. An earlier install may have left registry-mirrors in /etc/docker/daemon.json (the original is daemon.json.bak)." >&2
[ -z "${BURP_VERSION:-}${BURP_DOWNLOAD_URL:-}${BURP_SHA256:-}" ] || echo "WARNING: BURP_VERSION, BURP_DOWNLOAD_URL and BURP_SHA256 in challsmith.env are no longer used: the installer always installs the latest Burp Suite Desktop from PortSwigger." >&2
: "${HTTP_PROXY:=}" "${HTTPS_PROXY:=}" "${NO_PROXY:=}"
NO_PROXY_ALL="localhost,127.0.0.1,registry${NO_PROXY:+,$NO_PROXY}"
[ -z "$HTTP_PROXY$HTTPS_PROXY" ] || export http_proxy="$HTTP_PROXY" https_proxy="$HTTPS_PROXY" no_proxy="$NO_PROXY_ALL"

# temp dirs, some holding rendered credentials, are removed on any exit
chk= tmp= BUILD_SECRETS=
scenarios_pushed=0
# On an upgrade from a version without the firewall, chall-manager still serves the old, unrestricted scenarios until
# this run pushes the new ones. A failure before that point must not leave it running. Docker may be absent or down
# (a fresh install failing at apt), and set -e must not cut the handler short.
on_exit() {
  local rc=$? ids
  set +e
  rm -rf ${chk:+"$chk"} ${tmp:+"$tmp"} ${BUILD_SECRETS:+"$BUILD_SECRETS"}
  if [ "$rc" -ne 0 ] && [ "$scenarios_pushed" -eq 0 ]; then
    ids="$(docker ps -q --filter label=com.docker.compose.project=challsmith --filter label=com.docker.compose.service=chall-manager 2>/dev/null)"
    if [ -n "$ids" ] && docker stop $ids >/dev/null 2>&1; then
      echo "chall-manager is stopped, so no instance starts on an old, unrestricted network. Fix the cause and rerun sudo ./install.sh." >&2
    fi
  fi
  exit "$rc"
}
trap on_exit EXIT
trap 'exit 1' INT TERM HUP

# Challenge instances can reach 192.168.0.0/16, so a proxy or Nexus host there would be open to them
warn_if_reachable_by_instances() {
  local url host
  for url in "$@"; do
    [ -n "$url" ] || continue
    # through the environment: a command line is readable in /proc, and a proxy URL may carry a login
    host="$(URL="$url" python3 -c '
import os, urllib.parse
try:
    print(urllib.parse.urlsplit(os.environ["URL"]).hostname or "")
except ValueError:
    print("")
')"
    [ -n "$host" ] || continue
    # the host name only: a proxy URL may carry a login
    if getent ahostsv4 "$host" | awk '$1 ~ /^192\.168\./ { found = 1 } END { exit !found }'; then
      echo "WARNING: $host is inside 192.168.0.0/16, which challenge instances can reach (docs/en/security.md)." >&2
    fi
  done
}

# 2. apt proxy
if [ -n "$HTTP_PROXY$HTTPS_PROXY" ]; then
  {
    [ -z "$HTTP_PROXY" ] || echo "Acquire::http::Proxy \"$HTTP_PROXY\";"
    [ -z "$HTTPS_PROXY" ] || echo "Acquire::https::Proxy \"$HTTPS_PROXY\";"
  } > /etc/apt/apt.conf.d/90challsmith-proxy
fi

# 3. packages (skip Docker if already usable; docker.io conflicts with docker-ce)
apt-get update -y
apt-get install -y curl gettext-base rsync openssl python3 nftables
if command -v docker >/dev/null && docker compose version >/dev/null 2>&1; then
  echo "Docker and compose plugin already present, skipping Docker install."
else
  apt-get install -y docker.io docker-compose-v2 docker-buildx
fi
# needs python3 from the apt step above
warn_if_reachable_by_instances "$HTTP_PROXY" "$HTTPS_PROXY" "${NEXUS_APK_URL:-}" "${NEXUS_PYPI_URL:-}" "${NEXUS_NPM_URL:-}" "${NEXUS_GOPROXY:-}"

# 4. docker daemon config; restart only when something changed
changed=0
install -d /etc/systemd/system/docker.service.d
dropin=/etc/systemd/system/docker.service.d/http-proxy.conf
if [ -n "$HTTP_PROXY$HTTPS_PROXY" ]; then
  new="[Service]
Environment=\"HTTP_PROXY=$HTTP_PROXY\"
Environment=\"HTTPS_PROXY=$HTTPS_PROXY\"
Environment=\"NO_PROXY=$NO_PROXY_ALL\""
  if [ ! -f "$dropin" ] || [ "$(cat "$dropin")" != "$new" ]; then echo "$new" > "$dropin"; changed=1; fi
elif [ -f "$dropin" ]; then
  rm "$dropin"; changed=1
fi
# Docker moves on to 192.168.0.0/16 once 172.17-172.31 are used up, and the firewall lets instances reach it
install -d /etc/docker
pools="$(python3 "$SRC/infra/firewall/docker_address_pools.py" /etc/docker/daemon.json)" || exit 1
[ "$pools" != changed ] || changed=1
# instance firewall: Docker refuses to start without it, so it is loaded first
install -D -m 644 "$SRC/infra/firewall/instance-firewall.nft" /etc/challsmith/instance-firewall.nft
install -m 644 "$SRC/infra/firewall/challsmith-instance-firewall.service" /etc/systemd/system/challsmith-instance-firewall.service
install -D -m 644 "$SRC/infra/firewall/docker-instance-firewall.conf" /etc/systemd/system/docker.service.d/challsmith-instance-firewall.conf
systemctl daemon-reload
systemctl enable challsmith-instance-firewall.service
systemctl restart challsmith-instance-firewall.service
systemctl enable --now docker
# a run that stopped before the restart left daemon.json new and Docker on its old pools;
# the expected JSON is POOLS in infra/firewall/docker_address_pools.py, in the format docker info prints
[ "$(docker info --format '{{json .DefaultAddressPools}}')" = '[{"Base":"172.16.0.0/12","Size":24}]' ] || changed=1
[ "$changed" -eq 0 ] || systemctl restart docker
# build secrets (Nexus logins) need BuildKit through buildx, and `--mount=type=secret,env=` needs the
# Dockerfile 1.10 frontend built into Engine 27+ (no `# syntax=` line: pulling the frontend fails behind the proxy)
docker buildx version >/dev/null 2>&1 || { echo "docker buildx is not available (needed for build secrets): install the docker buildx plugin and rerun." >&2; exit 1; }
engine="$(docker version --format '{{.Server.Version}}' 2>/dev/null || true)"
[ "${engine%%.*}" -ge 27 ] 2>/dev/null || { echo "Docker Engine 27 or newer is required (found ${engine:-none}): upgrade Docker and rerun." >&2; exit 1; }

# 5. accounts (no passwords set here)
getent group docker >/dev/null || groupadd docker
id aps >/dev/null 2>&1 || useradd -m -s /bin/bash aps
usermod -aG docker aps
if id ops >/dev/null 2>&1; then
  # an existing ops must not keep privileged groups
  for g in docker sudo adm lxd; do
    if id -nG ops | tr ' ' '\n' | grep -qx "$g"; then gpasswd -d ops "$g" >/dev/null; echo "Removed ops from group $g."; fi
  done
else
  useradd -m -s /bin/bash ops
fi

# 5b. ops firewall: no ops traffic to container networks or the registry (see infra/firewall/ops-firewall.nft)
install -D -m 644 "$SRC/infra/firewall/ops-firewall.nft" /etc/challsmith/ops-firewall.nft
install -m 644 "$SRC/infra/firewall/challsmith-ops-firewall.service" /etc/systemd/system/challsmith-ops-firewall.service
systemctl daemon-reload
systemctl enable challsmith-ops-firewall.service
systemctl restart challsmith-ops-firewall.service
# 5c. instance reset at boot and on every Docker start (enabled, not started now; failures never block other units)
install -m 644 "$SRC/infra/boot/challsmith-boot-reset.service" /etc/systemd/system/challsmith-boot-reset.service
systemctl daemon-reload
systemctl enable challsmith-boot-reset.service
# the listen address, VM IP and wait limit shared with chall-manager and the api; must exist before the stack starts (it is a bind mount)
install -d -m 755 /etc/challsmith/net
"$SRC/infra/boot/host-ip.sh"

# 5d. Nexus login: kept only on the host (never in /opt/challsmith or an image); without a repo file the stored one stays
NEXUS_UTIL="$SRC/backend/app/utils/nexus_util.py"
CREDS=/etc/challsmith/secrets/nexus.credentials
install -d -m 700 /etc/challsmith/secrets
if [ -f "$SRC/nexus.credentials" ]; then
  chk="$(mktemp -d)"
  rc=0; python3 "$NEXUS_UTIL" "$chk" "$SRC/nexus.credentials" || rc=$?
  rm -rf "$chk"
  [ "$rc" -eq 0 ] || { echo "nexus.credentials or a NEXUS_* URL in challsmith.env is invalid (see above), aborting." >&2; exit 1; }
  install -o root -g root -m 600 "$SRC/nexus.credentials" "$CREDS"
  # the repo copy would otherwise survive the cleanup and ship in the exported VM
  rm -f "$SRC/nexus.credentials"
  echo "Nexus credentials are now stored only in $CREDS (the repository copy was deleted)."
fi

# 5e. Firefox policy: starting an instance creates Docker networks, which Firefox takes for a network change; it then
# closes requests that get no data for 5 s and cuts CTFd's launch request (see infra/firefox/firefox_policy.py)
install -d -m 755 /etc/firefox/policies
firefox_policy="$(python3 "$SRC/infra/firefox/firefox_policy.py" /etc/firefox/policies/policies.json)" || exit 1

# 6. copy repo
install -d -o aps -g aps -m 750 "$DEST"
OLD_ENV=/dev/null; [ ! -f "$ENVF" ] || { OLD_ENV="$(mktemp)"; cp "$ENVF" "$OLD_ENV"; }
rsync -a --chmod=o-rwx --exclude=.git --exclude=.env --exclude=nexus.credentials --exclude=.superpowers --exclude=infra/scenarios/bin "$SRC/" "$DEST/"
# the image sources must match the repo exactly: drop files an older version left behind (both build with COPY . .)
rsync -a --delete --chmod=o-rwx --exclude=.git --exclude=.env --exclude=node_modules --exclude=.next "$SRC/frontend/" "$DEST/frontend/"
rsync -a --delete --chmod=o-rwx --exclude=.git --exclude=.env --exclude=__pycache__ --exclude=.pytest_cache "$SRC/backend/" "$DEST/backend/"
# leftovers of the oras-based install: they would land in the api image and every scenario build context
rm -rf "$DEST/infra/scenarios/push.sh" "$DEST/infra/scenarios/bin" "$DEST/bin/oras"
rmdir "$DEST/bin" 2>/dev/null || true
chown -R aps:aps "$DEST"
chmod 750 "$DEST"
chmod 600 "$ENVF"

# 7. secrets: fill only when empty (rsync replaced the env file, so prefer the previous install's value)
NEW_SECRETS=" "
fill() { # $1 = key, $2 = random bytes (default 32); an installed non-empty value always wins
  old="$(sed -n "s/^$1=//p" "$OLD_ENV" | head -n1)"
  cur="$(sed -n "s/^$1=//p" "$ENVF" | head -n1)"
  if [ -n "$old" ]; then
    [ -z "$cur" ] || [ "$cur" = "$old" ] || echo "WARNING: $1 in challsmith.env differs from the installed value; ignored, keeping the installed one." >&2
    val="$old"
  elif [ -z "$cur" ]; then
    val="$(openssl rand -hex "${2:-32}")"; NEW_SECRETS+="$1 "
  else
    return 0
  fi
  # awk with ENVIRON writes the value verbatim (sed would expand & and choke on |), and cat keeps the file mode
  t="$(mktemp "$ENVF.XXXXXX")"
  K="$1" V="$val" awk 'index($0, ENVIRON["K"] "=") == 1 {print ENVIRON["K"] "=" ENVIRON["V"]; d = 1; next} {print} END {if (!d) print ENVIRON["K"] "=" ENVIRON["V"]}' "$ENVF" > "$t"
  cat "$t" > "$ENVF"; rm -f "$t"
}
fill CTFD_SECRET_KEY
fill CTFD_DB_PASSWORD
fill APP_DB_PASSWORD
fill WEB_ADMIN_PASSWORD 16
fill CTFD_ADMIN_PASSWORD 16
[ "$OLD_ENV" = /dev/null ] || rm -f "$OLD_ENV"

# 8. render ctfd-setup.yaml (reload env so generated secrets and admin values are current)
set -a; . "$ENVF"; set +a
envsubst '${CTFD_ADMIN_NAME} ${CTFD_ADMIN_EMAIL} ${CTFD_ADMIN_PASSWORD}' \
  < "$DEST/infra/ctfd/setup.yaml.tmpl" > "$DEST/infra/ctfd/setup.yaml"
chown aps:aps "$DEST/infra/ctfd/setup.yaml"
chmod 600 "$DEST/infra/ctfd/setup.yaml"

# 9. start the stack, wait for the registry, push scenarios
# Build secrets live in an aps-only temp dir (compose runs as aps); only `dc up --build` reads them.
BUILD_SECRETS="$(mktemp -d /run/challsmith-build.XXXXXX)"
chown aps:aps "$BUILD_SECRETS"; chmod 700 "$BUILD_SECRETS"
creds_arg=(); [ ! -f "$CREDS" ] || creds_arg=("$CREDS")
rc=0; python3 "$NEXUS_UTIL" "$BUILD_SECRETS" "${creds_arg[@]}" || rc=$?
[ "$rc" -eq 0 ] || { echo "Cannot generate the Nexus build secrets (see above), aborting." >&2; exit 1; }
chown aps:aps "$BUILD_SECRETS"/*
# sudo resets the environment, so NEXUS_SECRETS_DIR goes through env; it is set only for the build (see infra/compose.yaml)
# The lowercase proxy reaches compose itself, not the containers: BuildKit asks the client for registry tokens
# (Docker Hub's anonymous one too), and the daemon proxy does not cover that. Uppercase would change compose's ${NO_PROXY}.
# stdin is /dev/null: `compose exec` reads stdin, and under sudo in a pipeline (`dc exec ... | awk`) reading the
# terminal from a background process group gets it stopped by SIGTTIN, which hung installs run from a terminal.
dc() { sudo -u aps -H env ${NEXUS_SECRETS_DIR:+NEXUS_SECRETS_DIR="$NEXUS_SECRETS_DIR"} \
  ${http_proxy:+http_proxy="$http_proxy"} ${https_proxy:+https_proxy="$https_proxy"} ${no_proxy:+no_proxy="$no_proxy"} \
  docker compose --env-file "$ENVF" -f "$DEST/infra/compose.yaml" "$@" </dev/null; }
NEXUS_SECRETS_DIR="$BUILD_SECRETS" dc up -d --build
rm -rf "$BUILD_SECRETS"
# a failed ctfd-setup would leave CTFd's open /setup page for the first visitor to claim admin
rc=0; dc wait ctfd-setup >/dev/null || rc=$?
[ "$rc" -eq 0 ] || { echo "ctfd-setup failed (exit $rc), see: docker compose -p challsmith logs ctfd-setup" >&2; exit 1; }
code="$(curl -s --noproxy '*' -o /dev/null -w '%{http_code}' http://127.0.0.1:8000/setup)"
[ "$code" = 302 ] || { echo "CTFd /setup returned $code, expected a redirect (CTFd not set up), aborting." >&2; exit 1; }
for _ in $(seq 60); do
  curl -fsS --noproxy '*' -o /dev/null http://127.0.0.1:5000/v2/ && break
  sleep 2
done
curl -fsS --noproxy '*' -o /dev/null http://127.0.0.1:5000/v2/ || { echo "Registry did not come up" >&2; exit 1; }

# The plugin reads PLUGIN_SETTINGS_CM_MANA_TOTAL only on CTFd's first start and then keeps the value in
# CTFd's config, so apply CM_MANA_TOTAL through CTFd's config API on every run (admin credentials come from the api container).
dc exec -T api python -c "import sys; from app.clients.ctfd_client import CtfdClient; from app.core.config import get_settings; s = get_settings(); CtfdClient(s.ctfd_url, s.ctfd_admin_name, s.ctfd_admin_password).set_config('chall-manager:chall-manager_mana_total', int(sys.argv[1]))" "${CM_MANA_TOTAL:-0}" \
  || { echo "Cannot apply CM_MANA_TOTAL to CTFd" >&2; exit 1; }

# 9b. GitHub release artifacts (checksum-verified; pulumi-docker publishes SHA-1): the Pulumi docker plugin.
# The pulumi-docker version comes from infra/scenarios/go.mod.
PULUMI_DOCKER_VERSION="$(sed -n 's|.*pulumi-docker/sdk/v5 v||p' "$DEST/infra/scenarios/go.mod" | head -n1)"
[ -n "$PULUMI_DOCKER_VERSION" ] || { echo "Cannot read pulumi-docker version from infra/scenarios/go.mod" >&2; exit 1; }
: "${PULUMI_DOCKER_PLUGIN:=}" "${PULUMI_DOCKER_CHECKSUMS:=}"

# fetch_verified <source url|path> <asset name> <checksums name> <local checksums file|""> <out file>
fetch_verified() {
  local src=$1 asset=$2 sums=$3 localsums=$4 out=$5 sf="$5.sums" want got insecure=
  # A company proxy that re-signs TLS fails curl's certificate check on the redirect to the release host.
  # GIT_SSL_NO_VERIFY=true is the setting for such a proxy, so only then curl skips the check (-k). The checksum
  # file then comes over the same kind of connection, so the check below only detects a damaged download.
  [ "${GIT_SSL_NO_VERIFY:-}" != true ] || insecure=1
  case "$src" in
    http://*|https://*)
      [ -z "$insecure" ] || echo "GIT_SSL_NO_VERIFY=true: downloading $asset without TLS certificate checks." >&2
      curl -fL ${insecure:+-k} --retry 3 -o "$out" "$src" || { echo "Download failed: $src" >&2; exit 1; }
      curl -fL ${insecure:+-k} --retry 3 -o "$sf" "${src%/*}/$sums" || { echo "Checksum download failed: ${src%/*}/$sums" >&2; exit 1; } ;;
    *)
      [ -f "$src" ] || { echo "Local file not found: $src" >&2; exit 1; }
      cp "$src" "$out"
      if [ -n "$localsums" ]; then cp "$localsums" "$sf"; else sf=; echo "WARNING: no checksum file for local $asset, skipping checksum verification." >&2; fi ;;
  esac
  if [ -n "$sf" ]; then
    want="$(awk -v f="$asset" '{n=$2; sub(/^[.][/]/,"",n)} n==f {print $1}' "$sf")"
    case ${#want} in 40) got="$(sha1sum "$out" | cut -d' ' -f1)" ;; *) got="$(sha256sum "$out" | cut -d' ' -f1)" ;; esac  # pulumi-docker publishes SHA-1 only
    [ -n "$want" ] && [ "$want" = "$got" ] || { echo "Checksum mismatch for $asset (expected '${want:-none}', got $got), aborting." >&2; exit 1; }
  fi
  chmod 644 "$out"
}

tmp="$(mktemp -d)"; chmod 755 "$tmp"

# pulumi docker plugin, installed into chall-manager's Pulumi home (volume cm-pulumi)
if dc exec -T chall-manager pulumi plugin ls 2>/dev/null | awk -v v="$PULUMI_DOCKER_VERSION" '$1=="docker" && $2=="resource" && $3==v {f=1} END {exit !f}'; then
  echo "Pulumi docker plugin $PULUMI_DOCKER_VERSION already installed, skipping."
else
  asset="pulumi-resource-docker-v$PULUMI_DOCKER_VERSION-linux-amd64.tar.gz"
  fetch_verified "${PULUMI_DOCKER_PLUGIN:-https://github.com/pulumi/pulumi-docker/releases/download/v$PULUMI_DOCKER_VERSION/$asset}" \
    "$asset" "pulumi-docker_${PULUMI_DOCKER_VERSION}_checksums.txt" "$PULUMI_DOCKER_CHECKSUMS" "$tmp/$asset"
  dc cp "$tmp/$asset" chall-manager:/tmp/plugin.tar.gz
  dc exec -T chall-manager pulumi plugin install resource docker "v$PULUMI_DOCKER_VERSION" --file /tmp/plugin.tar.gz \
    || { echo "Pulumi docker plugin install failed" >&2; exit 1; }
  dc exec -T chall-manager rm -f /tmp/plugin.tar.gz
  echo "Pulumi docker plugin $PULUMI_DOCKER_VERSION installed."
fi

# The api builds the scenarios (BuildKit), pushes them to the registry and restarts chall-manager.
dc exec -T api python -u -m app.cli.scenarios \
  || { echo "Building the scenarios failed (see the output above)." >&2; exit 1; }
scenarios_pushed=1

# 9c. Instances still on an old, unrestricted network (the instance firewall matches only chal-* bridges): started by
# the old scenarios during this upgrade, before the push above, or left by an earlier run that stopped before the Docker restart.
old_scenario_containers() { # prints how many running challenge containers use a network without a chal- bridge
  local n=0 c net
  # compose names its own containers challsmith-*, so this lists only instances
  for c in $(docker ps -q --filter name=^challenge-); do
    for net in $(docker inspect -f '{{range $name, $endpoint := .NetworkSettings.Networks}}{{$name}} {{end}}' "$c"); do
      case "$(docker network inspect -f '{{index .Options "com.docker.network.bridge.name"}}' "$net")" in
        chal-*) ;;
        *) n=$((n + 1)); break ;;
      esac
    done
  done
  echo "$n"
}
old="$(old_scenario_containers)"
if [ "$old" -gt 0 ]; then
  # the boot reset's script: it retries the instances-only cleanup until the restarted chall-manager answers
  "$DEST/infra/boot/reset-instances.sh" </dev/null \
    || { echo "Cannot reset the challenge instances (see above): run sudo $DEST/cleanup.sh --instances-only." >&2; exit 1; }
  echo "Found $old challenge container(s) on the old, unrestricted network: reset every instance, so none keeps it."
fi

# 10. Burp Suite Desktop: one installer for Professional and Community; trainees choose Community at first launch.
# Always the latest release. The download's content-disposition header names the installer, version included,
# so a re-run reads only the headers and skips the 400+ MB download when that installer is already in place.
# PortSwigger sends no checksum with the download, so the installer cannot be verified.
BURP=/opt/BurpSuite
BURP_URL="https://portswigger.net/burp/releases/download?product=desktop&type=Linux"
# Reads HTTP headers on stdin and prints the installer name, e.g. burpsuite_linux_v2026_11_3.sh from
# "Content-Disposition: attachment; filename=burpsuite_linux_v2026_11_3.sh; filename*=UTF-8''...".
# Header lines end in CRLF, the header name's case varies and the name may be quoted: hence tr and sed's I flag.
burp_installer_name() {
  tr -d '\r"' | sed -n 's/^content-disposition:.*filename=\([^;]*\).*/\1/Ip' | tail -n 1
}
# A failed probe only means we download again.
burp_latest=$(curl -fsSI --retry 3 "$BURP_URL" | burp_installer_name || true)
if [ -n "$burp_latest" ] && [ "$(cat "$BURP/.challsmith-version" 2>/dev/null)" = "$burp_latest" ]; then
  echo "Burp Suite is up to date ($burp_latest), skipping."
else
  curl -fsSL --retry 3 -D "$tmp/burp.headers" -o "$tmp/burp.sh" "$BURP_URL"
  # A proxy's block page can come back with status 200: keep the working install unless this is the installer script.
  if [ "$(head -c 2 "$tmp/burp.sh")" != '#!' ]; then
    echo "The Burp Suite download is not the installer script, aborting." >&2
    exit 1
  fi
  # Record what was actually downloaded: a CDN may answer HEAD and GET from different cache entries.
  burp_installed=$(burp_installer_name < "$tmp/burp.headers")
  chmod +x "$tmp/burp.sh"
  rm -rf "$BURP"
  "$tmp/burp.sh" -q -dir "$BURP"
  echo "$burp_installed" > "$BURP/.challsmith-version"
  echo "Burp Suite installed (${burp_installed:-latest release})."
fi
cat > /usr/share/applications/burpsuite.desktop <<DESK
[Desktop Entry]
Type=Application
Name=Burp Suite
Exec=$BURP/BurpSuite
Terminal=false
Categories=Development;Security;
DESK

# 11. done
cat <<MSG

challsmith installed. CTFd: http://127.0.0.1:8000
Web app: http://127.0.0.1:3000
TODO: set passwords with 'sudo passwd aps' and 'sudo passwd ops'.
Web app and CTFd admin passwords: sudo grep ADMIN_PASSWORD $ENVF
MSG
# generated passwords are shown once, by the install that created them
for k in WEB_ADMIN_PASSWORD CTFD_ADMIN_PASSWORD; do
  case "$NEW_SECRETS" in *" $k "*) echo "Generated $k: $(sed -n "s/^$k=//p" "$ENVF" | head -n1)" ;; esac
done
[ "$firefox_policy" != changed ] || echo "Restart Firefox if it is open: the new Firefox policy applies from its next start."
