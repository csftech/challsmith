English | [繁體中文](../zh-TW/install.md)

# Install

This page is for whoever sets up a VM: install on Ubuntu Desktop or Alpine, reinstall, uninstall, and the settings for a company network with a proxy and Nexus.

## Requirements

challsmith installs on two systems:

- Ubuntu 26.04 Desktop, the authoring VM, with internet access, directly or through the company proxies.
- Alpine Linux, the VM delivered to trainees:
  - a VM with UEFI firmware, so that `setup-alpine` installs GRUB: the installer turns AppArmor on through GRUB's kernel parameters;
  - the ext4 root file system that `setup-alpine` creates, with or without LVM: `finalize.sh` writes zeros to its unused blocks with zerofree, which handles ext2, ext3 and ext4 only;
  - internet access, directly or through the company proxy and Nexus.

Both need Docker Engine 27 or newer. The installer installs Docker and stops if the engine is older or `docker buildx` is missing.

## Install

On Ubuntu Desktop (for Alpine, see [Install on Alpine](#install-on-alpine)):

1. Copy the repository to the VM, then `cp challsmith.env.example challsmith.env` and edit it.
   - The CTFd admin name and email are required.
   - `CTFD_ADMIN_PASSWORD`, `WEB_ADMIN_PASSWORD` (the web app's password; `WEB_ADMIN_USER` is its user name, default `admin`), `CTFD_SECRET_KEY`, `CTFD_DB_PASSWORD` and `APP_DB_PASSWORD` (the web app's PostgreSQL) are generated when left empty.
   - The install that generates an admin password prints it once at the end. Later, read both with `sudo grep ADMIN_PASSWORD /opt/challsmith/challsmith.env`.
   - The installed values win over the repository's `challsmith.env` on every rerun, so to change one, edit `/opt/challsmith/challsmith.env` and rerun `sudo ./install.sh`.
   - The web app signs in to CTFd with the CTFd admin account.
   - `CM_MANA_TOTAL` is the per-user mana limit (default 0, unlimited; see [Mana](#mana)).
2. Run `sudo ./install.sh`. It is safe to re-run. It does the following:
   - installs Docker and writes the Docker daemon proxy settings;
   - creates the users `aps` (docker group) and `ops` (an existing `ops` is removed from the docker, sudo, adm and lxd groups);
   - installs the `ops` firewall and the instance firewall, and sets Docker's address pools to 172.16.0.0/12 in /24s in `/etc/docker/daemon.json` (see [The instance firewall](security.md#the-instance-firewall));
   - sets the Firefox preference `network.notify.changed` to false in `/etc/firefox/policies/policies.json` and keeps the other policies in that file: starting an instance changes the VM's network, and Firefox would cut the launch request (see [The link appears only after a reload](troubleshooting.md#the-link-appears-only-after-a-reload));
   - copies the repository to `/opt/challsmith` (`frontend/` and `backend/` are mirrored exactly, so files removed from the repository are removed there too);
   - starts the compose project and has the api build and push the scenarios;
   - installs the latest Burp Suite Desktop from PortSwigger. A re-run updates it when PortSwigger has released a newer version and otherwise skips the download.

   PortSwigger sends no checksum with the download, so the installer is not verified. On first launch Burp asks whether to use Professional or Community; trainees choose Community (no licence needed).
   Upgrading from a version without the instance firewall restarts Docker once because of the address pools, so running instances are reset as after a reboot. The challenges stay published, so players only start new instances from CTFd. An instance started while the install runs, before the new scenarios are pushed, would keep the old, unrestricted network: when the install finds one after the push, it resets every instance again and says so.
3. Set the passwords: `sudo passwd aps` and `sudo passwd ops`.
4. Open `http://127.0.0.1:8000` and log in to CTFd with the admin account (see step 1 for the password). The web app is at `http://127.0.0.1:3000`, with `WEB_ADMIN_USER` and `WEB_ADMIN_PASSWORD`.

If you change the CTFd admin password in CTFd, change `CTFD_ADMIN_PASSWORD` in `/opt/challsmith/challsmith.env` too and rerun `sudo ./install.sh`, otherwise the web app can no longer reach CTFd.

Installs from before the web app left a stale `/opt/challsmith/api` directory. The installer does not delete it, so you can remove it by hand.

### Mana

Mana is unlimited by default: with `CM_MANA_TOTAL=0` the CTFd plugin ignores mana, and a trainee can run instances of any number of challenges at once.

The per-challenge `mana` field in the web app (default 0) only matters when you set `CM_MANA_TOTAL` to a positive number, which then caps the sum of the mana of one user's running instances.

Existing installs copied `CM_MANA_TOTAL=5` from the old example. Change it to `0` in `challsmith.env` and rerun `sudo ./install.sh` to lift the limit.

### The CTFd home page

Every run of `sudo ./install.sh` sets the CTFd home page (the welcome page trainees see) from `infra/ctfd/index.md`. On Alpine it comes from `infra/ctfd/index-alpine.md`, written for trainees who open CTFd from their Kali VM.
To change the text, edit the file of your system in the repository and rerun `sudo ./install.sh` (`./install.sh` on Alpine).
Edits made to the home page in the CTFd admin UI are overwritten at the next install.

## Install on Alpine

On Alpine, the installer sets up CTFd for trainees only: no web app, no Burp Suite or Firefox settings, and no `aps` or `ops` account. Docker Compose runs as root, and CTFd listens on port 8000 on every address of the VM, so that trainees reach it from their Kali VM. Run everything as root:

1. Get the code: `apk add git`, then `git clone <challsmith repository URL>` and `cd challsmith`. In a company network:
   - before these commands, set the proxy in the current shell only: `export http_proxy=<proxy URL> https_proxy=<proxy URL>` (`finalize.sh` deletes root's shell history, so the command does not stay in the delivered VM);
   - keep the proxy login out of `/etc/apk/repositories` and out of Git's settings, such as `git config --global http.proxy`: those files stay in the delivered VM;
   - if you answered the proxy question of `setup-alpine`, `finalize.sh` deletes the `/etc/profile.d/proxy.sh` it wrote.
2. `cp challsmith.env.example challsmith.env` and edit it as on Ubuntu Desktop (see [Install](#install-1)). The CTFd admin name and email are required. In a company network, see [Company network](#company-network).
3. Run `./install.sh`. One run is enough. It does the following:
   - enables Alpine's community repository and installs Docker, nftables, zerofree, open-vm-tools and the other packages it needs;
   - installs the instance firewall and the boot service as the OpenRC services `challsmith-firewall` and `challsmith-boot`. At every boot, the boot service writes CTFd's address on the login screen and resets the challenge instances;
   - starts the same services as on Ubuntu Desktop, except the web app;
   - records the folder `install.sh` ran from, which `finalize.sh` deletes at the end;
   - sets up AppArmor as its last step.

   Its last lines show CTFd's address, the generated CTFd admin password and what to do next. The password is shown only by the run that generated it; later, read it with `grep CTFD_ADMIN_PASSWORD /opt/challsmith/challsmith.env`.
4. Reboot (`reboot`), which turns AppArmor on. From then on, the login screen shows CTFd's address on every boot, for example `CTFd: http://<VM-IP>:8000`.
5. Publish the challenges with `release.sh` (see [Release on Alpine](release.md#release-on-alpine)).

When the AppArmor step fails, for example on a VM that does not boot with GRUB, the install ends with `AppArmor is not turned on: fix the error above first.` and a non-zero exit code, and the lines above it say what to do (see [AppArmor is not on after the reboot](troubleshooting.md#apparmor-is-not-on-after-the-reboot)). The other steps are done by then, and `./install.sh` can run again once you have fixed the cause.

## Uninstall

`sudo ./uninstall.sh` removes challsmith from the VM. It lists what it will remove and asks you to type `yes` (`--yes` skips the question). It removes:

- every Docker container, image and network and the build cache (all of Docker, not only challsmith's, so do not run it where Docker is shared with other work);
- the challsmith systemd units, the `ops` firewall and the instance firewall (the unit, the Docker drop-in and the `inet challsmith_instances` table);
- `/etc/challsmith` (including the Nexus login) and `/opt/challsmith`.

What it keeps:

- The Docker volumes (challenges, CTFd users and solves, the registry with the scenarios and challenge images), together with `/opt/challsmith/challsmith.env`, whose generated passwords match them.
  A later `sudo ./install.sh` comes back with the same data (put `nexus.credentials` back first if you use Nexus). The listen address and the wait limit on the settings page are stored in `/etc/challsmith`, so after the reinstall they are back at their defaults, `0.0.0.0` and 30 seconds. Set them again if you had changed them (see [The settings page](authoring.md#the-settings-page)).
- Docker itself, the proxy settings and the address pools in `/etc/docker/daemon.json`, Burp Suite, the Firefox policy and the users `aps` and `ops`. The script lists everything it kept at the end.

`--volumes` removes every Docker volume and that `challsmith.env` as well, which cannot be undone.

On Alpine, run `./uninstall.sh` as root. It removes the OpenRC services `challsmith-firewall` and `challsmith-boot` and the challsmith block of `/etc/conf.d/docker`, which holds Docker's proxy settings. Besides the Docker volumes and `challsmith.env`, it keeps the packages the installer added, `/etc/docker/daemon.json`, the community repository in `/etc/apk/repositories`, `apparmor` in the `lsm=` kernel parameter of `/etc/default/grub`, and the CTFd line of the login screen in `/etc/issue`.

## Company network

### The proxy

On the host, apt and the GitHub release downloads go through the company proxy, and the Docker daemon pulls images through it. On Alpine, apk takes apt's place, `release.sh` fetches from Git through the proxy as the web app's Git sync does, and Docker's proxy settings are in `/etc/conf.d/docker`.

The docker client that starts an image build (compose during the install, the web app when publishing) gets the proxy as well, because BuildKit fetches the registry login token, Docker Hub's anonymous one included, through the client rather than the daemon.
The build's `RUN` steps are not given the proxy settings by default.
Only the steps that mount the proxy secrets below are given them.

Beyond that the proxy is used only for the `git clone` of the CTFd plugin (through the `clone_https_proxy` and `clone_no_proxy` build secrets, plus `GIT_SSL_NO_VERIFY`), the web app's Git sync and, through the secrets below, challenge builds. The web app reads its proxy from the files `upstream_http_proxy`, `upstream_https_proxy` and `upstream_no_proxy` in `/etc/challsmith/secrets` (directory `0700`, files `0600`, owner root), which `install.sh` writes from `HTTP_PROXY`, `HTTPS_PROXY` and `NO_PROXY` in `challsmith.env`.

Every challenge publish passes three BuildKit secrets to each service build: `https_proxy` (`HTTPS_PROXY`), `no_proxy` (`NO_PROXY`) and `git_ssl_no_verify` (`true` only when `GIT_SSL_NO_VERIFY` is exactly `true`, otherwise empty). They are empty files when no proxy is set. A proxy URL that carries a login is never given to builds, so `https_proxy` is then empty and the publish log says so. Only a build step that mounts them is given the proxy settings, but nothing on the build network stops a step from using a proxy whose address it knows. The `nginx-php-mongo` template mounts them in its composer step only, to reach GitHub. Scenario builds and the installer do not get them. To use them in your own Dockerfile, see [Using the company proxy in your own Dockerfile](authoring.md#using-the-company-proxy-in-your-own-dockerfile).

The packages that image builds install (apk, pip, npm, Go modules) still do not go through the proxy.
They come from Nexus when it is configured (see [Nexus package sources](#nexus-package-sources)), otherwise they need direct internet access, so inside the company network configure Nexus. Set these in `challsmith.env`:

| Key | Purpose |
|---|---|
| `HTTP_PROXY`, `HTTPS_PROXY`, `NO_PROXY` | apt, the Docker daemon (image pulls), the docker client of image builds (registry tokens), the GitHub release download of the Pulumi plugin, the Burp Suite download, the `git clone` of the CTFd plugin (`HTTPS_PROXY` and `NO_PROXY` only), the web app's Git sync and the proxy secrets of challenge builds. `localhost`, `127.0.0.1` and `registry` are always added to `NO_PROXY`. |

The proxy is never passed to the stack's service containers or to challenge containers (compose sets every proxy variable to empty, and the scenarios set them to empty in challenge containers with `NO_PROXY` and `no_proxy` set to `*`, because some clients, such as mongosh, treat an empty `ALL_PROXY` as a proxy), so challenge containers are never given the proxy settings. Challenge containers can only reach 192.168.0.0/16 (see [The instance firewall](security.md#the-instance-firewall)), so they cannot connect to the company proxy, which sits in another private range. `install.sh` warns (host name only) when the host of `HTTP_PROXY`, `HTTPS_PROXY` or a `NEXUS_*` URL resolves inside 192.168.0.0/16, because instances could reach it.

### Scenario builds

The api builds the scenarios with `NEXUS_GOPROXY` and `NEXUS_GOSUMDB` (see [Nexus package sources](#nexus-package-sources)) or the official Go proxy. With Nexus, nothing in the scenario build needs `storage.googleapis.com` (the public proxy redirects some modules there, a mirror does not).

The build runs with `CGO_ENABLED=0`, `GOOS=linux` and `GOTOOLCHAIN=local`, so Go never downloads a toolchain: a `go.mod` newer than the `golang:1.27-alpine` image fails the build instead.

On the dev VM only (not part of the install), a native `go` older than `go.mod` downloads a toolchain for `go test`, which also goes to `storage.googleapis.com`. Use the golang container shown in [Tests](development.md#tests) instead.

### The Pulumi docker plugin

The installer downloads the Pulumi docker provider plugin from the GitHub releases (installed into the Pulumi home of chall-manager, volume `cm-pulumi`) and verifies it against the checksum file published next to it (pulumi-docker publishes SHA-1).

With the proxy variables set, this download needs no further configuration. If the proxy re-signs HTTPS traffic with its own certificate, set `GIT_SSL_NO_VERIFY=true`: the download then skips the TLS certificate check (`curl -k`).

To override the download, set `PULUMI_DOCKER_PLUGIN` to a different URL or to an absolute local file path.

- A URL is verified against the checksum file in the same directory.
- For a local file, set `PULUMI_DOCKER_CHECKSUMS` to a local checksum file, otherwise verification is skipped with a warning.
- The checksum file comes from the same host as the download, so this check detects corruption but not a compromised host. With `GIT_SSL_NO_VERIFY=true` both files are fetched without the certificate check, so it does not detect a tampered connection either.

The plugin version is read from `infra/scenarios/go.mod` (pulumi-docker v5.3.0), and a plugin you supply yourself must be that version.

### Keys that are no longer read

The keys `GOPROXY`, `GOSUMDB`, `DOCKER_REGISTRY_MIRROR`, `ORAS_TARBALL`, `ORAS_CHECKSUMS`, `BURP_VERSION`, `BURP_DOWNLOAD_URL` and `BURP_SHA256` of older versions are no longer read, and the installer warns when they are still set.

An earlier install with `DOCKER_REGISTRY_MIRROR` left `registry-mirrors` in `/etc/docker/daemon.json` (the original is in `daemon.json.bak`). Remove it by hand if the mirror is gone.

### PECL base images

The php-fpm base images that need PECL extensions are not built here, because the company has no PECL proxy. Build them outside and pull them through the company proxy. How to use them is in [PHP challenges with PECL extensions](authoring.md#php-challenges-with-pecl-extensions).

## Nexus package sources

Docker Hub images are still pulled through the proxy, but the packages that image builds install (apk, pip, npm, Go modules) can come from the company Nexus instead of the official sources. Everything here is optional: with none of it set, builds use the official sources as before.

- In `challsmith.env`, set any of `NEXUS_APK_URL`, `NEXUS_PYPI_URL`, `NEXUS_NPM_URL`, `NEXUS_GOPROXY` and `NEXUS_GOSUMDB` (see `challsmith.env.example`). The URLs carry no login. `NEXUS_GOPROXY` and `NEXUS_GOSUMDB` also serve the scenario build.
- Put the login in `nexus.credentials` next to `challsmith.env` (copy `nexus.credentials.example`): two lines, `NEXUS_USER=` and `NEXUS_PASSWORD=`. Leave the file out if your Nexus needs no login.
- `sudo ./install.sh` moves the file to `/etc/challsmith/secrets/nexus.credentials` (directory `0700`, file `0600`, owner root). The copy in the repository is deleted, and nothing goes to `/opt/challsmith`. Without a new file in the repository, the stored one stays.
- `GIT_SSL_NO_VERIFY=true` makes the `git clone` of the CTFd plugin and the download of the Pulumi plugin skip the TLS check, for a proxy with its own certificate. It also sets the `git_ssl_no_verify` secret of challenge builds, and only the exact value `true` counts.
- A plain-http Nexus works for apk, pip and npm (over http the login travels unencrypted on the company network). Go never gets the login, so the Go proxy and checksum repositories in Nexus need anonymous read. A Nexus whose certificate comes from an internal CA is not supported yet.
- The company proxy now serves only image pulls (the daemon, and the docker client of a build for registry tokens) and that `git clone` of the CTFd plugin, plus the web app's own Git sync (the proxy files in `/etc/challsmith/secrets`). The `RUN` steps of challenge builds get it only through the proxy secrets that a step mounts (see [The proxy](#the-proxy)).

Docker Engine 27 or newer is required (`install.sh` checks it, and checks for `docker buildx`), because the builds pass the login as BuildKit secrets.

To use the Nexus secrets in your own Dockerfile, see [Using Nexus in your own Dockerfile](authoring.md#using-nexus-in-your-own-dockerfile).
