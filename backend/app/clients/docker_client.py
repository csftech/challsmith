import json
import os
import subprocess
from collections import deque
from collections.abc import Callable
from pathlib import Path

Log = Callable[[str], None]


class DockerError(Exception):
    pass


def healthcheck_enabled(config_json: str) -> bool:
    """Whether `docker image inspect --format '{{json .Config.Healthcheck}}'` output is a real healthcheck."""
    config = json.loads(config_json)
    if not config or not config.get("Test"):
        return False
    return config["Test"][0] != "NONE"


def _build_env(proxy_env: dict[str, str] | None) -> dict[str, str]:
    # buildx otherwise runs git in the build context, and a challenge can plant a malicious .git there
    return {**(proxy_env or {}), "BUILDX_GIT_INFO": "0", "BUILDX_GIT_LABELS": "0"}


class DockerOps:
    def _run(self, cmd: list[str], log: Log, shown: str | None = None, quiet: bool = False,
             env: dict[str, str] | None = None) -> list[str]:
        """Run cmd, streaming merged stdout/stderr to log; raise DockerError on a non-zero exit.
        env is added to this process's environment for cmd only."""
        if not quiet:
            log("$ " + (shown or " ".join(cmd)))
        p = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, errors="replace",
                             env={**os.environ, **env} if env else None)
        lines: list[str] = []
        tail: deque[str] = deque(maxlen=20)
        for line in p.stdout:
            line = line.rstrip("\n")
            lines.append(line)
            tail.append(line)
            if not quiet:
                log(line)
        if p.wait() != 0:
            raise DockerError(f"{cmd[0]} {cmd[1]} exited with {p.returncode}:\n" + "\n".join(tail))
        return lines

    def build(self, context_dir: Path, tag: str, log: Log, secrets: dict[str, Path] | None = None,
              proxy_env: dict[str, str] | None = None) -> None:
        # the secret files hold the credentials; the command line only names their paths
        flags = [a for sid, p in (secrets or {}).items() for a in ("--secret", f"id={sid},src={p}")]
        # BuildKit asks the CLI for registry tokens (Docker Hub's anonymous one too), so the CLI needs the
        # company proxy; the daemon pulls with its own. RUN steps never see the CLI's environment.
        self._run(["docker", "build", "--progress=plain", "-t", tag, *flags, str(context_dir)], log,
                  env=_build_env(proxy_env))

    def build_output(self, context_dir: Path, dest: Path, log: Log, secrets: dict[str, Path] | None = None,
                     proxy_env: dict[str, str] | None = None) -> None:
        """Build and export the final stage's files to dest instead of making an image."""
        flags = [a for sid, p in (secrets or {}).items() for a in ("--secret", f"id={sid},src={p}")]
        self._run(["docker", "build", "--progress=plain", "--output", f"type=local,dest={dest}", *flags,
                   str(context_dir)], log, env=_build_env(proxy_env))

    def push(self, tag: str, log: Log) -> None:
        self._run(["docker", "push", "--", tag], log)

    def pull(self, image: str, log: Log) -> None:
        self._run(["docker", "pull", "--", image], log)

    def tag(self, src: str, dst: str, log: Log) -> None:
        self._run(["docker", "tag", "--", src, dst], log)

    def remove_containers(self, name_prefix: str, log: Log) -> int:
        ids = self._run(["docker", "ps", "-a", "-q", "--filter", f"name=^{name_prefix}"], log, quiet=True)
        if ids:
            self._run(["docker", "rm", "-f", *ids], log)
        return len(ids)

    def remove_networks(self, name_prefix: str, log: Log) -> int:
        ids = self._run(["docker", "network", "ls", "-q", "--filter", f"name=^{name_prefix}"], log, quiet=True)
        if ids:
            self._run(["docker", "network", "rm", *ids], log)
        return len(ids)

    def remove_volumes(self, name_prefix: str, log: Log) -> int:
        ids = self._run(["docker", "volume", "ls", "-q", "--filter", f"name=^{name_prefix}"], log, quiet=True)
        if ids:
            self._run(["docker", "volume", "rm", *ids], log)
        return len(ids)

    def list_images(self, log: Log) -> list[tuple[str, str, int]]:
        """(image id, "repo:tag" or "" when untagged, size in bytes), one row per tag."""
        out = self._run(["docker", "images", "--no-trunc", "--format", "{{.ID}}\t{{.Repository}}\t{{.Tag}}"], log, quiet=True)
        rows = [line.split("\t") for line in out if line]
        ids = sorted({r[0] for r in rows})
        sizes: dict[str, int] = {}
        if ids:
            for line in self._run(["docker", "image", "inspect", "--format", "{{.Id}}\t{{.Size}}", *ids], log, quiet=True):
                if line:
                    i, size = line.split("\t")
                    sizes[i] = int(size)
        return [(i, "" if "<none>" in (repo, tag) else f"{repo}:{tag}", sizes.get(i, 0)) for i, repo, tag in rows]

    def container_image_ids(self, log: Log) -> set[str]:
        """Image ids of every container, running or stopped."""
        ids = self._run(["docker", "ps", "-a", "-q", "--no-trunc"], log, quiet=True)
        if not ids:
            return set()
        return {line for line in self._run(["docker", "inspect", "--format", "{{.Image}}", *ids], log, quiet=True) if line}

    def remove_image(self, ref: str, log: Log) -> None:
        # never -f: an image a container still uses must make this fail
        self._run(["docker", "image", "rm", "--", ref], log)

    def prune(self, log: Log) -> None:
        """Dangling images, all build cache, anonymous unused volumes (named volumes stay: no -a)."""
        self._run(["docker", "image", "prune", "-f"], log)
        self._run(["docker", "builder", "prune", "-af"], log)
        self._run(["docker", "volume", "prune", "-f"], log)

    def has_healthcheck(self, image: str, log: Log) -> bool:
        """Whether a local image defines a HEALTHCHECK."""
        out = self._run(["docker", "image", "inspect", "--format", "{{json .Config.Healthcheck}}", "--", image],
                        log, quiet=True)
        return healthcheck_enabled(out[0])

    def compose_container(self, project: str, service: str, mount: str, log: Log) -> tuple[str, str, str]:
        """(container id, image, volume mounted at `mount`) of a compose service's only container."""
        cid = self.service_container(project, service, log)
        fmt = "{{.Config.Image}}\t{{range .Mounts}}{{if eq .Destination \"" + mount + "\"}}{{.Name}}{{end}}{{end}}"
        image, volume = self._run(["docker", "inspect", "--format", fmt, cid], log, quiet=True)[0].split("\t")
        if not volume:
            raise DockerError(f"{service} container has no volume at {mount}")
        return cid, image, volume

    def service_container(self, project: str, service: str, log: Log) -> str:
        """Id of a compose service's only container (running or not)."""
        ids = self._run(["docker", "ps", "-a", "-q", "--filter", f"label=com.docker.compose.project={project}",
                         "--filter", f"label=com.docker.compose.service={service}"], log, quiet=True)
        if len(ids) != 1:
            raise DockerError(f"expected one {project} {service} container, found {len(ids)}")
        return ids[0]

    def exec(self, container: str, cmd: list[str], log: Log) -> None:
        self._run(["docker", "exec", container, *cmd], log)

    def restart(self, container: str, log: Log) -> None:
        self._run(["docker", "restart", container], log)

    def stop_container(self, cid: str, log: Log) -> None:
        self._run(["docker", "stop", "--", cid], log)

    def start_container(self, cid: str, log: Log) -> None:
        self._run(["docker", "start", "--", cid], log)

    def registry_gc(self, image: str, volume: str, config: str, log: Log) -> None:
        """Run `registry garbage-collect --delete-untagged` on the registry volume (registry must be stopped)."""
        cmd = ["docker", "run", "--rm", "-v", f"{volume}:/var/lib/registry", "--entrypoint", "registry", image,
               "garbage-collect", "--delete-untagged", config]
        log("$ " + " ".join(cmd))
        out = self._run(cmd, log, quiet=True)  # one line per blob: summarise instead
        log(f"registry garbage-collect: {sum('eligible for deletion' in line for line in out)} blobs deleted")
