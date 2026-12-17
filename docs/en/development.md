English | [繁體中文](../zh-TW/development.md)

# Development

This page is for maintainers and contributors: how the services fit together, how the scenarios are built, and how to run the tests and the documentation check. The architecture diagram is in the [README](../../README.md#architecture).

## How the services fit together

The platform services bind only to 127.0.0.1. Challenge instance ports bind to 0.0.0.0 by default, so machines on the same network can reach them.
The listen address can be changed on the settings page, see [The settings page](authoring.md#the-settings-page).
On Alpine, `install.sh` writes `CTFD_BIND=0.0.0.0`, an empty `COMPOSE_PROFILES` and `CTFD_INDEX=index-alpine.md` into the installed `challsmith.env`, so CTFd listens on every address, the web app, which is in the compose profile `web`, does not start, and `ctfd-setup` takes the CTFd home page from `infra/ctfd/index-alpine.md`.

A firewall keeps `ops` away from the containers and the registry (see [Security](security.md)).

Challenge images are pushed to `localhost:5000`, and the api pushes the scenarios to the same registry as `registry:5000`. chall-manager pulls both as `registry:5000/...`.

## Scenarios

The two scenarios are written in Go (Go 1.27, pulumi-docker v5.3.0). The api builds them (BuildKit) and pushes them to the registry as OCI artifacts, by `install.sh` and by the rebuild button on the cleanup page.

The button rebuilds the scenario sources that are inside the api image, so after editing `infra/scenarios` rerun `sudo ./install.sh`.

- `registry:5000/challsmith/scenarios/single:v1` starts one container on a per-instance Docker network.
- `registry:5000/challsmith/scenarios/multi:v1` starts several containers on a per-instance Docker network, with one entry service.

## Tests

### Scenario unit tests

Unit tests for the scenarios, run in the same container image the build uses:

```
docker run --rm -v "$PWD/infra/scenarios:/src" -w /src golang:1.27-alpine go test ./...
```

### Shell tests

`tests/*-test.sh` test the shell scripts with temporary files and fake commands: the installer's functions, `cleanup.sh`, `release.sh`, the login screen banner and the functions `finalize.sh` uses. They run the real install functions, so a mistake in a test or a script can change the machine they run on: run them only in a throwaway container or on a test VM, never on your own computer, and with a file size limit. Some cases depend on the system, so run them in an Alpine container, as root and as a normal user:

```
docker run --rm --ulimit fsize=104857600 -v "$PWD:/src:ro" -w /src alpine sh -c 'for t in tests/*-test.sh; do sh "$t" || exit 1; done'
docker run --rm --ulimit fsize=104857600 -u 1000 -v "$PWD:/src:ro" -w /src alpine sh -c 'for t in tests/*-test.sh; do sh "$t" || exit 1; done'
```

and once more under `dash` on an Ubuntu test VM:

```
for t in tests/*-test.sh; do (ulimit -f 204800; dash "$t") || break; done
```

Each test prints `<name> test: PASS`, or a `FAIL:` line for each case that failed.

### End-to-end tests

End-to-end tests run on the installed VM as `aps`. They build and push the images in `tests/e2e/fixtures/`, create instances through the CTFd API, and drive the web app on port 3000.
The tests cover: create, edit, publish, republish, a failing build, login and Origin checks, backup and import preview, and that dragging the order reaches CTFd's `position` and the trainee challenge list.

The runner reads `WEB_ADMIN_USER` and `WEB_ADMIN_PASSWORD` from `challsmith.env`. The cleanup test deletes every trainee and web session, so it runs last in its own pytest, also when other tests failed, and the runner then checks that no `challenge-*` container or volume is left:

```
tests/e2e/run.sh
```

- The runner's pip gets its proxy from the `proxies` section of the Docker client config (`~/.docker/config.json`) of `aps`. If you set one there, its `noProxy` must include `localhost` and `127.0.0.1`, otherwise the tests send CTFd traffic to the proxy.
- The runner mounts a `pip_conf` build secret into its pip container, generated like the one a publish uses: it is empty unless `NEXUS_PYPI_URL` is set (in the environment or `challsmith.env`), and a login is read only from the file named by `NEXUS_CREDENTIALS`.

### The ops isolation check

The `ops` isolation check runs as root. It fails if:

- `ops` can connect to any service container, to the container of an instance with a published port (the firewall's bridge rules for `docker0`, `br-*` and `chal-*` cover every container network, but the script only checks containers that have a published port), to chall-manager, to the registry or to the web app on 127.0.0.1:3000;
- `aps` cannot reach the web app;
- a container on a temporary `challenge-isocheck` network can reach any platform service;
- `ops` cannot reach CTFd and the published instance ports.

The temporary network uses a `chal-` bridge name, so the instance firewall applies to it. Each check that something is blocked has a control that must connect, except the platform ports: they listen on 127.0.0.1 only, so there is nothing to connect to on the other addresses. A blocked probe must also fail within 2 seconds, because the rules reject: a probe that runs into its timeout was dropped or hung, and that counts as a failure. The checks:

- an internet address on port 443 is blocked;
- sshd on the bridge gateway is blocked;
- a reverse shell reaches a root listener and an `ops` listener on the VM's NAT address;
- the platform ports (8000, 3000, 5000) are blocked;
- outside DNS fails both through Docker's embedded DNS and directly at the NAT gateway, while the probe still resolves a container name on its own network;
- the probe network's subnet is a /24 inside 172.16.0.0/12, which only the address pools that `install.sh` sets hand out;
- `ops` still cannot reach a `chal-*` container IP (the published-port check covers it);
- `ops` cannot serve on `[::1]` ports 3000, 5000 and 8000: the check starts an `ops` listener on each, confirms with `ss` that it listens, and root's connection must fail.

Instances bound to `0.0.0.0` are checked on 127.0.0.1 and on the VM IP; other bindings are checked on their own address. Every running challenge instance must also be on `chal-*` networks only and have its Docker `dns` set to `127.0.0.1` and its resolver options set to `timeout:1 attempts:1`. The check also times a lookup through the C library resolver, which must fail within 2 s.

It also starts two temporary plain containers (not chall-manager instances) with container ports 3000 and 5000 to confirm that `ops` reaches them through the VM IP while the container IP stays blocked. The VM-IP checks are skipped when the VM has no global IPv4 address:

```
sudo tests/ops-isolation.sh
```

## Documentation check

The docs exist in two languages, `docs/en` and `docs/zh-TW`. One script checks that they match, and a second script tests that checker. Both use only the Python standard library, and the project has no CI, so run them by hand before you commit documentation changes.

`python tests/docs-check.py` checks that:

- `docs/en` and `docs/zh-TW` have the same file names;
- files of the same name have the same number of headings at each level;
- every relative link and image in `README.md`, `README_ZH-TW.md`, `SECURITY.md` and both docs folders points to an existing file.

It does not check `#anchor` links, only the files they point to.

It prints `docs check: OK`, or one problem per line and exits with 1. It takes an optional root directory: `python tests/docs-check.py [ROOT]`.

`python tests/test_docs_check.py` runs the unit tests of the checker itself. Run it after changing `tests/docs-check.py`.
