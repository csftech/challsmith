import tempfile
import threading
from collections.abc import Callable
from pathlib import Path

from sqlalchemy.orm import Session

from app.clients.registry_client import RegistryClient
from app.core.config import get_settings
from app.services import cleanup_service
from app.utils import nexus_util

NAMES = ("single", "multi")
TAG = "v1"
REPO = "challsmith/scenarios"
ARTIFACT_TYPE = "application/vnd.ctfer-io.scenario"
FILE_TYPE = "application/vnd.ctfer-io.file"
BUILD_SECRETS = ("goproxy", "gosumdb")
CLEAR_CACHE = ["rm", "-rf", "/root/.cache/chall-manager/oci"]
# in memory is enough: one worker, and a restart clears the cleanup gate (and so the run) too
_state = {"status": "idle", "log": ""}
_lock = threading.Lock()
_runs = 0  # bumped per start(); a run only writes its final status while it is still the latest


def status(registry) -> dict[str, str | None]:
    return {n: registry.digest(f"{REPO}/{n}", TAG) for n in NAMES}


def _pulumi_yaml(name: str) -> bytes:
    return f"name: {name}\nruntime:\n  name: go\n  options:\n    binary: ./main\n".encode()


def _build_and_push(docker, registry, log) -> dict:
    s = get_settings()
    with tempfile.TemporaryDirectory() as tmp:
        paths = nexus_util.write_secrets(Path(tmp, "secrets"), s.nexus_env, None)
        out = Path(tmp, "out")
        docker.build_output(Path(s.scenarios_dir), out, log, {k: paths[k] for k in BUILD_SECRETS}, s.proxy_env)
        digests = {}
        for name in NAMES:
            files = {"main": (out / name / "main").read_bytes(), "Pulumi.yaml": _pulumi_yaml(name)}
            digests[name] = registry.push_artifact(f"{REPO}/{name}", TAG, files, ARTIFACT_TYPE, FILE_TYPE)
            log(f"pushed {REPO}/{name}:{TAG} {digests[name]}")
    cm = docker.service_container("challsmith", "chall-manager", log)
    docker.exec(cm, CLEAR_CACHE, log)
    docker.restart(cm, log)
    return digests


def rebuild(db: Session, docker, registry, log) -> dict:
    """Build both scenarios, push them over their v1 tag, then make chall-manager forget its cached copies.
    Refused while a publish or a cleanup runs; those are refused meanwhile."""
    cleanup_service.begin(db)
    try:
        return _build_and_push(docker, registry, log)
    finally:
        cleanup_service.end(db)


def start(db: Session) -> None:
    """Take the gate and mark the rebuild running; run() does the work and releases the gate."""
    cleanup_service.begin(db)
    global _runs
    with _lock:
        _runs += 1
        _state.update(status="running", log="")


def _log(line: str) -> None:
    with _lock:
        _state["log"] += line + "\n"


def run(db_factory: Callable[[], Session], docker, registry_factory: Callable[[], RegistryClient]) -> None:
    outcome = "failed"
    mine = _runs
    try:
        registry = registry_factory()
        try:
            _build_and_push(docker, registry, _log)
            outcome = "succeeded"
        finally:
            registry.close()
    except Exception as e:
        _log(f"FAILED: {e}")
    finally:
        try:
            with db_factory() as db:
                cleanup_service.end(db)
        finally:
            with _lock:
                if _runs == mine:
                    _state["status"] = outcome


def current() -> dict:
    with _lock:
        return dict(_state)
