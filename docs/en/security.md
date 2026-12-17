English | [繁體中文](../zh-TW/security.md)

# Security

This page is for whoever reviews or operates the VM and needs to know what the security model covers: which ports are exposed, how `ops` is confined, and what the VM does not protect against.

## Trust model

- `ops` is not in the docker group. `/opt/challsmith` is mode 750 and `challsmith.env` is 600.
- chall-manager mounts `docker.sock`, which is root-equivalent on the VM. The VM is meant for throwaway training use only.
- `api` mounts `docker.sock`, so a login to the web app is root-equivalent on the VM. The firewall therefore blocks `ops` from port 3000 as well, and if the firewall fails to load, the `ops` account stays expired.
- On Alpine there is no `ops` account and no web app, and Docker Compose runs as root. Trainees own the whole VM and can get root from its console. The protections there are the instance firewall, the firewall that blocks the internet, and AppArmor.

## Exposed ports

The platform services (CTFd, the web app, the registry) bind only to 127.0.0.1. On Alpine, CTFd binds to every address (`0.0.0.0:8000`) so that trainees reach it from their Kali VM, and there is no web app.

Instance ports bind to `0.0.0.0` by default, so any machine on the same network can reach them.

Change the listen address on the settings page (see [The settings page](authoring.md#the-settings-page)), for example to `127.0.0.1` for local-only access. Instances are deliberately vulnerable, so on an untrusted network set the listen address to `127.0.0.1` or use a host-only network.

## The ops firewall

The VM itself can reach the container networks, so `ops` is confined by an nftables table `inet challsmith_ops` (`/etc/challsmith/ops-firewall.nft`, loaded at boot by `challsmith-ops-firewall.service`).

- Egress is default-deny for `ops` (only sockets owned by `ops`; other users are unaffected) except loopback.
- It allows replies on connections that others opened to `ops` (see the reverse shell item below), rejects the connections `ops` opens into the Docker bridges (`docker0`, `br-*` for the compose network, `chal-*` for the instance networks) and to the registry port 5000 and the web app port 3000 on every local address, then allows the rest of loopback and rejects everything else.
- The 3000/5000 rule matches the port `ops` dialed (`ct original proto-dst`), not the translated one, so an instance whose container port is 3000 or 5000 stays reachable on its published port, while a direct connection to 3000 or 5000 is still rejected.
- Docker translates a connection to the VM's own address and a published port before this filter runs, but the filter still sees it as loopback traffic, so the bridge rules do not match it and the rule must use the port as dialed.
- `ops` still reaches CTFd on 127.0.0.1:8000, the instance ports (127.0.0.1 through Docker's root-owned port proxy, the VM's own address through Docker's address translation), and local listeners such as Burp's proxy.
- Without this, `ops` could call the unauthenticated chall-manager API and read every instance flag, read the CTFd sessions in redis, or push a scenario to the registry that chall-manager would run with `docker.sock`.
- The default deny also stops software telemetry and update checks (Burp, Firefox). DNS lookups still resolve through the local stub (127.0.0.53, run by another user), so `ops` can resolve names but not connect.
- `ops` may answer connections that instances open, and only those: the exception covers replies that leave through a `chal-*` instance bridge (`ct direction reply ct state established,related`), so a listener such as `nc -lvnp 4444` run by the trainee on the VM receives reverse shells from instances. `ops` still cannot open new connections to containers, and the `chal-*` instance bridges stay in the reject list for connections `ops` starts. Local clients on loopback (127.0.0.1, `::1`, and the VM's own addresses dialed from inside the VM) still get answers from an `ops` listener on any port except 3000, 5000 and 8000. What `ops` can no longer do is answer hosts outside the VM, such as the NAT segment, or containers on `docker0` and `br-*`. It cannot serve on 3000, 5000 or 8000 on `::1` (compose publishes those ports on 127.0.0.1 only, so a fake web app, registry or CTFd there would catch clients that try `::1` for `localhost`). `ops` still uses CTFd on 8000 as a client.
- A reverse shell must target the VM's address on the NAT segment (the 192.168.x.y that `ip addr` shows) or the trainee's computer on that segment, not a 172.x bridge gateway (see [The instance firewall](#the-instance-firewall)).
- Consequence: `ops` has no internet access from the VM (no web browsing, no Burp BApp Store or updates, no Firefox add-ons), and the company intranet is unreachable too.

The firewall fails closed: `challsmith-ops-firewall.service` expires the `ops` account before loading the rules and unlocks it only after they loaded, so `ops` cannot log in if the load fails (`aps` is not affected).

Docker keeps the per-instance `challenge-*` networks apart from the compose network; `tests/ops-isolation.sh` verifies it (see [Tests](development.md#tests)).

The firewall relies on Docker's userland proxy (the default). With `"userland-proxy": false` in `daemon.json`, loopback traffic to published ports is routed into the bridges and `ops` loses CTFd too, so keep the default.

## The instance firewall

Every challenge instance gets its own Docker network, and its bridge interface is named `chal-` plus 10 hex characters derived from the instance identity (single-container challenges no longer use Docker's default bridge). The nftables table `inet challsmith_instances` (`/etc/challsmith/instance-firewall.nft`, loaded by `challsmith-instance-firewall.service` before Docker, on Alpine by the OpenRC service `challsmith-firewall`) matches only traffic coming from `chal-*` bridges, so builds and the platform containers are not affected.

Allowed:

- replies to connections made into the instance (players). Only reply packets pass this rule, so the instance's own packets meet the destination rules every time, and a connection it opened while the table was missing is cut when the table is loaded again;
- traffic inside one instance (for example php to `db`);
- any destination in 192.168.0.0/16: the VM's own NAT address (on Ubuntu Desktop only, see below), the trainee's computer, other VMs on that segment, the NAT gateway, and the other 192.168 networks behind it.

Blocked:

- packets whose source address does not belong to the instance network (a reverse-path check, so a forged source address never leaves);
- the internet and every other private range. The company proxy and Nexus are in 10.0.0.0/8, so instances cannot reach them either;
- the host through the bridge gateway addresses (for example sshd on `172.x.0.1`);
- the host's TCP ports 8000, 3000 and 5000 (CTFd, the web app and the registry, which listen on 127.0.0.1 only anyway);
- other Docker networks;
- port 53, which includes direct DNS queries to the NAT gateway;
- all IPv6.

On Ubuntu Desktop, the VM's own NAT address is inside 192.168.0.0/16, so an instance can still reach services that listen on every address of the VM, such as sshd, and authors can test reverse shells with a listener on the VM. The same holds for the ports that other instances publish: Docker keeps instance networks apart, but `<the VM's NAT address>:<published port>` of another instance is reachable.

On Alpine, `challsmith-firewall` also loads the table `inet challsmith_instance_host` (`/etc/challsmith/instance-host.nft`), so instances reach no service of the VM itself, whichever address DHCP gives the VM. They still reach the other machines in 192.168.0.0/16, such as Kali, where a reverse shell goes. A port published at the VM's address is blocked too, whether it belongs to another instance or to the instance itself, so inside one instance, use the service names instead, for example `http://web`.

Outside DNS is stopped in a second way. Docker's embedded DNS sends its upstream queries from the host, where the firewall cannot see them, so every instance container runs with Docker `dns` set to `127.0.0.1`, with the resolver options `timeout:1 attempts:1`. Outside names then fail within about a second (without the options the C library resolver would wait 5 s), while service names inside the instance (for example `db`) still resolve.

Docker does not start without the table: a drop-in for `docker.service` refuses to start Docker unless the table is loaded, so after a boot or a Docker restart no instance runs without the rules. Reloading the rules never restarts Docker. The drop-in checks only when Docker starts, though. While Docker runs, `nft flush ruleset`, `nft delete table inet challsmith_instances`, or a start or restart of `nftables.service` with Ubuntu's default `/etc/nftables.conf` (it starts with `flush ruleset`) removes the table, and running instances are unrestricted until it is loaded again. A full flush also removes Docker's own rules and the `ops` firewall. Do not enable or start `nftables.service` with its default configuration. [Docker does not start](troubleshooting.md#docker-does-not-start) shows how to restore the rules.

On Alpine, the OpenRC service `challsmith-firewall` loads both tables in the boot runlevel, and Docker needs that service (`rc_need` in `/etc/conf.d/docker`), so Docker does not start when the rules fail to load. Do not enable Alpine's own `nftables` service: the `/etc/nftables.nft` it loads starts with `flush ruleset`, which removes the instance firewall and the firewall that blocks the internet.

Docker's default address pools are set to 172.16.0.0/12 in /24s (`install.sh` writes them into `/etc/docker/daemon.json` and keeps other settings), so an instance network never lands inside 192.168.0.0/16. Otherwise the allow rule would also allow traffic to the gateway and to other Docker networks. Upgrading to this version restarts Docker once because of this setting, so running instances are reset as after a reboot.

Check it with `sudo tests/ops-isolation.sh` (see [The ops isolation check](development.md#the-ops-isolation-check)).

## The firewall that blocks the internet

On Alpine, `finalize.sh` turns on the nftables table `inet challsmith_lockdown` (`/etc/challsmith/lockdown.nft`), which `challsmith-firewall` then loads after the instance firewall at every boot. From then on, the VM and the platform's containers reach only:

- loopback;
- 192.168.0.0/16, the VMware NAT segment and the 192.168 networks behind it, where the trainees' Kali VMs are;
- 172.16.0.0/12, Docker's networks, where the platform services talk to each other;
- DHCP, so that the VM keeps its address.

Replies pass, and every other destination is dropped, IPv6 included. Connections in are not limited, so Kali reaches CTFd on port 8000 and the instance ports, and SSH stays as the system had it. The instances are still limited by the instance firewall, and this table lets them reach nothing more: a reverse shell to a Kali VM in 192.168.0.0/16 works, the internet does not.

## AppArmor on Alpine

Ubuntu turns AppArmor on by default. Alpine's kernel has AppArmor but does not turn it on, so on Alpine the last step of `install.sh` installs the `apparmor` package, adds its service to the boot runlevel, adds `apparmor` to the kernel's `lsm=` parameter in `/etc/default/grub` (keeping the security modules the kernel runs already) and writes GRUB's configuration again. AppArmor is on from the next boot. Docker picks the profile when it starts a container, so after that reboot every container runs under Docker's default profile `docker-default`: the platform's containers, created during the install, as well as every instance.

## Web app login

One account from `challsmith.env`, checked in constant time.

- A session is a random token in an `HttpOnly`, `SameSite=Strict` cookie that lasts 12 hours, and only its BLAKE3 hash is stored, so the database cannot be used to log in.
- The browser talks only to `web`, which calls `api` for it, and `api` checks the session on every endpoint except login, so `web` is not the only guard.
- Writes need an `Origin` whose host equals the request's `Host`, and that `Host` must be in `WEB_ALLOWED_HOSTS` (a request with any other `Host` is refused).
- The `/api/auth/*` routes cannot be reached from the browser.

## Nexus login

Stored only in `/etc/challsmith/secrets/nexus.credentials` (root, `0600`), never in `challsmith.env`, `/opt/challsmith`, an image layer, a build argument or the publish log.

The cleanup deletes the file, so a later build needs the file back and `sudo ./install.sh`. The compose build secrets default to empty files, so a manual `docker compose up --build` builds from the official sources: run `sudo ./install.sh` to apply Nexus.

## Company proxy in challenge builds

Publishing gives the company proxy settings to the challenge build steps that mount the proxy secrets, and those steps can reach the internet through the proxy (see [Using the company proxy in your own Dockerfile](authoring.md#using-the-company-proxy-in-your-own-dockerfile)). With `GIT_SSL_NO_VERIFY=true`, git in those steps also skips TLS checks. The secrets only hand over the settings: nothing on the build network stops a step from using a proxy whose address it knows. Challenge content reaches a build from the web app admin directly and, through Git sync and backup imports, from whoever controls those sources. Git sync and backup imports also change Dockerfiles and `composer.json`, so content the admin did not write can use the proxy during a build. A proxy URL that carries a login is never given to challenge builds: the `https_proxy` secret is empty and the publish log says so, so no build can read the login. Builds only ever get a login-free proxy, so what such a step can do is reach the internet through it. The publish log still masks proxy passwords in any other output. Running challenge containers still never get the proxy, and they cannot reach it (see [The instance firewall](#the-instance-firewall)).

## Before exporting the VM

Run the cleanup (see [Release](release.md)). `sudo ./cleanup.sh` runs the cleanup CLI in the `api` container and asks for confirmation.

On Alpine, `release.sh` runs the cleanup once every challenge is published, and `finalize.sh` runs it again, then clears what the delivered VM must not keep (see [Release on Alpine](release.md#release-on-alpine)):

- the proxy and Nexus settings in `challsmith.env`, in `/etc/conf.d/docker`, in the `upstream_*` proxy files of `/etc/challsmith/secrets`, in the api container and in the `/etc/profile.d/proxy.sh` that `setup-alpine` writes, because the delivered VM reaches neither and a proxy URL may carry a login. The lines of `/etc/apk/repositories` that start with `NEXUS_APK_URL` move back to Alpine's CDN;
- the folder `install.sh` ran from, and root's shell history;
- what deleted files left on the disk: zerofree writes zeros to the unused blocks of the root file system.

The cleanup has deleted the Nexus login by then. challsmith does not store the Git login of a private repository, and `finalize.sh` also deletes root's shell history, where an `export CHALLSMITH_GIT_TOKEN=…` typed at the console would otherwise stay. The api and its database, which holds the challenges' files, stay in the delivered VM, because the reset at boot deletes the instances through the api. No web app reaches them there, but whoever gets root on the VM can read them.

## Known limits

Limits such as "anyone with the vmdk can get root" are listed in [Known limitations](troubleshooting.md#known-limitations).

The supply-chain caveats are described in [Install](install.md): the Burp Suite installer is not verified ([Install](install.md#install-1)), the Pulumi plugin checksum detects corruption but not a compromised download host ([The Pulumi docker plugin](install.md#the-pulumi-docker-plugin)), and `GIT_SSL_NO_VERIFY` skips the TLS check for the CTFd plugin clone, for the Pulumi plugin download and for git in the challenge build steps that mount the proxy secrets, while a plain-http Nexus sends its login unencrypted ([Nexus package sources](install.md#nexus-package-sources)).
