#!/bin/sh
# shellcheck disable=SC2034
# The Ubuntu Desktop part of install.sh and uninstall.sh, sourced after infra/install/lib.sh: apt, systemd, the aps
# and ops accounts with the ops firewall, Firefox and Burp Suite. The file of another system defines the same names.
# The settings below, and $changed set by os_docker_proxy, are read by the scripts that source this file, which is
# why shellcheck is told not to report them as unused.

OWNER=aps                     # owns /opt/challsmith and runs docker compose
ROOT_HINT='sudo ./install.sh' # how to run the installer as root
PROFILES=web                  # the compose profiles to start: the web app
CTFD_BIND=127.0.0.1           # the address CTFd's port 8000 is published on
CTFD_INDEX=index.md           # CTFd's home page, a file of infra/ctfd

# words of the messages of install.sh, uninstall.sh and cleanup.sh
SUDO_HINT='sudo '
DOCKER_START_HINT='sudo systemctl start challsmith-instance-firewall docker'
SERVICES_TEXT='the challsmith systemd units and the ops and instance firewalls'
COMPOSE_USER_HINT='aps (or root)'

export DEBIAN_FRONTEND=noninteractive

# apt's proxy and the packages (Docker only when it is not usable yet: docker.io conflicts with docker-ce)
os_packages() {
  if [ -n "$HTTP_PROXY$HTTPS_PROXY" ]; then
    {
      [ -z "$HTTP_PROXY" ] || printf 'Acquire::http::Proxy "%s";\n' "$HTTP_PROXY"
      [ -z "$HTTPS_PROXY" ] || printf 'Acquire::https::Proxy "%s";\n' "$HTTPS_PROXY"
    } > /etc/apt/apt.conf.d/90challsmith-proxy
  else
    # the proxy was taken out of challsmith.env: apt stops using it, as Docker does (os_docker_proxy)
    rm -f /etc/apt/apt.conf.d/90challsmith-proxy
  fi
  apt-get update -y
  apt-get install -y curl gettext-base rsync openssl python3 nftables open-vm-tools git
  if command -v docker >/dev/null && docker compose version >/dev/null 2>&1; then
    echo "Docker and compose plugin already present, skipping Docker install."
  else
    apt-get install -y docker.io docker-compose-v2 docker-buildx
  fi
}

# the Docker daemon's proxy, a systemd drop-in; sets changed=1 when it changes
os_docker_proxy() {
  local dropin new
  install -d /etc/systemd/system/docker.service.d
  dropin=/etc/systemd/system/docker.service.d/http-proxy.conf
  if [ -n "$HTTP_PROXY$HTTPS_PROXY" ]; then
    new="[Service]
Environment=\"HTTP_PROXY=$HTTP_PROXY\"
Environment=\"HTTPS_PROXY=$HTTPS_PROXY\"
Environment=\"NO_PROXY=$NO_PROXY_ALL\""
    if [ ! -f "$dropin" ] || [ "$(cat "$dropin")" != "$new" ]; then
      printf '%s\n' "$new" > "$dropin"
      changed=1
    fi
  elif [ -f "$dropin" ]; then
    rm "$dropin"
    changed=1
  fi
}

# the unit that loads the instance firewall, and the drop-in that keeps Docker from starting without it
os_firewall_service() {
  install -m 644 "$SRC/infra/firewall/challsmith-instance-firewall.service" /etc/systemd/system/challsmith-instance-firewall.service
  install -D -m 644 "$SRC/infra/firewall/docker-instance-firewall.conf" /etc/systemd/system/docker.service.d/challsmith-instance-firewall.conf
  systemctl daemon-reload
  systemctl enable challsmith-instance-firewall.service
  systemctl restart challsmith-instance-firewall.service
}

os_docker_start() {
  systemctl enable --now docker
}

os_docker_restart() {
  systemctl restart docker
}

# the accounts (no passwords set here) and the ops firewall: no ops traffic to container networks or the registry
# (see infra/firewall/ops-firewall.nft)
os_accounts() {
  local group
  getent group docker >/dev/null || groupadd docker
  id aps >/dev/null 2>&1 || useradd -m -s /bin/bash aps
  usermod -aG docker aps
  if id ops >/dev/null 2>&1; then
    # an existing ops must not keep privileged groups
    for group in docker sudo adm lxd; do
      if id -nG ops | tr ' ' '\n' | grep -qx "$group"; then
        gpasswd -d ops "$group" >/dev/null
        echo "Removed ops from group $group."
      fi
    done
  else
    useradd -m -s /bin/bash ops
  fi
  install -D -m 644 "$SRC/infra/firewall/ops-firewall.nft" /etc/challsmith/ops-firewall.nft
  install -m 644 "$SRC/infra/firewall/challsmith-ops-firewall.service" /etc/systemd/system/challsmith-ops-firewall.service
  systemctl daemon-reload
  systemctl enable challsmith-ops-firewall.service
  systemctl restart challsmith-ops-firewall.service
}

# the instance reset at boot and on every Docker start (enabled, not started now; failures never block other units)
os_boot_service() {
  install -m 644 "$SRC/infra/boot/challsmith-boot-reset.service" /etc/systemd/system/challsmith-boot-reset.service
  systemctl daemon-reload
  systemctl enable challsmith-boot-reset.service
}

BURP=/opt/BurpSuite
BURP_URL="https://portswigger.net/burp/releases/download?product=desktop&type=Linux"

# Reads HTTP headers on stdin and prints the installer name, e.g. burpsuite_linux_v2026_11_3.sh from
# "Content-Disposition: attachment; filename=burpsuite_linux_v2026_11_3.sh; filename*=UTF-8''...".
# Header lines end in CRLF, the header name's case varies and the name may be quoted: hence tr and sed's I flag.
burp_installer_name() {
  tr -d '\r"' | sed -n 's/^content-disposition:.*filename=\([^;]*\).*/\1/Ip' | tail -n 1
}

# the Firefox policy and Burp Suite Desktop
os_extras() {
  local burp_latest burp_installed
  # Starting an instance creates Docker networks, which Firefox takes for a network change; it then closes requests
  # that get no data for 5 s and cuts CTFd's launch request (see infra/firefox/firefox_policy.py)
  install -d -m 755 /etc/firefox/policies
  firefox_policy="$(python3 "$SRC/infra/firefox/firefox_policy.py" /etc/firefox/policies/policies.json)" || exit 1

  # Burp Suite Desktop: one installer for Professional and Community; trainees choose Community at first launch.
  # Always the latest release. The download's content-disposition header names the installer, version included,
  # so a re-run reads only the headers and skips the 400+ MB download when that installer is already in place.
  # PortSwigger sends no checksum with the download, so the installer cannot be verified.
  # A failed probe only means we download again.
  burp_latest=$(curl -fsSI --retry 3 "$BURP_URL" | burp_installer_name || true)
  if [ -n "$burp_latest" ] && [ "$(cat "$BURP/.challsmith-version" 2>/dev/null)" = "$burp_latest" ]; then
    printf '%s\n' "Burp Suite is up to date ($burp_latest), skipping."
  else
    curl -fsSL --retry 3 -D "$DOWNLOAD_DIR/burp.headers" -o "$DOWNLOAD_DIR/burp.sh" "$BURP_URL"
    # A proxy's block page can come back with status 200: keep the working install unless this is the installer script.
    if [ "$(head -c 2 "$DOWNLOAD_DIR/burp.sh")" != '#!' ]; then
      echo "The Burp Suite download is not the installer script, aborting." >&2
      exit 1
    fi
    # Record what was actually downloaded: a CDN may answer HEAD and GET from different cache entries.
    burp_installed=$(burp_installer_name < "$DOWNLOAD_DIR/burp.headers")
    chmod +x "$DOWNLOAD_DIR/burp.sh"
    rm -rf "$BURP"
    "$DOWNLOAD_DIR/burp.sh" -q -dir "$BURP"
    printf '%s\n' "$burp_installed" > "$BURP/.challsmith-version"
    printf '%s\n' "Burp Suite installed (${burp_installed:-latest release})."
  fi
  cat > /usr/share/applications/burpsuite.desktop <<DESK
[Desktop Entry]
Type=Application
Name=Burp Suite
Exec=$BURP/BurpSuite
Terminal=false
Categories=Development;Security;
DESK
}

# nothing to do: AppArmor is on in Ubuntu from the start
os_last_step() {
  :
}

os_done_message() {
  local key
  cat <<MSG

challsmith installed. CTFd: http://127.0.0.1:8000
Web app: http://127.0.0.1:3000
TODO: set passwords with 'sudo passwd aps' and 'sudo passwd ops'.
Web app and CTFd admin passwords: sudo grep ADMIN_PASSWORD $ENVF
MSG
  # generated passwords are shown once, by the install that created them
  for key in WEB_ADMIN_PASSWORD CTFD_ADMIN_PASSWORD; do
    case "$NEW_SECRETS" in
      *" $key "*) printf '%s\n' "Generated $key: $(sed -n "s/^$key=//p" "$ENVF" | head -n 1)" ;;
    esac
  done
  if [ "$firefox_policy" = changed ]; then
    echo "Restart Firefox if it is open: the new Firefox policy applies from its next start."
  fi
}

# the systemd units and Docker's drop-in for the instance firewall
os_uninstall() {
  local unit
  for unit in challsmith-boot-reset.service challsmith-ops-firewall.service challsmith-instance-firewall.service; do
    systemctl disable --now "$unit" >/dev/null 2>&1 || true
    rm -f "/etc/systemd/system/$unit"
  done
  rm -f /etc/systemd/system/docker.service.d/challsmith-instance-firewall.conf
  systemctl daemon-reload
}

# what uninstall.sh leaves in place, besides the Docker volumes and this repository
os_uninstall_kept() {
  local file user
  echo "  - Docker Engine, compose and buildx (packages)"
  for file in /etc/systemd/system/docker.service.d/http-proxy.conf /etc/docker/daemon.json /etc/docker/daemon.json.bak \
    /etc/apt/apt.conf.d/90challsmith-proxy /opt/BurpSuite /usr/share/applications/burpsuite.desktop \
    /etc/firefox/policies/policies.json; do
    if [ -e "$file" ]; then
      printf '%s\n' "  - $file"
    fi
  done
  echo "  - the packages the installer added: curl gettext-base rsync openssl python3 nftables open-vm-tools git"
  for user in aps ops; do
    if id "$user" >/dev/null 2>&1; then
      printf '%s\n' "  - user $user and /home/$user ($(id -nG "$user" | tr ' ' ','))"
    fi
  done
}
