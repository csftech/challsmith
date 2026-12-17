English | [繁體中文](../zh-TW/release.md)

# Release

This page is for whoever hands the VM to trainees: what the cleanup deletes and keeps before you export the VM, and on Alpine, how `release.sh` publishes the challenges and `finalize.sh` prepares the VM for the OVA export.

## Run the cleanup

Before exporting the VM for trainees, open the Cleanup page of the web app and type `CLEANUP`, or run `sudo ./cleanup.sh` as `aps` (or root), which asks for the same confirmation. On Alpine, `release.sh` and `finalize.sh` run the cleanup for you (see [Release on Alpine](#release-on-alpine)).

`sudo ./cleanup.sh --dry-run` prints the list of what will be removed and kept, and changes nothing. The Cleanup page shows the same list before you confirm.

The cleanup and the scenario rebuild are refused while a challenge is being published, or while a bulk publish is still running (even between two challenges). Wait for it to end, or press "Cancel the rest" on the challenge list.

## What it deletes

- every chall-manager instance, and leftover `challenge-*` containers, networks and volumes;
- every CTFd user that is not an admin;
- every web app session, so you are logged out;
- every Docker image and local-registry tag that nothing needs, then the build cache, the build history (BuildKit keeps recent builds with their full logs) and unused anonymous volumes (named volumes stay). The registry is garbage-collected afterwards so the space is really freed; it is stopped for a moment while that runs;
- the Nexus login, `/etc/challsmith/secrets/nexus.credentials`.

It keeps the challenges, the git settings and the CTFd admin account.

## Images that are always kept

These images and registry tags are always kept:

- images used by any container, running or stopped (all challsmith services);
- images that a CTFd challenge runs, read from each `dynamic_iac` challenge's `additional` (single `image`, multi `services[].image`);
- the scenarios, `challsmith/scenarios/*` in the registry;
- the template base images (every `FROM` in `backend/templates/**/Dockerfile` and every image-only service in a `template.yml`, such as `mariadb:lts`, local and as registry mirror copies);
- what `CLEANUP_KEEP_IMAGES` in `challsmith.env` lists: comma-separated globs on `repo:tag`, default `csftech/php-ext:*,golang:1.27-alpine` (golang builds the scenarios, at install and on a rebuild).

A registry tag is deleted by its manifest digest, so a tag whose digest a kept tag also points to stays.

Everything else goes: old builds, e2e images, images pulled by hand. They come back through the Docker Hub mirror or the next publish. The list is computed again after the instances are gone, so the run can remove the images that only those instances used.

## Release on Alpine

Alpine has no web app. After the install and the reboot, `release.sh` publishes the challenges and `finalize.sh` prepares the VM for delivery. Both run as root in `/opt/challsmith`.

### Publish with release.sh

```
cd /opt/challsmith
./release.sh --git <URL> [--branch <branch>] [--dir <folder>]
./release.sh <backup.tar.gz>
```

The source is a Git repository or a backup archive from the web app (see [Git and backup](sync.md)); the path of a backup archive is relative to the folder you run `release.sh` from. `--branch` defaults to `main`, and `--dir`, the folder of the challenges in the repository, to `challenges`. The URL takes no login: for a private repository, export `CHALLSMITH_GIT_USER` and `CHALLSMITH_GIT_TOKEN` first. They are used for this run only and never stored in the database.

`release.sh` makes the database and CTFd match the source:

- Before anything is published, every challenge that the database has and the source does not is deleted from the database and from CTFd, with one line each (`Removing <slug>: not in the source.`). So a wrong `--branch` or `--dir` deletes challenges: run it again with the right source and they come back.
- A challenge that differs between the database and the source takes the source's version.
- When the source has an invalid challenge, nothing changes, and the invalid challenges are listed with the reason. A source without any challenge is an error.

Then every challenge is published, one build after another, which can take a while. The pre-export cleanup runs only once all of them are published (see [What it deletes](#what-it-deletes)). After a failed publish, the images built so far stay, so fix that challenge in the source and run `release.sh` again. Once every challenge is published and the cleanup has run, the stored Nexus login is deleted: to run `release.sh` again after that with a Nexus that needs a login, put `nexus.credentials` back next to `challsmith.env` and run `./install.sh` first (see [Nexus package sources](install.md#nexus-package-sources)).

`release.sh` runs only on Alpine. On Ubuntu Desktop, publish from the web app.

Ctrl-C and a dropped SSH connection (a hang-up) both stop the release; run `release.sh` again to finish it. A long release keeps running after the SSH connection drops when you start it with `nohup`, for example `nohup ./release.sh <backup.tar.gz> > /tmp/release.log 2>&1 &`, then follow it with `tail -f /tmp/release.log`.

### The summary

`release.sh` ends with a summary, for example:

```
Summary
  source     git https://github.com/example/challenges (main, challenges)
  imported   12 challenges
  removed    1 challenge
  published  12 of 12
  cleanup    done
  CTFd       http://<VM-IP>:8000
  result     OK
```

| Line | Meaning |
|---|---|
| `source` | The Git repository with its branch and folder, or `backup archive` |
| `imported` | The challenges of the source written to the database, unchanged ones included. `nothing` when the source has invalid challenges |
| `removed` | The challenges deleted because the source does not have them. `failed` when a deletion failed, which stops the release |
| `published` | `<n> of <all>`: the challenges on CTFd, those already published and unchanged included. `skipped` when an earlier step stopped the release, `failed` when publishing stopped as a whole |
| `cleanup` | `done`, `skipped` when not every challenge was published, or `failed` |
| `CTFd` | CTFd's address for the trainees |
| `result` | `OK` when every challenge is published and the cleanup is done, `FAILED` otherwise |

Above the summary, `release.sh` lists the invalid challenges and the challenges that were not published, each with a one-line reason, and prints the last 20 lines of the publish log of each failed publish. The exit code is 0 for `OK`, 1 for `FAILED`, 2 for wrong arguments and 130 after Ctrl-C. When the import itself fails, for example when Git cannot be reached, `release.sh` prints `release failed:` and the reason instead of a summary, and exits with 1.

### Finish with finalize.sh

`finalize.sh` cannot be undone, so check CTFd from a Kali VM first, for example by starting an instance and submitting its flag. Then, in `/opt/challsmith`:

```
./finalize.sh
```

It checks four things first, and changes nothing when one fails: AppArmor is on (see [AppArmor is not on after the reboot](troubleshooting.md#apparmor-is-not-on-after-the-reboot)), the root file system is ext2, ext3 or ext4, zerofree is installed, and the folder that `install.sh` recorded is a copy of challsmith (or is already gone). It then lists the five steps and asks you to type `finalize` (`--yes` skips the question):

1. The pre-export cleanup runs once more, so the accounts and instances of your test with Kali go too.
2. The proxy and Nexus settings are cleared: their values in `/opt/challsmith/challsmith.env`, Docker's proxy settings in `/etc/conf.d/docker`, the three `upstream_*` proxy files in `/etc/challsmith/secrets` that the api reads, and the Nexus settings in the environment of the api container, which is created again. The lines of `/etc/apk/repositories` that start with `NEXUS_APK_URL` move back to Alpine's CDN. If you answered the proxy question of `setup-alpine`, the `/etc/profile.d/proxy.sh` it wrote is deleted.
3. The folder `install.sh` ran from is deleted, and so is root's shell history (`/root/.ash_history`).
4. The firewall that blocks the internet is turned on (see [The firewall that blocks the internet](security.md#the-firewall-that-blocks-the-internet)).
5. Docker and the other services stop, the root file system becomes read-only, zerofree writes zeros to its unused blocks, and the VM powers off.

Every step can run again: when one fails, `finalize.sh` says which, so fix the cause and run it again. When step 5 fails, the services are already stopped, and a reboot starts them again (see [The root file system cannot be made read-only](troubleshooting.md#the-root-file-system-cannot-be-made-read-only)).

### Export the OVA

Once the VM has powered off, export it in VMware Workstation (File > Export to OVF, saved as `.ova`). Trainees import the OVA, start the VM and open, from their Kali VM, the CTFd address that its login screen shows. A VM without a network address says so on its login screen instead.

## Related behavior

- Deleting a challenge in the web app also removes its built images, locally and in the registry (no garbage collection then; the next cleanup frees the space).
- Before the export, also read [Security](security.md) for what the exported VM protects and what it does not.
