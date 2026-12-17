English | [繁體中文](../zh-TW/authoring.md)

# Authoring challenges

This page is for challenge authors: how to create, edit and publish a challenge in the web app, and how the templates, the challenge list and the build secrets work.

## Create, edit and publish

Open `http://127.0.0.1:3000` in the VM's browser and log in with `WEB_ADMIN_USER` and `WEB_ADMIN_PASSWORD`.

1. Create: choose a slug (lowercase letters, digits and `-`, at most 48 characters), a name and a template. The app creates the challenge with the template's files.
2. Edit: change the settings (category, tags, description, points, flag, protocol, resource limits, services) and the files. See [Editing files](#editing-files).
3. Publish: the app builds the service images, pushes them to `localhost:5000` and creates the CTFd challenge, or updates the same one if it was published before.
   - A service that uses an official image (for example `mariadb:lts`) is copied to `localhost:5000/challsmith/mirror/<name>:<tag>`.
   - Publishing writes the build-context files as `0644` and directories as `0755`, so run scripts with `sh script` or `chmod +x` them in the `Dockerfile`.
4. Read the publish log, which shows the docker output. If a build or push fails, publishing stops there, CTFd is not touched and the published version stays as it was.

![The challenge editor: challenge settings form and file tree](../images/en/editor.png)

![A publish run with its log](../images/en/publish.png)

A challenge is `draft` (never published), `modified` (changed since the last publish) or `published`.

- The slug can be changed in the editor. After a rename the challenge shows as having unpublished changes. Republishing updates the same CTFd challenge, which then uses the new image name, and cleanup removes the old image.
- Deleting a challenge also deletes its CTFd challenge and instances.
- Publishing a challenge whose CTFd challenge was deleted by hand creates a new one.
- Every instance gets its flag in the `FLAG` environment variable, see [How the image reads the flag](reference.md#how-the-image-reads-the-flag).

## Editing files

Files live under `services/<service>/`, and a service without an `image` is built from its `Dockerfile`. You can edit a file in the browser, or upload a file or a `.zip` into a service folder.

A file with mixed or lone-CR line endings, or one that is not UTF-8, is read-only in the editor; edit it by uploading a replacement.

The file list is a tree:

- Click a folder to expand or collapse it and select it at the same time.
- Tick the checkboxes to pick several items, and type in the filter box to narrow the list.
- The toolbar renames or moves, moves to a folder, copies, downloads (a file as itself, anything else as a `.zip`) and deletes the ticked items, or the selected row when nothing is ticked.
- You can also drag items onto a folder to move them, and drag files from your desktop onto a folder to upload them.
- When a move or copy target already exists, the app asks before it overwrites.

### The shared folder

Files that several services need go in `shared/`. Tick "shared folder" on each service that needs them, and its build gets the whole `shared/` folder (for example `COPY shared/app/ /app/`).

Only a service built from its own `Dockerfile` can tick it. You can upload into a service folder or into the shared folder.

### Mounting another service's folder

A service can also mount another service's folder at run time. Set "Mount" in the editor, or write `mount: php:/app` in `challenge.yml` (source service, a colon, an absolute path).

- The content then lives only in the source service's image, and the mounting service sees it at that path read-only by default.
- Add `:rw` for read-write, for example `mount: php:/app:rw`. The editor's mode select (`ro` or `rw`, default `ro`) does the same. `:ro` is accepted and saved as plain `php:/app`, and any other mode is rejected.
- Only multi-container challenges can use it, a service mounts one source, and a source cannot itself mount another service (no chains).
- Every instance gets its own copy, deleted together with the instance.
- If the source image has nothing at that path, the mounted folder starts empty.
- Unlike the shared folder, which gives each service its own copy at build time, a mount is one live folder shared at run time.

Files the source writes at run time (for example PHP uploads) are visible to the mounting service too, once the source's Dockerfile makes the folder it writes to owned by the user it runs as.

Make only that folder writable, not the whole mounted folder, for example `RUN mkdir -p /app/uploads && chown www-data /app/uploads`.

In `nginx-php-db`, nginx passes every `.php` file it can see to PHP, so a `.php` file uploaded there would run. If uploads must not run, deny `.php` there in the web service's `default.conf`, for example `location ^~ /uploads/ { location ~ \.php$ { return 403; } }`.

Challenges made from an older `nginx-php-db` template keep copying the site into both images. To switch one to the mount, set "Mount" on web to `php:/app`, untick "shared folder" on web and remove `COPY shared/app/ /app/` from web's Dockerfile.

A read-write mount lets the mounting service write into the source service's folder, for example a db service writing into the php site folder.

- The mounting service writes as its own user (`mysql` in the official MariaDB image). That user does not exist in the source image, so the source's Dockerfile must set the folder's owner by numeric uid, or make it writable.
- Open up only the folder that needs it, as in the uploads example above.
- To look up the uid, run for example `docker run --rm --entrypoint id mariadb:lts -u mysql`.
- The source service always mounts read-write.
- Read-write mounts need the rebuilt scenario image. `install.sh` rebuilds it, and the Cleanup page has a rebuild button. An older scenario image ignores `rw` and mounts read-only.

### Waiting for healthy containers

When an instance starts, the scenario checks the health of each container through Docker after creating the containers and before it produces the instance link. This applies to single-container and multi-container challenges alike.

- A container whose image has a `HEALTHCHECK`, including one inherited from the base image, is waited for while it is running and still `starting`. Write `HEALTHCHECK NONE` to turn an inherited check off. Containers without a `HEALTHCHECK` are not waited for.
- The scenario stops waiting for a container once it is healthy, marked unhealthy by Docker, or stopped, or when its health cannot be read. It also stops waiting when the limit is reached. The limit is set on the Settings page (see [The settings page](#the-settings-page)); the default is 30 seconds and 0 turns waiting off.
- The link is always given, and the instance never fails because of the wait. If a service was not ready when the link appeared, see [The link appears before a service is ready](troubleshooting.md#the-link-appears-before-a-service-is-ready).
- Without `--start-period`, Docker runs the first check only after one `--interval` (30 seconds by default), so every start would wait at least that long, up to the limit. Set `--start-period` and `--start-interval` the way the `nginx-php-db` template does.
- Start order is not guaranteed. The one exception is that a service that mounts another service's folder starts after that service. A program that connects to another service at startup must retry on its own.
- Waiting needs the rebuilt scenario image. `install.sh` rebuilds it, and the Cleanup page has a rebuild button. An older scenario image does not wait.

## The settings page

The settings page ("Settings" in the navigation) has three panels. The first sets the listen address of instance ports:

- `0.0.0.0` (the default, reachable from other machines such as Kali);
- `127.0.0.1` (this VM only);
- the IPv4 address of one of the VM's interfaces.

The page previews what CTFd will show and warns about a specific address (not `0.0.0.0` or `127.x`) that is not the detected VM IP.

- A change applies to new instances only. Running instances keep their address until they are restarted or the challenge is republished.
- A specific IP stops working once the VM is exported (the IP changes, so every instance fails to start), so a VM you hand to players should use `0.0.0.0`.
- At boot the VM's own IP is detected (the first interface that is not a Docker one) and shared with chall-manager, which is how CTFd shows `VM-IP:<port>` for `0.0.0.0`. If no IP was detected, CTFd shows the placeholder `VM-IP` and players must replace it.
- After the IP changes (DHCP, another network), reboot or run `sudo systemctl restart challsmith-boot-reset`. This also deletes running instances.

The second panel, "Challenge defaults", sets what challenges created from a template from now on get: the "Flag prefix" their flags start with (default `CTF`), the "Points" (default 10) and the "Category" (default `Lab`), the `tcp` template included. Challenges that already exist keep their values; change them one by one on each challenge's edit page. A `challenge.yml` without `flag_prefix` means `CTF`, so add `flag_prefix: APS` to such a file to keep its old flags (this concerns hand-written files imported through Git or a backup; files exported by challsmith always contain `flag_prefix`). Alternatively, run a Git export first: challsmith writes the stored prefix (`APS`) into every exported `challenge.yml`. A challenge whose stored prefix breaks the new rule (English letters, digits, `_` and `-`, 1 to 32 characters) still exports fine, but it is reported as invalid on import until its prefix is fixed in the editor. The trainee page tells players the flag format, so when you change the default prefix, also change the flag format in `infra/ctfd/index.md` and `infra/ctfd/index-alpine.md` (see [The CTFd home page](install.md#the-ctfd-home-page)).

The panel "Instance start" sets "Longest wait for healthy containers (seconds)": a whole number from 0 to 120, default 30, where 0 turns waiting off (see [Waiting for healthy containers](#waiting-for-healthy-containers)). It applies to instances started after saving, without republishing. It also applies to the in-place updates of running instances when a challenge is republished.

## The challenge list

![The challenge list](../images/en/challenge-list.png)

- Appearance: the top bar switches the language (`zh-TW` or `en`) and the theme (`signal`, `zinc`, `midnight`, `canvas` or `frost`). Both choices are remembered in cookies.
- The list shows challenges grouped by category, as a table or as cards (the toggle is in the toolbar). You can filter by category and status, and search by name or slug with `/`.
- Order: drag the grip of a challenge to move it within its category, or drag a category header to move the whole group.
  - With the keyboard, focus a grip, press Space to pick it up, move with the arrow keys and press Space to drop.
  - The new order is saved at once and written to the `position` of each published challenge in CTFd, so trainees see the same order.
  - Dragging is off while a search or filter is active.
  - To change the category of a challenge, edit it; it then goes to the end of the new category.
  - If saving fails, or the list changed in another tab, the app shows an error and reloads the order from CTFd.
- Publish several at once: the table and the cards both have checkboxes.
  - "Select all" ticks only the challenges shown after the filter and search; changing the filter or the search clears every tick.
  - "Publish selected" first opens a confirmation that shows how many challenges will be published and how many of them are already published without changes and will be skipped. Whether a challenge is skipped is decided when its turn comes, so a challenge edited while it waits is still published; a challenge that cannot be found in CTFd is not skipped.
  - The server publishes the challenges one at a time in the order shown on the screen, and goes on to the next one when a challenge fails. You can close the browser; the progress is shown above the list.
  - "Cancel the rest" cancels the challenges that have not started. The one being published runs to the end, and the batch ends as cancelled.
  - After the batch ends, the numbers of succeeded, failed, skipped and cancelled challenges stay on screen until you press "Close" (remembered in this browser). Expand a failed challenge there to read its publish log.
  - Only one batch can run at a time. While it runs, publishing a single challenge from its edit page still works, so two builds can run together. A challenge that is still waiting can be deleted, and it is skipped when its turn comes. "Publish selected" is disabled while the list cannot reach CTFd.
  - While a batch runs, even between two challenges, the cleanup and the scenario rebuild are refused.
  - When the api restarts (for example on a reboot or a reinstall), the challenge being published is marked failed (interrupted) and the rest are cancelled. The batch does not resume; select the challenges again to publish them. Restarting the api is also how to end a bulk publish that stays running after an unexpected error; until then, new batches and the cleanup are refused.
- A new challenge goes to the end of the list. `order` is reserved and cannot be used as a slug.

## Templates

| Template | Scenario | Contents |
|---|---|---|
| `php` | single | PHP 8.6 built-in web server, one container |
| `nginx-php-db` | multi | nginx, PHP-FPM and MariaDB, three containers; the db has a `HEALTHCHECK`, so the link waits for it. See the notes below the table. |
| `nginx-php-mongo` | multi | nginx, PHP-FPM with composer and MongoDB, three containers; the db has a `HEALTHCHECK`, so the link waits for it. See the notes below the table. |
| `python-flask` | single | Python 3.15 and Flask web app, one container |
| `node-nextjs` | single | Next.js 16 App Router app on Node.js 26, one container |
| `tcp` | single | TCP service served by socat, one container |

Notes on `nginx-php-db`:

- The site goes in `shared/app/`, and the SQL that runs when the database first starts goes in `shared/db/`. Keep at least one file in each of the two subfolders, or the build fails.
- nginx serves every file under `shared/app/` that does not end in `.php` as is, dotfiles such as `.git/` or `.env` included, so remove from the upload whatever players should not see.
- The site is in the php image only, and nginx mounts `/app` from php read-only at run time.
- Files that PHP writes at runtime (for example uploads) are served by nginx too, but only once their folder is writable by PHP's user (see [Mounting another service's folder](#mounting-another-services-folder)).
- The php image installs its PHP extensions with `docker-php-ext-install`. When Nexus is configured, the build tools it needs come from Nexus. A challenge made from an older template keeps downloading them from the official source; to change that, replace the first `RUN` of its php Dockerfile with the one in `backend/templates/nginx-php-db/php/Dockerfile`.
- The db's Dockerfile has a `HEALTHCHECK`, so the instance link appears once MariaDB has finished initialising, or when the wait limit is reached (see [Waiting for healthy containers](#waiting-for-healthy-containers)). An existing challenge made from an older template gets the wait after you add this line to the db's Dockerfile and republish (`healthcheck.sh` ships in the official MariaDB image):

  ```dockerfile
  HEALTHCHECK --interval=30s --timeout=5s --start-period=180s --start-interval=1s --retries=3 CMD ["healthcheck.sh", "--connect", "--innodb_initialized"]
  ```

Notes on `nginx-php-mongo`:

- The PHP site and `composer.json` go in `shared/app/`, and the MongoDB init scripts go in `shared/db/`. Keep at least one file in `shared/db/`, or the build fails. `composer.json` must exist. If the challenge needs no packages, keep a minimal file that only disables Packagist.
- Packagist is disabled, because the company proxy does not serve it. Every package you need, direct or indirect, must be listed as a GitHub `vcs` repository with `"no-api": true`, so composer only uses `git clone`. The template's `composer.json` shows this for `mongodb/mongodb` and its three dependencies.
- You can add the `composer.lock` of an old Lab to `shared/app/`. The warning that the lock file is out of date is harmless.
- With `GIT_SSL_NO_VERIFY=true`, a challenge should keep its `composer.lock`. composer then checks out the exact locked commits and git verifies them by their hashes, so a path that intercepts TLS cannot swap the code. Without a lock file, composer takes whatever versions the network returns.
- composer installs the packages from `composer.json` and `composer.lock` alone, so that step is reused until one of them changes. The autoloader is written afterwards with the whole site, so a `classmap` over your own folders works, but install scripts (such as `post-install-cmd`) still run without your site's files.
- Players cannot read `vendor/`, `composer.json`, `composer.lock` or `auth.json` (composer's token file): nginx answers 404 for them, and for the `.php` files under `vendor/` as well. Every other file under `shared/app/` that does not end in `.php` is served as is, dotfiles such as `.git/` or `.env` included, so remove from a ported Lab whatever players should not see.
- The account is `root` with the password `change-me`, and it lives in the `admin` database, so a connection string you write yourself needs `authSource=admin` (for example `mongodb://root:<password>@db/app?authSource=admin`). To change the password, change it in the env of both the db and the php service.
- An init script can be `.js` or `.sh`. To write the flag into MongoDB, use a `.sh` that reads `FLAG`.
- The db's Dockerfile has a `HEALTHCHECK`, so the instance link appears only after the db is healthy, or when the wait limit is reached.
- MongoDB 5 and later needs a CPU with AVX, so the db cannot run on a VM whose host hides AVX from it.
- For PHP 8.3, change both `FROM csftech/php-ext:8.6-fpm-alpine` lines in the php Dockerfile to `8.3`.

## Using Nexus in your own Dockerfile

Publishing passes five BuildKit secrets to every service build: `nexus_apk`, `pip_conf`, `npmrc`, `goproxy` and `gosumdb`.
They are empty when Nexus is not configured, so the same `Dockerfile` also builds with the official sources. How to configure Nexus is in [Nexus package sources](install.md#nexus-package-sources).

A secret exists only while its `RUN` executes, so the login never reaches a layer, `docker history` or the publish log. To use it in your own install step, mount the secret on that `RUN` and point the tool at it on the same line, as the templates do:

```dockerfile
# pip
RUN --mount=type=secret,id=pip_conf,required=false,mode=0444 \
    PIP_CONFIG_FILE=/run/secrets/pip_conf pip install --no-cache-dir -r requirements.txt
# npm: the tmpfs keeps npm's cache and logs out of the image. Add it to every RUN that runs npm
# (npm ci, npm run build), also in a challenge made from an older node-nextjs template.
RUN --mount=type=secret,id=npmrc,required=false,mode=0444 \
    --mount=type=tmpfs,target=/root/.npm \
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

Keep `required=false` on every secret mount so the build runs when no secret is given.

On a file mount also keep `mode=0444`, which lets any `USER` read it (an `env=` mount, like the Go example, has no mode). A step that does not mount a secret goes to the official sources and fails inside the company network.

## What challenge containers can reach

Challenge containers have no internet access and no outside DNS. Service names inside the instance (for example `db`) resolve as usual. Whatever the challenge needs to download belongs in the build, which is not restricted. A challenge that needs the internet while it runs is not supported.

A reverse shell must connect to the VM's address on the NAT segment (the 192.168.x.y that `ip addr` shows) or to the trainee's computer on that segment. The bridge gateway address (`172.x.0.1`) is blocked. A listener such as `nc -lvnp 4444` run by the trainee on the VM receives the shell. The rules are in [The instance firewall](security.md#the-instance-firewall).

On Alpine, the VM delivered to trainees, instances reach neither the services of the VM itself nor any port published at the VM's address, so a reverse shell goes to the trainee's Kali VM. That includes a container that calls its own instance at the VM's address and published port: inside one instance, use the service names, for example `http://web`.

## Using the company proxy in your own Dockerfile

Publishing also passes three secrets for the company proxy to every service build: `https_proxy`, `no_proxy` and `git_ssl_no_verify`. How to configure the proxy is in [The proxy](install.md#the-proxy).

When no proxy is configured, all three are empty. A step that mounts them then connects directly. To reach the internet through the proxy, as the composer step of `nginx-php-mongo` does, mount all three on that `RUN`:

```dockerfile
# git skips TLS checks whenever GIT_SSL_NO_VERIFY is set at all (even empty), so keep it only for "true"
RUN --mount=type=secret,id=https_proxy,env=https_proxy,required=false \
    --mount=type=secret,id=no_proxy,env=no_proxy,required=false \
    --mount=type=secret,id=git_ssl_no_verify,env=GIT_SSL_NO_VERIFY,required=false \
    [ "${GIT_SSL_NO_VERIFY:-}" = true ] || unset GIT_SSL_NO_VERIFY; \
    composer install --no-dev --no-interaction --no-progress --prefer-source --optimize-autoloader
```

There is no `http_proxy` secret, so only HTTPS URLs go through the proxy: an `http://` download in such a step still goes direct, which fails inside the company network.

A proxy URL that carries a login is never given to builds: the `https_proxy` secret is then empty and the publish log says so. The proxy has to work without a login. The publish log still masks proxy passwords in other output (the user name stays visible).

## PHP challenges with PECL extensions

A PHP challenge that needs PECL extensions (redis, mongodb, apcu, imagick) or many bundled ones, or that simply wants to skip install steps, can use `FROM csftech/php-ext:8.3-fpm-alpine`.

Use a fixed tag such as `csftech/php-ext:8.3.37-fpm-alpine3.24` to pin a patch version. The images are built in [challsmith-base-images](https://github.com/csftech/challsmith-base-images) and pulled through the company proxy.

- php-fpm is not configured for you. If PHP reads `FLAG`, add `clear_env = no` yourself, as the `nginx-php-db` template does.
- The 8.6 image currently has no redis, apcu or imagick, because they do not compile on PHP 8.6 yet.
