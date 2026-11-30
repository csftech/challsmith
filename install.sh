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
[ -z "${DOCKER_REGISTRY_MIRROR:-}" ] || echo "WARNING: DOCKER_REGISTRY_MIRROR in challsmith.env is no longer used: images are pulled through HTTP_PROXY. An earlier install may have left registry-mirrors in /etc/docker/daemon.json (the original is daemon.json.bak)." >&2
: "${HTTP_PROXY:=}" "${HTTPS_PROXY:=}" "${NO_PROXY:=}"
NO_PROXY_ALL="localhost,127.0.0.1,registry${NO_PROXY:+,$NO_PROXY}"
[ -z "$HTTP_PROXY$HTTPS_PROXY" ] || export http_proxy="$HTTP_PROXY" https_proxy="$HTTPS_PROXY" no_proxy="$NO_PROXY_ALL"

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
systemctl daemon-reload
systemctl enable --now docker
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

# 5d. Nexus login: kept only on the host (never in /opt/challsmith or an image); without a repo file the stored one stays
NEXUS_UTIL="$SRC/backend/app/utils/nexus_util.py"
CREDS=/etc/challsmith/secrets/nexus.credentials
install -d -m 700 /etc/challsmith/secrets
# temp dirs, some holding rendered credentials, are removed on any exit
chk= tmp= BUILD_SECRETS=
trap 'rm -rf ${chk:+"$chk"} ${tmp:+"$tmp"} ${BUILD_SECRETS:+"$BUILD_SECRETS"}' EXIT
trap 'exit 1' INT TERM HUP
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

# 6. copy repo
install -d -o aps -g aps -m 750 "$DEST"
OLD_ENV=/dev/null; [ ! -f "$ENVF" ] || { OLD_ENV="$(mktemp)"; cp "$ENVF" "$OLD_ENV"; }
rsync -a --chmod=o-rwx --exclude=.git --exclude=.env --exclude=nexus.credentials --exclude=.superpowers --exclude=infra/scenarios/bin "$SRC/" "$DEST/"
# the image sources must match the repo exactly: drop files an older version left behind (both build with COPY . .)
rsync -a --delete --chmod=o-rwx --exclude=.git --exclude=.env --exclude=node_modules --exclude=.next "$SRC/frontend/" "$DEST/frontend/"
rsync -a --delete --chmod=o-rwx --exclude=.git --exclude=.env --exclude=__pycache__ --exclude=.pytest_cache "$SRC/backend/" "$DEST/backend/"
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
# Build secrets live in an aps-only temp dir (compose and push.sh run as aps) until the scenarios are pushed.
BUILD_SECRETS="$(mktemp -d /run/challsmith-build.XXXXXX)"
chown aps:aps "$BUILD_SECRETS"; chmod 700 "$BUILD_SECRETS"
creds_arg=(); [ ! -f "$CREDS" ] || creds_arg=("$CREDS")
rc=0; python3 "$NEXUS_UTIL" "$BUILD_SECRETS" "${creds_arg[@]}" || rc=$?
[ "$rc" -eq 0 ] || { echo "Cannot generate the Nexus build secrets (see above), aborting." >&2; exit 1; }
chown aps:aps "$BUILD_SECRETS"/*
# sudo resets the environment, so NEXUS_SECRETS_DIR goes through env; it is set only for the build (see infra/compose.yaml)
# The lowercase proxy reaches compose itself, not the containers: BuildKit asks the client for registry tokens
# (Docker Hub's anonymous one too), and the daemon proxy does not cover that. Uppercase would change compose's ${NO_PROXY}.
dc() { sudo -u aps -H env ${NEXUS_SECRETS_DIR:+NEXUS_SECRETS_DIR="$NEXUS_SECRETS_DIR"} \
  ${http_proxy:+http_proxy="$http_proxy"} ${https_proxy:+https_proxy="$https_proxy"} ${no_proxy:+no_proxy="$no_proxy"} \
  docker compose --env-file "$ENVF" -f "$DEST/infra/compose.yaml" "$@"; }
NEXUS_SECRETS_DIR="$BUILD_SECRETS" dc up -d --build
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

# 9b. GitHub release artifacts (checksum-verified; oras: sha256, pulumi-docker: SHA-1): Pulumi docker plugin and oras.
# pulumi-docker version comes from infra/scenarios/go.mod; the oras version is defined here only.
ORAS_VERSION=1.4.0
PULUMI_DOCKER_VERSION="$(sed -n 's|.*pulumi-docker/sdk/v5 v||p' "$DEST/infra/scenarios/go.mod" | head -n1)"
[ -n "$PULUMI_DOCKER_VERSION" ] || { echo "Cannot read pulumi-docker version from infra/scenarios/go.mod" >&2; exit 1; }
: "${PULUMI_DOCKER_PLUGIN:=}" "${PULUMI_DOCKER_CHECKSUMS:=}" "${ORAS_TARBALL:=}" "${ORAS_CHECKSUMS:=}"

# fetch_verified <source url|path> <asset name> <checksums name> <local checksums file|""> <out file>
fetch_verified() {
  local src=$1 asset=$2 sums=$3 localsums=$4 out=$5 sf="$5.sums" want got
  case "$src" in
    http://*|https://*)
      curl -fL --retry 3 -o "$out" "$src" || { echo "Download failed: $src" >&2; exit 1; }
      curl -fL --retry 3 -o "$sf" "${src%/*}/$sums" || { echo "Checksum download failed: ${src%/*}/$sums" >&2; exit 1; } ;;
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

# oras binary
ORAS_BIN="$DEST/bin/oras"
if [ -x "$ORAS_BIN" ] && "$ORAS_BIN" version 2>/dev/null | grep -qE "^Version: +$ORAS_VERSION$"; then
  echo "oras $ORAS_VERSION already installed, skipping."
else
  asset="oras_${ORAS_VERSION}_linux_amd64.tar.gz"
  fetch_verified "${ORAS_TARBALL:-https://github.com/oras-project/oras/releases/download/v$ORAS_VERSION/$asset}" \
    "$asset" "oras_${ORAS_VERSION}_checksums.txt" "$ORAS_CHECKSUMS" "$tmp/$asset"
  mkdir "$tmp/oras"; tar -xzf "$tmp/$asset" -C "$tmp/oras" oras || { echo "Cannot extract oras from $asset" >&2; exit 1; }
  install -d -o aps -g aps -m 755 "$DEST/bin"
  install -o aps -g aps -m 755 "$tmp/oras/oras" "$ORAS_BIN"
  echo "oras $ORAS_VERSION installed."
fi

# No proxy for the golang build container: modules come from Nexus (anonymous read) or the official proxy.
sudo -u aps -H env NEXUS_GOPROXY="${NEXUS_GOPROXY:-}" NEXUS_GOSUMDB="${NEXUS_GOSUMDB:-}" \
  ORAS_BIN="$ORAS_BIN" "$DEST/infra/scenarios/push.sh" v1
rm -rf "$BUILD_SECRETS"
# chall-manager caches scenarios by reference (on disk and in memory), so a re-pushed :v1 is
# only picked up after clearing the cache and restarting it. Running instances are unaffected.
dc exec -T chall-manager rm -rf /root/.cache/chall-manager/oci
dc restart chall-manager >/dev/null

# 10. Burp Suite (merged Professional/Community installer; runs as Community without a licence)
# verify_sha256 <file> <expected sha256 | "">: empty expected = warn and skip; mismatch aborts.
verify_sha256() {
  local f=$1 want=$2 got
  if [ -z "$want" ]; then echo "WARNING: no BURP_SHA256 for a custom BURP_DOWNLOAD_URL or BURP_VERSION, skipping checksum verification." >&2; return 0; fi
  got="$(sha256sum "$f" | cut -d' ' -f1)"
  [ "$want" = "$got" ] || { echo "Checksum mismatch for Burp Suite (expected '$want', got $got), aborting." >&2; exit 1; }
}
# challsmith.env files copied from the old example pin the Community download URL: treat it as unset
# shortcut: only the quoted old line is detected; an unquoted one is cut at the & when sourced, so it is already unset (no notice), fine unless the URL form changes
case "${BURP_DOWNLOAD_URL:-}" in
  "https://portswigger.net/burp/releases/download?product=community&type=Linux")
    echo "Ignoring the old Burp Suite Community BURP_DOWNLOAD_URL in challsmith.env, using the pinned default."
    BURP_DOWNLOAD_URL= ;;
esac
BURP=/opt/BurpSuite
BURP_DEFAULT_VERSION=2026.11.2
BURP_VERSION="${BURP_VERSION:-$BURP_DEFAULT_VERSION}"
if [ -z "${BURP_DOWNLOAD_URL:-}" ] && [ "$BURP_VERSION" = "$BURP_DEFAULT_VERSION" ]; then
  : "${BURP_SHA256:=9f04ae260f559b7b75fdb0e12c7c82a046767212e35dbbb601e89c25cf4b6d3f}"
fi
if [ "$(cat "$BURP/.challsmith-version" 2>/dev/null)" = "$BURP_VERSION" ]; then
  echo "Burp Suite $BURP_VERSION already installed, skipping."
else
  curl -fsSL --retry 3 -o "$tmp/burp.sh" "${BURP_DOWNLOAD_URL:-https://portswigger.net/burp/releases/download?product=desktop&version=$BURP_VERSION&type=Linux}"
  verify_sha256 "$tmp/burp.sh" "${BURP_SHA256:-}"
  chmod +x "$tmp/burp.sh"
  rm -rf "$BURP"
  "$tmp/burp.sh" -q -dir "$BURP"
  echo "$BURP_VERSION" > "$BURP/.challsmith-version"
  echo "Burp Suite $BURP_VERSION installed."
fi
rm -f /usr/share/applications/burpsuite-community.desktop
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
