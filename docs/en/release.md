English | [繁體中文](../zh-TW/release.md)

# Cleanup before release

This page is for whoever hands the VM to trainees: what the cleanup deletes and keeps before you export the VM.

## Run the cleanup

Before exporting the VM for trainees, open the Cleanup page of the web app and type `CLEANUP`, or run `sudo ./cleanup.sh` as `aps` (or root), which asks for the same confirmation.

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

## Related behavior

- Deleting a challenge in the web app also removes its built images, locally and in the registry (no garbage collection then; the next cleanup frees the space).
- Before the export, also read [Security](security.md) for what the exported VM protects and what it does not.
