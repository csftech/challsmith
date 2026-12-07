[繁體中文](README_ZH-TW.md)

# challsmith

challsmith is a CTFd training environment that runs on one Ubuntu 26.04 VM. It is installed once, exported as a vmdk and handed to new hires, who solve web challenges in their own copy. CTFd runs with the ctfd-chall-manager plugin, and every challenge instance is started on demand by chall-manager as Docker containers. Each instance gets its own dynamic flag.

Authors build challenges in a web app on `http://127.0.0.1:3000`: pick a template, edit the files and publish, and the app builds the images and creates the CTFd challenge (see "Authoring challenges"). Challenges can still be created by hand in the CTFd admin UI (see "Create a challenge manually").

## Architecture

```
Ubuntu 26.04 VM
├─ ops (trainee) ── browser ──> CTFd 127.0.0.1:8000 ──> challenge instance VM-IP:<random port>
│                          └──> Burp Suite
└─ aps (docker group)
   │  (authors) browser ──> web app 127.0.0.1:3000 ──> api ──> CTFd, registry, docker
   └─ docker compose project "challsmith" (restart: unless-stopped)
      ├─ ctfd                  CTFd 3.8.9 + ctfd-chall-manager plugin v0.10.1, 127.0.0.1:8000
      ├─ ctfd-db / ctfd-redis  mariadb 11 / redis 8-alpine
      ├─ ctfd-setup            one-shot, creates the CTFd admin and plugin settings
      ├─ chall-manager         v0.6.7, mounts /var/run/docker.sock, no published port
      ├─ chall-manager-janitor removes expired instances every minute
      ├─ web                   authoring web app (Next.js 16), 127.0.0.1:3000, the only way to api
      ├─ api                   FastAPI backend, mounts /var/run/docker.sock, no published port
      ├─ app-db                postgres 19-alpine, challenges, sessions and settings of the web app
      └─ registry              registry 3.1, 127.0.0.1:5000, challenge images and scenarios
```

The platform services bind only to 127.0.0.1. Challenge instance ports bind to 0.0.0.0 by default, so machines on the same network can reach them (the listen address can be changed on the settings page, see "Authoring challenges"). A firewall keeps `ops` away from the containers and the registry (see "Security notes"). Challenge images are pushed to `localhost:5000`, and the api pushes the scenarios to the same registry as `registry:5000`; chall-manager pulls both as `registry:5000/...`.

The two scenarios are written in Go (Go 1.27, pulumi-docker v5.3.0) and are built by the api (BuildKit) and pushed to the registry as OCI artifacts, by `install.sh` and by the rebuild button on the cleanup page. The button rebuilds the scenario sources that are inside the api image, so after editing `infra/scenarios` rerun `sudo ./install.sh`:

- `registry:5000/challsmith/scenarios/single:v1` starts one container.
- `registry:5000/challsmith/scenarios/multi:v1` starts several containers on a per-instance Docker network, with one entry service.

## Install

You need an Ubuntu 26.04 Desktop VM with internet access, directly or through the company proxies, and Docker Engine 27 or newer (the installer installs Docker and stops if the engine is older or `docker buildx` is missing).

1. Copy the repository to the VM, then `cp challsmith.env.example challsmith.env` and edit it. The CTFd admin name and email are required. `CTFD_ADMIN_PASSWORD`, `WEB_ADMIN_PASSWORD` (the web app's password; `WEB_ADMIN_USER` is its user name, default `admin`), `CTFD_SECRET_KEY`, `CTFD_DB_PASSWORD` and `APP_DB_PASSWORD` (the web app's PostgreSQL) are generated when left empty. The install that generates an admin password prints it once at the end; later, read both with `sudo grep ADMIN_PASSWORD /opt/challsmith/challsmith.env`. The installed values win over the repository's `challsmith.env` on every rerun, so to change one, edit `/opt/challsmith/challsmith.env` and rerun `sudo ./install.sh`. The web app signs in to CTFd with the CTFd admin account. `CM_MANA_TOTAL` is the per-user mana limit (default 0, unlimited; see below).
2. Run `sudo ./install.sh`. It is safe to re-run. It installs Docker, writes the Docker daemon proxy settings, creates the users `aps` (docker group) and `ops` (an existing `ops` is removed from the docker, sudo, adm and lxd groups), installs the `ops` firewall, copies the repository to `/opt/challsmith` (`frontend/` and `backend/` are mirrored exactly, so files removed from the repository are removed there too), starts the compose project, has the api build and push the scenarios, and installs the latest Burp Suite Desktop from PortSwigger; a re-run updates it when PortSwigger has released a newer version and otherwise skips the download. PortSwigger sends no checksum with the download, so the installer is not verified. On first launch Burp asks whether to use Professional or Community; trainees choose Community (no licence needed).
3. Set the passwords: `sudo passwd aps` and `sudo passwd ops`.
4. Open `http://127.0.0.1:8000` and log in to CTFd with the admin account (see step 1 for the password). The web app is at `http://127.0.0.1:3000`, with `WEB_ADMIN_USER` and `WEB_ADMIN_PASSWORD`.

Mana is unlimited by default: with `CM_MANA_TOTAL=0` the CTFd plugin ignores mana, and a trainee can run instances of any number of challenges at once. The per-challenge `mana` field in the web app (default 0) only matters when you set `CM_MANA_TOTAL` to a positive number, which then caps the sum of the mana of one user's running instances. Existing installs copied `CM_MANA_TOTAL=5` from the old example: change it to `0` in `challsmith.env` and rerun `sudo ./install.sh` to lift the limit.

If you change the CTFd admin password in CTFd, change `CTFD_ADMIN_PASSWORD` in `/opt/challsmith/challsmith.env` too and rerun `sudo ./install.sh`, otherwise the web app can no longer reach CTFd. Installs from before the web app left a stale `/opt/challsmith/api` directory; the installer does not delete it, so you can remove it by hand.

### Uninstall

`sudo ./uninstall.sh` removes challsmith from the VM: every Docker container, image and network and the build cache (all of Docker, not only challsmith's, so do not run it where Docker is shared with other work), the challsmith systemd units and the `ops` firewall, `/etc/challsmith` (including the Nexus login) and `/opt/challsmith`. It lists what it will remove and asks you to type `yes` (`--yes` skips the question). The Docker volumes (challenges, CTFd users and solves, the registry with the scenarios and challenge images) are kept, together with `/opt/challsmith/challsmith.env`, whose generated passwords match them, so a later `sudo ./install.sh` comes back with the same data (put `nexus.credentials` back first if you use Nexus). `--volumes` removes those as well, which cannot be undone. Docker itself, the proxy settings, Burp Suite and the users `aps` and `ops` are left alone, and the script lists everything it kept at the end.

### Company network

On the host, apt and the GitHub release downloads go through the company proxy, and the Docker daemon pulls images through it. The docker client that starts an image build (compose during the install, the web app when publishing) gets it as well, because BuildKit fetches the registry login token, Docker Hub's anonymous one included, through the client rather than the daemon; the build's `RUN` steps never see it. Beyond that the proxy is used only for the `git clone` of the CTFd plugin (`CLONE_*` build args, `GIT_SSL_NO_VERIFY`) and the web app's Git sync (`UPSTREAM_*`). The packages that image builds install (apk, pip, npm, Go modules) never go through the proxy: they come from Nexus when it is configured (see below), otherwise they need direct internet access, so inside the company network configure Nexus. Set these in `challsmith.env`:

| Key | Purpose |
|---|---|
| `HTTP_PROXY`, `HTTPS_PROXY`, `NO_PROXY` | apt, the Docker daemon (image pulls), the docker client of image builds (registry tokens), the GitHub release download of the Pulumi plugin, the Burp Suite download, the `git clone` of the CTFd plugin and the web app's Git sync. `localhost`, `127.0.0.1` and `registry` are always added to `NO_PROXY`. |

The api builds the scenarios with `NEXUS_GOPROXY` and `NEXUS_GOSUMDB` (see below) or the official Go proxy. With Nexus, nothing in the scenario build needs `storage.googleapis.com` (the public proxy redirects some modules there, a mirror does not). The build runs with `CGO_ENABLED=0`, `GOOS=linux` and `GOTOOLCHAIN=local`, so Go never downloads a toolchain: a `go.mod` newer than the `golang:1.27-alpine` image fails the build instead. On the dev VM only (not part of the install), a native `go` older than `go.mod` downloads a toolchain for `go test`, which also goes to `storage.googleapis.com`; use the golang container shown below instead.

The keys `GOPROXY`, `GOSUMDB`, `DOCKER_REGISTRY_MIRROR`, `ORAS_TARBALL`, `ORAS_CHECKSUMS`, `BURP_VERSION`, `BURP_DOWNLOAD_URL` and `BURP_SHA256` of older versions are no longer read, and the installer warns when they are still set. An earlier install with `DOCKER_REGISTRY_MIRROR` left `registry-mirrors` in `/etc/docker/daemon.json` (the original is in `daemon.json.bak`); remove it by hand if the mirror is gone.

The proxy is never passed to the stack's service containers or to challenge containers (compose sets every proxy variable to empty, and the scenarios do the same for challenge containers), so a challenge instance cannot reach or be steered through the company proxy.

The installer downloads the Pulumi docker provider plugin from the GitHub releases (installed into the Pulumi home of chall-manager, volume `cm-pulumi`) and verifies it against the checksum file published next to it (pulumi-docker publishes SHA-1). With the proxy variables set, this download needs no further configuration.

To override the download, set `PULUMI_DOCKER_PLUGIN` to a different URL or to an absolute local file path. A URL is verified against the checksum file in the same directory. For a local file, set `PULUMI_DOCKER_CHECKSUMS` to a local checksum file, otherwise verification is skipped with a warning. The checksum file comes from the same host as the download, so this check detects corruption but not a compromised host.

The plugin version is read from `infra/scenarios/go.mod` (pulumi-docker v5.3.0), and a plugin you supply yourself must be that version.

The php-fpm base images that need PECL extensions are not built here, because the company has no PECL proxy. Build them outside and pull them through the company proxy.

### Nexus package sources

Docker Hub images are still pulled through the proxy, but the packages that image builds install (apk, pip, npm, Go modules) can come from the company Nexus instead of the official sources. Everything here is optional: with none of it set, builds use the official sources as before.

- In `challsmith.env`, set any of `NEXUS_APK_URL`, `NEXUS_PYPI_URL`, `NEXUS_NPM_URL`, `NEXUS_GOPROXY` and `NEXUS_GOSUMDB` (see `challsmith.env.example`). The URLs carry no login. `NEXUS_GOPROXY` and `NEXUS_GOSUMDB` also serve the scenario build.
- Put the login in `nexus.credentials` next to `challsmith.env` (copy `nexus.credentials.example`): two lines, `NEXUS_USER=` and `NEXUS_PASSWORD=`. Leave the file out if your Nexus needs no login. `sudo ./install.sh` moves it to `/etc/challsmith/secrets/nexus.credentials` (directory `0700`, file `0600`, owner root): the copy in the repository is deleted, and nothing goes to `/opt/challsmith`. Without a new file in the repository, the stored one stays.
- `GIT_SSL_NO_VERIFY=true` makes the `git clone` of the CTFd plugin skip the TLS check, for a proxy with its own certificate.
- A plain-http Nexus works for apk, pip and npm (over http the login travels unencrypted on the company network). Go never gets the login, so the Go proxy and checksum repositories in Nexus need anonymous read. A Nexus whose certificate comes from an internal CA is not supported yet.
- The company proxy now serves only image pulls (the daemon, and the docker client of a build for registry tokens) and that `git clone` of the CTFd plugin, plus the web app's own Git sync (the `UPSTREAM_*` variables). The `RUN` steps of challenge builds no longer get it.

Docker Engine 27 or newer is required (`install.sh` checks it, and checks for `docker buildx`), because the builds pass the login as BuildKit secrets.

## Authoring challenges

Open `http://127.0.0.1:3000` in the VM's browser and log in with `WEB_ADMIN_USER` and `WEB_ADMIN_PASSWORD`.

1. Create: choose a slug (lowercase letters, digits and `-`, at most 48 characters), a name and a template. The app creates the challenge with the template's files.
2. Edit: change the settings (category, tags, description, points, flag, protocol, resource limits, services) and the files. Files live under `services/<service>/`, and a service without an `image` is built from its `Dockerfile`. You can edit a file in the browser, or upload a file or a `.zip` into a service folder. A file with mixed or lone-CR line endings, or one that is not UTF-8, is read-only in the editor; edit it by uploading a replacement.
   Files that several services need go in `shared/`. Tick "shared folder" on each service that needs them, and its build gets the whole `shared/` folder (for example `COPY shared/app/ /app/`). Only a service built from its own `Dockerfile` can tick it. You can upload into a service folder or into the shared folder.
   A service can also mount another service's folder at run time. Set "Mount" in the editor, or write `mount: php:/app` in `challenge.yml` (source service, a colon, an absolute path). The content then lives only in the source service's image, and the mounting service sees it at that path read-only. Only multi-container challenges can use it, a service mounts one source, and a source cannot itself mount another service (no chains). Every instance gets its own copy, deleted together with the instance. Files the source writes at run time (for example PHP uploads) are visible to the mounting service too, once the source's Dockerfile makes the folder it writes to owned by the user it runs as. Make only that folder writable, not the whole mounted folder, for example `RUN mkdir -p /app/uploads && chown www-data /app/uploads`. In `nginx-php-db`, nginx passes every `.php` file it can see to PHP, so a `.php` file uploaded there would run; if uploads must not run, deny `.php` there in the web service's `default.conf`, for example `location ^~ /uploads/ { location ~ \.php$ { return 403; } }`. If the source image has nothing at that path, the mounted folder starts empty. Unlike the shared folder, which gives each service its own copy at build time, a mount is one live folder shared at run time. Challenges made from an older `nginx-php-db` template keep copying the site into both images; to switch one to the mount, set "Mount" on web to `php:/app`, untick "shared folder" on web and remove `COPY shared/app/ /app/` from web's Dockerfile.
   The file list is a tree. Click a folder to expand or collapse it and select it at the same time, tick the checkboxes to pick several items, and type in the filter box to narrow the list. The toolbar renames or moves, moves to a folder, copies, downloads (a file as itself, anything else as a `.zip`) and deletes the ticked items, or the selected row when nothing is ticked. You can also drag items onto a folder to move them, and drag files from your desktop onto a folder to upload them. When a move or copy target already exists, the app asks before it overwrites.
3. Publish: the app builds the service images, pushes them to `localhost:5000` and creates the CTFd challenge, or updates the same one if it was published before. A service that uses an official image (for example `mariadb:11`) is copied to `localhost:5000/challsmith/mirror/<name>:<tag>`.
   Publishing writes the build-context files as `0644` and directories as `0755`, so run scripts with `sh script` or `chmod +x` them in the `Dockerfile`.
4. Read the publish log, which shows the docker output. If a build or push fails, publishing stops there, CTFd is not touched and the published version stays as it was.

The settings page ("Settings" in the navigation) sets the listen address of instance ports: `0.0.0.0` (the default, reachable from other machines such as Kali), `127.0.0.1` (this VM only) or the IPv4 address of one of the VM's interfaces. The page previews what CTFd will show and warns about a specific address (not `0.0.0.0` or `127.x`) that is not the detected VM IP. A change applies to new instances only; running instances keep their address until they are restarted or the challenge is republished. A specific IP stops working once the VM is exported (the IP changes, so every instance fails to start), so a VM you hand to players should use `0.0.0.0`. At boot the VM's own IP is detected (the first interface that is not a Docker one) and shared with chall-manager, which is how CTFd shows `VM-IP:<port>` for `0.0.0.0`; if no IP was detected, CTFd shows the placeholder `VM-IP` and players must replace it. After the IP changes (DHCP, another network), reboot or run `sudo systemctl restart challsmith-boot-reset`; this also deletes running instances.

A challenge is `draft` (never published), `modified` (changed since the last publish) or `published`. The slug can be changed in the editor. After a rename the challenge shows as having unpublished changes; republishing updates the same CTFd challenge, which then uses the new image name, and cleanup removes the old image. Deleting a challenge also deletes its CTFd challenge and instances. Publishing a challenge whose CTFd challenge was deleted by hand creates a new one. Every instance gets its flag in the `FLAG` environment variable, see "How the image reads the flag".

### The challenge list

- Appearance: the top bar switches the language (`zh-TW` or `en`) and the theme (`signal`, `zinc`, `midnight`, `canvas` or `frost`). Both choices are remembered in cookies.
- The list shows challenges grouped by category, as a table or as cards (the toggle is in the toolbar). You can filter by category and status, and search by name or slug with `/`.
- Order: drag the grip of a challenge to move it within its category, or drag a category header to move the whole group. With the keyboard, focus a grip, press Space to pick it up, move with the arrow keys and press Space to drop. The new order is saved at once and written to the `position` of each published challenge in CTFd, so trainees see the same order. Dragging is off while a search or filter is active. To change the category of a challenge, edit it; it then goes to the end of the new category. If saving fails, or the list changed in another tab, the app shows an error and reloads the order from CTFd.
- A new challenge goes to the end of the list. `order` is reserved and cannot be used as a slug.

### Templates

| Template | Scenario | Contents |
|---|---|---|
| `php` | single | PHP 8.6 built-in web server, one container |
| `nginx-php-db` | multi | nginx, PHP-FPM and MariaDB, three containers. The site goes in `shared/app/`, and the SQL that runs when the database first starts goes in `shared/db/`. Keep at least one file in each of the two subfolders, or the build fails. nginx serves every file under `shared/app/` that does not end in `.php` as is, dotfiles such as `.git/` or `.env` included, so remove from the upload whatever players should not see. The site is in the php image only, and nginx mounts `/app` from php read-only at run time. Files that PHP writes at runtime (for example uploads) are served by nginx too, but only once their folder is writable by PHP's user (see the mount paragraph under "Authoring challenges") |
| `python-flask` | single | Python 3.15 and Flask web app, one container |
| `node-nextjs` | single | Next.js 16 App Router app on Node.js 26, one container |
| `tcp` | single | TCP service served by socat, one container, category Pwn |

### Using Nexus in your own Dockerfile

Publishing passes five BuildKit secrets to every service build: `nexus_apk`, `pip_conf`, `npmrc`, `goproxy` and `gosumdb`. They are empty when Nexus is not configured, so the same `Dockerfile` also builds with the official sources. A secret exists only while its `RUN` executes, so the login never reaches a layer, `docker history` or the publish log. To use it in your own install step, mount the secret on that `RUN` and point the tool at it on the same line, as the templates do:

```dockerfile
# pip
RUN --mount=type=secret,id=pip_conf,required=false,mode=0444 \
    PIP_CONFIG_FILE=/run/secrets/pip_conf pip install --no-cache-dir -r requirements.txt
# npm
RUN --mount=type=secret,id=npmrc,required=false,mode=0444 \
    NPM_CONFIG_USERCONFIG=/run/secrets/npmrc npm ci
# Go
RUN --mount=type=secret,id=goproxy,env=GOPROXY,required=false \
    --mount=type=secret,id=gosumdb,env=GOSUMDB,required=false \
    CGO_ENABLED=0 GOOS=linux go build ./...
# apk: NEXUS_APK is the repository root; see backend/templates/tcp/app/Dockerfile for the full RUN
# --no-logfile keeps the login out of /var/log/apk.log (apk 3, Alpine 3.23 and later; older apk keeps no log, drop the flag there)
RUN --mount=type=secret,id=nexus_apk,env=NEXUS_APK,required=false,mode=0444 \
    set -- socat; \
    if [ -z "${NEXUS_APK:-}" ]; then apk add --no-cache "$@"; \
    else v="$(cut -d. -f1,2 /etc/alpine-release)"; \
      apk add --no-cache --no-logfile --repositories-file /dev/null -X "$NEXUS_APK/v$v/main" -X "$NEXUS_APK/v$v/community" "$@"; fi
```

Keep `required=false` on every secret mount so the build runs when no secret is given. On a file mount also keep `mode=0444`, which lets any `USER` read it (an `env=` mount, like the Go example, has no mode). A step that does not mount a secret goes to the official sources and fails inside the company network.

### PHP challenges with PECL extensions

A PHP challenge that needs PECL extensions (redis, mongodb, apcu, imagick) or many bundled ones, or that simply wants to skip install steps, can use `FROM csftech/php-ext:8.3-fpm-alpine`. Use a fixed tag such as `csftech/php-ext:8.3.37-fpm-alpine3.24` to pin a patch version. The images are built in [challsmith-base-images](https://github.com/csftech/challsmith-base-images) and pulled through the company proxy.

- php-fpm is not configured for you. If PHP reads `FLAG`, add `clear_env = no` yourself, as the `nginx-php-db` template does.
- The 8.6 image currently has no redis, apcu or imagick, because they do not compile on PHP 8.6 yet.

## Git and backup

Both are on the Sync page of the web app.

- Settings: the remote URL (`https://`, `http://`, `file://` or a local path), user name, access token, branch (default `main`) and the directory in the repository (default `challenges`). The token is stored in the web app's database and the api never returns it. git runs through the company proxy from `challsmith.env`.
- Export to git: commits every challenge as `<directory>/<slug>/` and pushes. The comparison base of each challenge (the state at the last sync) moves only when the push succeeded, or when there was nothing to commit. If the push fails, or you export without pushing, the base stays, so a later import cannot let the old copy in git silently overwrite your changes. Files that git cannot or should not store (a path with a `.git` folder or file in it, or an NTFS/HFS alias of `.git`, a control character, or a path that is both a file and a folder) stay out of git: the export lists them, and they remain in the database and in the backup archive. A challenge with skipped files keeps showing local changes. A later git import keeps them, unless you pick the git version of that challenge in a conflict. The export writes the challenge files as stored and applies no `.gitignore` or `.gitattributes`, so the first export after upgrading may push files that used to be excluded.
- Import: run a preview first, from the git repository or from an uploaded backup archive. Each challenge gets one of these states, from the database, the source and the base:

| State | Meaning | Apply does |
|---|---|---|
| `new` | Only in the source | Creates it |
| `unchanged` | Same in both | Moves the base (git only) |
| `source_changed` | Only the source changed | Overwrites the database |
| `db_changed` | Only the database changed | Nothing |
| `conflict` | Both changed | You choose `source` or `db` for each one, and apply is refused until you do |
| `deleted_here` | Renamed or deleted here, the old folder is still in git | Nothing (skipped) |

  The next git export deletes the folder of a renamed or deleted challenge. Until then the git preview marks that folder `deleted_here` and skips it. A backup made before a rename still uses the old slug, so restoring it brings back an extra challenge.
  A challenge that fails validation is shown as `invalid` and skipped. Apply refuses if a challenge changed after the preview.
- Download backup: a `.tar.gz` of all challenges. It does not move the comparison base, because the file may never be imported anywhere. Importing a backup does not move it either: the base follows git only (git export and git import), so a backup can carry content older than the base, and moving the base to it would let a later git import overwrite newer content without asking. Applying a backup writes the content you chose and leaves the base as it was.

## Cleanup before release

Before exporting the VM for trainees, open the Cleanup page of the web app and type `CLEANUP`, or run `sudo ./cleanup.sh` as `aps` (or root), which asks for the same confirmation. It deletes:

- every chall-manager instance, and leftover `challenge-*` containers, networks and volumes;
- every CTFd user that is not an admin;
- every web app session, so you are logged out;
- every Docker image and local-registry tag that nothing needs, then the build cache and unused anonymous volumes (named volumes stay). The registry is garbage-collected afterwards so the space is really freed; it is stopped for a moment while that runs.
- the Nexus login, `/etc/challsmith/secrets/nexus.credentials`.

These images and registry tags are always kept:

- images used by any container, running or stopped (all challsmith services);
- images that a CTFd challenge runs, read from each `dynamic_iac` challenge's `additional` (single `image`, multi `services[].image`);
- the scenarios, `challsmith/scenarios/*` in the registry;
- the template base images (every `FROM` in `backend/templates/**/Dockerfile` and every image-only service in a `template.yml`, such as `mariadb:11`, local and as registry mirror copies);
- what `CLEANUP_KEEP_IMAGES` in `challsmith.env` lists: comma-separated globs on `repo:tag`, default `csftech/php-ext:*,golang:1.27-alpine` (golang builds the scenarios, at install and on a rebuild).

A registry tag is deleted by its manifest digest, so a tag whose digest a kept tag also points to stays. Everything else goes: old builds, e2e images, images pulled by hand. They come back through the Docker Hub mirror or the next publish. The Cleanup page lists what will be removed and what is kept before you confirm; `sudo ./cleanup.sh --dry-run` prints the same list and changes nothing. The list is computed again after the instances are gone, so the run can remove the images that only those instances used.

Deleting a challenge in the web app also removes its built images, locally and in the registry (no garbage collection then; the next cleanup frees the space).

It keeps the challenges, the git settings and the CTFd admin account.

## Create a challenge manually

1. Build the challenge image and push it to the local registry, for example `docker build -t localhost:5000/challsmith/my-chall:v1 .` and `docker push localhost:5000/challsmith/my-chall:v1`. Run these as `aps` (or another docker group user). The `tests/e2e/fixtures/` directory has working challenges.
2. In CTFd, go to Admin, then Challenges, then create a challenge of type `dynamic_iac`. Fill in name, category, description and points as usual.
3. Set the scenario to `registry:5000/challsmith/scenarios/single:v1` or `registry:5000/challsmith/scenarios/multi:v1`.
4. Add the `additional` keys from the tables below. The image in `image` or `services` is the one pushed in step 1, referenced as `localhost:5000/...`.
5. Do not add a static flag. The plugin accepts both the static flag and the instance flag, so a static flag would let everyone pass with the same string.

### How the image reads the flag

Every container gets the environment variable `FLAG`, for example `APS{php_strcmp_array_3f9a1c07e2b84d65}`: the template body, an underscore and the instance identity (chall-manager's 64-bit random value). Two instances practically never get the same flag, however short the template is, the flag stays the same while the instance lives, and an admin can tell from a submitted flag which instance it belongs to. The image must not contain the flag. Its entrypoint or code reads `FLAG` at start, for example writing it to `/flag.txt` or into a database. In a multi challenge every service receives `FLAG`, and a `FLAG` set in the `env` of a service is overridden. The flag differs per instance, including after the same trainee deletes and reopens an instance.

### Keys for single

| Key | Meaning | Default |
|---|---|---|
| `image` | Full image reference, for example `localhost:5000/challsmith/my-chall:v1` | required |
| `flag` | Flag template body, for example `php_strcmp_array` | required |
| `port` | Service port inside the container (1-65535) | `80` |
| `protocol` | `http` gives `http://<host>:<port>`, `tcp` gives `nc <host> <port>`. `<host>` is the VM IP for the default listen address `0.0.0.0` (the placeholder `VM-IP` if none was detected), `localhost` only for `127.0.0.1`, and the address itself otherwise | `http` |
| `flag_prefix` | Outer flag format, giving `APS{...}` | `APS` |
| `memory` | Memory limit, an integer with suffix `m` or `g`, for example `256m`, `1g` | `256m` |
| `cpus` | CPU limit, a number greater than 0 | `0.5` |

### Keys for multi

`flag`, `flag_prefix`, `protocol`, `memory` and `cpus` work as in single, and the limits apply to each container. `services` is required and is a JSON string holding a list:

```json
[
  {"name": "web", "image": "localhost:5000/challsmith/sqli-1-web:ab12", "port": 80, "entry": true},
  {"name": "php", "image": "localhost:5000/challsmith/sqli-1-php:ab12"},
  {"name": "db",  "image": "mariadb:11", "env": {"MARIADB_ROOT_PASSWORD": "x"}}
]
```

| Service field | Meaning |
|---|---|
| `name` | Required. Lowercase letters, digits and `-`, unique. Also the network alias the other services connect to. |
| `image` | Required. |
| `entry` | Exactly one service must be `true`. Only it is published, on a random port bound to the configured listen address (default `0.0.0.0`). |
| `port` | Required for the entry service (1-65535). |
| `env` | Optional extra environment variables. |
| `mount` | Optional, `{"from": "<service>", "path": "/absolute/path"}`, with the same rules as "Mount" in the editor. Each instance gets its own volume, filled from the source service's image at that path, and this service mounts it read-only. |

## Tests

Unit tests for the scenarios, run in the same container image the build uses:

```
docker run --rm -v "$PWD/infra/scenarios:/src" -w /src golang:1.27-alpine go test ./...
```

End-to-end tests run on the installed VM as `aps`. They build and push the images in `tests/e2e/fixtures/`, create instances through the CTFd API, and drive the web app on port 3000 (create, edit, publish, republish, a failing build, login and Origin checks, backup and import preview, and that dragging the order reaches CTFd's `position` and the trainee challenge list). The runner reads `WEB_ADMIN_USER` and `WEB_ADMIN_PASSWORD` from `challsmith.env`. The cleanup test deletes every trainee and web session, so it runs last in its own pytest, also when other tests failed, and the runner then checks that no `challenge-*` container or volume is left:

```
tests/e2e/run.sh
```

The runner's pip gets its proxy from the `proxies` section of the Docker client config (`~/.docker/config.json`) of `aps`. If you set one there, its `noProxy` must include `localhost` and `127.0.0.1`, otherwise the tests send CTFd traffic to the proxy.

The runner mounts a `pip_conf` build secret into its pip container, generated like the one a publish uses: it is empty unless `NEXUS_PYPI_URL` is set (in the environment or `challsmith.env`), and a login is read only from the file named by `NEXUS_CREDENTIALS`.

The `ops` isolation check runs as root. It fails if `ops` can connect to any service container, to the container of an instance with a published port (the `br-*` firewall rule covers every container network, but the script only checks containers that have a published port), to chall-manager, to the registry or to the web app on 127.0.0.1:3000, if `aps` cannot reach the web app, if a container on a temporary `challenge-isocheck` network can reach any platform service, or if `ops` cannot reach CTFd and the published instance ports. Instances bound to `0.0.0.0` are checked on 127.0.0.1 and on the VM IP; other bindings are checked on their own address. It also starts two temporary plain containers (not chall-manager instances) with container ports 3000 and 5000 to confirm that `ops` reaches them through the VM IP while the container IP stays blocked. The VM-IP checks are skipped when the VM has no global IPv4 address:

```
sudo tests/ops-isolation.sh
```

## Known limitations

1. Instances do not survive a VM reboot or a Docker restart, on purpose. Docker may give a restarted container a new host port, which would leave CTFd showing a dead connection URL. So instance containers are created with restart policy `no`, and at boot and whenever Docker (re)starts, `challsmith-boot-reset.service` (installed and enabled by `install.sh`, script `infra/boot/reset-instances.sh`) waits up to five minutes for the api and chall-manager, then runs `cleanup.sh --instances-only --yes`: every chall-manager instance and leftover `challenge-*` container, network and volume is deleted, while CTFd users and web sessions are kept. A trainee opens a new instance afterwards, and its flag changes. Right after boot, wait until the reset has finished (`systemctl status challsmith-boot-reset`) before opening instances, because one started during the reset may be deleted. A failure of the unit is logged in the journal (`journalctl -u challsmith-boot-reset`) and does not stop other services.
2. php single-container challenges use `php -S`, which is single-threaded. That is fine for one trainee per VM.
3. Anyone with the vmdk can get root. Dynamic flags only stop trainees from copying each other's flags. The writeup and the oral check are the real control.
4. An import preview is kept in the api's memory for 30 minutes, so after the api restarts you must run the preview again.
5. The web app answers only to the Host names in `WEB_ALLOWED_HOSTS` (default `localhost:3000,127.0.0.1:3000`), which stops DNS rebinding. If you reach the VM by another name, add it in `challsmith.env` (comma separated); any other Host gets 421.
6. The web app has one account, and it signs in to CTFd with the CTFd admin account, so the two passwords must be kept in step.
7. When a challenge has an instance that failed to start (for example a listen address that is not on the VM, or an image that cannot be pulled), deleting the challenge can leave its other running instances behind (chall-manager v0.6.7). The cleanup page's instance step, a reboot, or `sudo ./cleanup.sh --instances-only` removes them.

## Troubleshooting

When instance creation fails, CTFd shows only "Scenario does not match specification.". The real error is in chall-manager:

```
cd /opt/challsmith
docker compose -p challsmith logs chall-manager
docker compose -p challsmith exec chall-manager ls /var/lib/pulumi/logs
```

The Pulumi logs are in the `cm-pulumi` volume, mounted at `/var/lib/pulumi` in chall-manager. Typical causes are a wrong `additional` key (the scenario reports which one), an image that was not pushed to `localhost:5000`, and a missing Pulumi docker plugin.

## Security notes

- `ops` is not in the docker group. `/opt/challsmith` is mode 750 and `challsmith.env` is 600.
- chall-manager mounts `docker.sock`, which is root-equivalent on the VM. The VM is meant for throwaway training use only.
- The platform services (CTFd, the web app, the registry) bind only to 127.0.0.1. Instance ports bind to `0.0.0.0` by default, so any machine on the same network can reach them; change the listen address on the settings page, for example to `127.0.0.1` for local-only access. Instances are deliberately vulnerable, so on an untrusted network set the listen address to `127.0.0.1` or use a host-only network.
- The VM itself can reach the container networks, so `ops` is confined by an nftables table `inet challsmith_ops` (`/etc/challsmith/ops-firewall.nft`, loaded at boot by `challsmith-ops-firewall.service`). Egress is default-deny for `ops` (only sockets owned by `ops`; other users are unaffected) except loopback: it rejects all `ops` traffic into the Docker bridges (`docker0`, `br-*`, including the per-instance networks) and to the registry port 5000 and the web app port 3000 on every local address, then allows the rest of loopback and rejects everything else. The 3000/5000 rule matches the port `ops` dialed (`ct original proto-dst`), not the translated one, so an instance whose container port is 3000 or 5000 stays reachable on its published port, while a direct connection to 3000 or 5000 is still rejected. (Docker translates a connection to the VM's own address and a published port before this filter runs, but the filter still sees it as loopback traffic, so the `br-*` rules do not match it and the rule must use the port as dialed.) `ops` still reaches CTFd on 127.0.0.1:8000, the instance ports (127.0.0.1 through Docker's root-owned port proxy, the VM's own address through Docker's address translation), and local listeners such as Burp's proxy. Without this, `ops` could call the unauthenticated chall-manager API and read every instance flag, read the CTFd sessions in redis, or push a scenario to the registry that chall-manager would run with `docker.sock`. The default deny also stops software telemetry and update checks (Burp, Firefox). DNS lookups still resolve through the local stub (127.0.0.53, run by another user), so `ops` can resolve names but not connect. Consequence: `ops` has no internet access from the VM (no web browsing, no Burp BApp Store or updates, no Firefox add-ons), and the company intranet is unreachable too.
- The firewall fails closed: `challsmith-ops-firewall.service` expires the `ops` account before loading the rules and unlocks it only after they loaded, so `ops` cannot log in if the load fails (`aps` is not affected). Docker keeps the per-instance `challenge-*` networks apart from the compose network; `tests/ops-isolation.sh` verifies it.
- Before exporting the VM, run the cleanup (see "Cleanup before release"). `sudo ./cleanup.sh` runs the cleanup CLI in the `api` container and asks for confirmation.
- Web app login: one account from `challsmith.env`, checked in constant time. A session is a random token in an `HttpOnly`, `SameSite=Strict` cookie that lasts 12 hours, and only its BLAKE3 hash is stored, so the database cannot be used to log in. The browser talks only to `web`, which calls `api` for it, and `api` checks the session on every endpoint except login, so `web` is not the only guard. Writes need an `Origin` whose host equals the request's `Host`, and that `Host` must be in `WEB_ALLOWED_HOSTS` (a request with any other `Host` is refused), and the `/api/auth/*` routes cannot be reached from the browser.
- `api` mounts `docker.sock`, so a login to the web app is root-equivalent on the VM. The firewall therefore blocks `ops` from port 3000 as well, and if the firewall fails to load, the `ops` account stays expired.
- The firewall relies on Docker's userland proxy (the default). With `"userland-proxy": false` in `daemon.json`, loopback traffic to published ports is routed into the bridges and `ops` loses CTFd too, so keep the default.
- Nexus login: stored only in `/etc/challsmith/secrets/nexus.credentials` (root, `0600`), never in `challsmith.env`, `/opt/challsmith`, an image layer, a build argument or the publish log. The cleanup deletes the file, so a later build needs the file back and `sudo ./install.sh`. The compose build secrets default to empty files, so a manual `docker compose up --build` builds from the official sources: run `sudo ./install.sh` to apply Nexus.
