English | [繁體中文](README_ZH-TW.md)

# challsmith

challsmith is a CTFd training environment that runs on one Ubuntu 26.04 VM. It is installed once, exported as a vmdk and handed to new hires, who solve web challenges in their own copy.

CTFd runs with the ctfd-chall-manager plugin, and every challenge instance is started on demand by chall-manager as Docker containers. Each instance gets its own dynamic flag.

![The challenge list in the authoring web app](docs/images/en/challenge-list.png)

## Features

- A web app on `http://127.0.0.1:3000` for authors: pick a template, edit the files and publish. The app builds the images and creates the CTFd challenge.
- Single-container and multi-container challenges, with templates for PHP, nginx with PHP and MariaDB or MongoDB, Flask, Next.js and TCP services.
- A dynamic flag for every instance, so trainees cannot copy each other's flags.
- Git sync, backup and import of all challenges.
- Optional company proxy and Nexus package sources for builds inside a company network.
- A firewall that keeps the trainee account `ops` away from the containers, the registry and the web app, while `ops` can still reach CTFd and the instance ports. Challenge instances reach only 192.168.0.0/16 (the VMware NAT segment and the 192.168 networks behind it), not the internet.
- One cleanup before the VM is exported to trainees.

## What trainees see

Trainees log in to CTFd on `http://127.0.0.1:8000`, open a challenge and start their own instance. CTFd shows the address to attack. The CTFd home page tells them how it works; its text is [`infra/ctfd/index.md`](infra/ctfd/index.md) ([how it is installed](docs/en/install.md#the-ctfd-home-page)).

![A challenge in CTFd with the connection address of the instance](docs/images/en/ctfd-instance.png)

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

More about how the services fit together is in [development.md](docs/en/development.md).

## Quick install

On an Ubuntu 26.04 Desktop VM with internet access:

1. Copy the repository to the VM, then `cp challsmith.env.example challsmith.env` and edit it. The CTFd admin name and email are required.
2. Run `sudo ./install.sh`. It is safe to re-run.
3. Set the passwords: `sudo passwd aps` and `sudo passwd ops`.
4. Open `http://127.0.0.1:8000` (CTFd) and `http://127.0.0.1:3000` (the web app) and log in with the admin accounts.

Details, the company network and Nexus are in [install.md](docs/en/install.md).

## Documentation

| Page | What it covers |
|---|---|
| [Install](docs/en/install.md) | Install, uninstall, company network, Nexus package sources |
| [Authoring](docs/en/authoring.md) | Create, edit and publish challenges, the challenge list, templates, the settings page |
| [Sync](docs/en/sync.md) | Git export and import, backups |
| [Release](docs/en/release.md) | Cleanup before the VM is exported |
| [Reference](docs/en/reference.md) | Creating a challenge by hand, how the flag is read, `single` and `multi` keys |
| [Troubleshooting](docs/en/troubleshooting.md) | Finding errors, known limitations |
| [Security](docs/en/security.md) | Ports, the `ops` firewall, the instance firewall (only 192.168.0.0/16, no internet), web app login, isolation |
| [Development](docs/en/development.md) | Services, scenarios, tests, the documentation check |
