# What install.sh and uninstall.sh do the Ubuntu way: apt, systemd, useradd. Sourced, never run.
# install.sh sets SRC, HTTP_PROXY, HTTPS_PROXY and NO_PROXY_ALL before it calls these.

export DEBIAN_FRONTEND=noninteractive

os_check_version() {
  [ "${VERSION_ID:-}" = 26.04 ]
}

# packages (skip Docker if already usable; docker.io conflicts with docker-ce)
os_install_packages() {
  if [ -n "$HTTP_PROXY$HTTPS_PROXY" ]; then
    {
      [ -z "$HTTP_PROXY" ] || printf 'Acquire::http::Proxy "%s";\n' "$HTTP_PROXY"
      [ -z "$HTTPS_PROXY" ] || printf 'Acquire::https::Proxy "%s";\n' "$HTTPS_PROXY"
    } > /etc/apt/apt.conf.d/90challsmith-proxy
  fi
  apt-get update -y
  apt-get install -y curl python3 nftables
  if command -v docker >/dev/null && docker compose version >/dev/null 2>&1; then
    echo "Docker and compose plugin already present, skipping Docker install."
  else
    apt-get install -y docker.io docker-compose-v2 docker-buildx
  fi
}

# The proxy of the Docker daemon. Prints "changed" when Docker needs a restart to see it.
os_docker_proxy() {
  local dropin=/etc/systemd/system/docker.service.d/http-proxy.conf new
  install -d /etc/systemd/system/docker.service.d
  if [ -n "$HTTP_PROXY$HTTPS_PROXY" ]; then
    new="[Service]
Environment=\"HTTP_PROXY=$HTTP_PROXY\"
Environment=\"HTTPS_PROXY=$HTTPS_PROXY\"
Environment=\"NO_PROXY=$NO_PROXY_ALL\""
    if [ ! -f "$dropin" ] || [ "$(cat "$dropin")" != "$new" ]; then
      printf '%s\n' "$new" > "$dropin"
      echo changed
    fi
  elif [ -f "$dropin" ]; then
    rm "$dropin"
    echo changed
  fi
}

# instance firewall: Docker refuses to start without it, so it is loaded first
os_load_instance_firewall() {
  install -m 644 "$SRC/infra/firewall/challsmith-instance-firewall.service" /etc/systemd/system/challsmith-instance-firewall.service
  install -D -m 644 "$SRC/infra/firewall/docker-instance-firewall.conf" /etc/systemd/system/docker.service.d/challsmith-instance-firewall.conf
  systemctl daemon-reload
  systemctl enable challsmith-instance-firewall.service
  systemctl restart challsmith-instance-firewall.service
}

os_start_docker() {
  systemctl enable --now docker
}

os_restart_docker() {
  systemctl restart docker
}

# accounts (no passwords set here)
os_add_accounts() {
  local g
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
}

os_load_ops_firewall() {
  install -m 644 "$SRC/infra/firewall/challsmith-ops-firewall.service" /etc/systemd/system/challsmith-ops-firewall.service
  systemctl daemon-reload
  systemctl enable challsmith-ops-firewall.service
  systemctl restart challsmith-ops-firewall.service
}

# enabled, not started now; failures never block other units
os_enable_boot_reset() {
  install -m 644 "$SRC/infra/boot/challsmith-boot-reset.service" /etc/systemd/system/challsmith-boot-reset.service
  systemctl daemon-reload
  systemctl enable challsmith-boot-reset.service
}

# uninstall: units first, so the boot reset does not run against a half-removed stack
os_remove_services() {
  local u
  for u in challsmith-boot-reset.service challsmith-ops-firewall.service challsmith-instance-firewall.service; do
    systemctl disable --now "$u" >/dev/null 2>&1 || true
    rm -f "/etc/systemd/system/$u"
  done
  rm -f /etc/systemd/system/docker.service.d/challsmith-instance-firewall.conf
  systemctl daemon-reload
}

OS_START_HINT="sudo systemctl start challsmith-instance-firewall docker"
OS_KEPT_FILES="/etc/systemd/system/docker.service.d/http-proxy.conf /etc/apt/apt.conf.d/90challsmith-proxy"
OS_ADDED_PACKAGES="curl python3 nftables"
