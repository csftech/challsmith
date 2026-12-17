import dataclasses

import httpx2 as httpx
import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.api import deps
from app.clients.docker_client import DockerError
from app.clients.registry_client import RegistryError
from app.core.db import get_engine
from app.main import app
from app.repositories import setting_repository
from app.services import challenge_service, cleanup_service, publish_service, scenario_service
from app.services.errors import Conflict
from test_auth import admin_env, bearer, login  # noqa: F401  (fixture reused)

YAML = "name: {}\nruntime:\n  name: go\n  options:\n    binary: ./main\n"


class FakeDocker:
    def __init__(self, fail_build=False, no_cm=False):
        self.calls, self.fail_build, self.no_cm, self.build_args = [], fail_build, no_cm, None

    def build_output(self, context_dir, dest, log, secrets=None, proxy_env=None):
        if self.fail_build:
            raise DockerError("go: boom")
        self.build_args = (str(context_dir), sorted(secrets), proxy_env, {k: p.read_text() for k, p in secrets.items()})
        for n in scenario_service.NAMES:
            (dest / n).mkdir(parents=True)
            (dest / n / "main").write_bytes(b"bin-" + n.encode())
        self.calls.append("build")

    def service_container(self, project, service, log):
        if self.no_cm:
            raise DockerError("expected one challsmith chall-manager container, found 0")
        self.calls.append(("find", project, service))
        return "cm1"

    def exec(self, container, cmd, log):
        self.calls.append(("exec", container, cmd))

    def restart(self, container, log):
        self.calls.append(("restart", container))


class FakeRegistry:
    def __init__(self, fail_on=None, digests=None):
        self.pushed, self.fail_on, self.digests = [], fail_on, digests or {}

    def push_artifact(self, repo, tag, files, artifact_type, file_type):
        if repo.endswith(self.fail_on or "\0"):
            raise RegistryError("push refused")
        self.pushed.append((repo, tag, files, artifact_type, file_type))
        return "sha256:" + repo.rsplit("/", 1)[1]

    def digest(self, repo, tag):
        return self.digests.get(repo)

    closed = False

    def close(self):
        self.closed = True


@pytest.fixture
def settings(monkeypatch, proxy_files):
    s = scenario_service.get_settings()
    s = proxy_files(dataclasses.replace(s, scenarios_dir="/app/scenarios"), upstream_http_proxy="http://proxy:3128")
    s = dataclasses.replace(s, nexus_env={"NEXUS_GOPROXY": "http://nexus/go", "NEXUS_GOSUMDB": "off", "NEXUS_PYPI_URL": "http://nexus/pypi"})
    monkeypatch.setattr(scenario_service, "get_settings", lambda: s)
    return s


def test_rebuild_pushes_both_then_restarts(db, settings):
    docker, registry, lines = FakeDocker(), FakeRegistry(), []
    out = scenario_service.rebuild(db, docker, registry, lines.append)
    assert out == {"single": "sha256:single", "multi": "sha256:multi"}
    assert [(r, t, a, f) for r, t, _, a, f in registry.pushed] == [
        (f"challsmith/scenarios/{n}", "v1", "application/vnd.ctfer-io.scenario", "application/vnd.ctfer-io.file")
        for n in ("single", "multi")]
    for (_, _, files, _, _), n in zip(registry.pushed, ("single", "multi")):
        assert files == {"main": b"bin-" + n.encode(), "Pulumi.yaml": YAML.format(n).encode()}
    assert docker.calls == ["build", ("find", "challsmith", "chall-manager"),
                            ("exec", "cm1", ["rm", "-rf", "/root/.cache/chall-manager/oci"]), ("restart", "cm1")]
    assert docker.build_args == ("/app/scenarios", ["goproxy", "gosumdb"], settings.proxy_env,
                                 {"goproxy": "http://nexus/go", "gosumdb": "off"})
    assert setting_repository.get(db, cleanup_service.MARK) is None


def test_rebuild_failure_pushes_nothing(db, settings):
    docker, registry = FakeDocker(fail_build=True), FakeRegistry()
    with pytest.raises(DockerError, match="boom"):
        scenario_service.rebuild(db, docker, registry, lambda _: None)
    assert not registry.pushed and not docker.calls
    assert setting_repository.get(db, cleanup_service.MARK) is None


def test_second_push_failure_skips_restart(db, settings):
    docker, registry = FakeDocker(), FakeRegistry(fail_on="multi")
    with pytest.raises(RegistryError):
        scenario_service.rebuild(db, docker, registry, lambda _: None)
    assert len(registry.pushed) == 1 and docker.calls == ["build"]


def test_missing_chall_manager_is_an_error(db, settings):
    docker, registry = FakeDocker(no_cm=True), FakeRegistry()
    with pytest.raises(DockerError, match="chall-manager"):
        scenario_service.rebuild(db, docker, registry, lambda _: None)
    assert len(registry.pushed) == 2


def test_status_reports_digests():
    reg = FakeRegistry(digests={"challsmith/scenarios/single": "sha256:a"})
    assert scenario_service.status(reg) == {"single": "sha256:a", "multi": None}


@pytest.fixture(autouse=True)
def fresh_state(monkeypatch):
    monkeypatch.setattr(scenario_service, "_state", {"status": "idle", "log": ""})


@pytest.fixture
def api(client, db, settings):
    client.headers.update(bearer(login(client).json()["token"]))
    client.registry = FakeRegistry()
    app.dependency_overrides[deps.get_docker_ops] = lambda: FakeDocker()
    app.dependency_overrides[deps.get_registry_client] = lambda: FakeRegistry()
    app.dependency_overrides[deps.get_registry_factory] = lambda: lambda: client.registry
    yield client
    app.dependency_overrides.clear()


def get_state(api):
    return api.get("/scenarios/rebuild").json()


def test_status_is_idle_before_any_rebuild(api):
    assert get_state(api) == {"status": "idle", "log": ""}


def test_routes(api):
    r = api.post("/scenarios/rebuild")
    assert r.status_code == 202 and r.json() == {"status": "running", "log": ""}
    s = get_state(api)
    assert s["status"] == "succeeded" and "pushed challsmith/scenarios/single:v1" in s["log"]
    assert api.get("/scenarios").json() == {"single": None, "multi": None}


def test_build_failure_ends_the_run_failed(api, db):
    app.dependency_overrides[deps.get_docker_ops] = lambda: FakeDocker(fail_build=True)
    assert api.post("/scenarios/rebuild").status_code == 202
    s = get_state(api)
    assert s["status"] == "failed" and s["log"].splitlines()[-1] == "FAILED: go: boom"
    db.expire_all()
    assert not cleanup_service.cleanup_running(db)


def test_registry_transport_error_ends_the_run_failed(api):
    class Down(FakeRegistry):
        def push_artifact(self, *a):
            raise httpx.ConnectError("registry down")

    api.registry = Down()
    api.post("/scenarios/rebuild")
    s = get_state(api)
    assert s["status"] == "failed" and "registry down" in s["log"]


def test_os_error_ends_the_run_failed(api):
    class NoOutput(FakeDocker):
        def build_output(self, *a, **k):
            raise FileNotFoundError("out/single/main")

    app.dependency_overrides[deps.get_docker_ops] = lambda: NoOutput()
    api.post("/scenarios/rebuild")
    s = get_state(api)
    assert s["status"] == "failed" and "out/single/main" in s["log"]


def test_unexpected_error_ends_the_run_failed(api, db):
    class Buggy(FakeDocker):
        def build_output(self, *a, **k):
            raise RuntimeError("bug")

    app.dependency_overrides[deps.get_docker_ops] = lambda: Buggy()
    api.post("/scenarios/rebuild")
    s = get_state(api)
    assert s["status"] == "failed" and "FAILED: bug" in s["log"]
    db.expire_all()
    assert not cleanup_service.cleanup_running(db)


def test_gate_released_after_success(api, db):
    api.post("/scenarios/rebuild")
    db.expire_all()
    assert cleanup_service.cleanup_running(db) is False


def test_rebuild_refused_while_rebuilding(api, db):
    cleanup_service.begin(db)
    r = api.post("/scenarios/rebuild")
    assert r.status_code == 409 and r.json()["code"] == "cleanup_running"


def test_a_new_run_in_the_gate_window_is_not_overwritten(api, db, monkeypatch):
    real_end = cleanup_service.end

    def end_then_restart(d):
        real_end(d)
        with Session(get_engine()) as other:
            scenario_service.start(other)  # a second POST landing right after the gate is released

    monkeypatch.setattr(cleanup_service, "end", end_then_restart)
    api.post("/scenarios/rebuild")
    assert scenario_service.current() == {"status": "running", "log": ""}
    real_end(db)


def test_log_is_visible_while_running(api):
    seen = {}

    class Watching(FakeDocker):
        def build_output(self, *a, **k):
            a[2]("step 1")
            seen["state"] = scenario_service.current()
            with Session(get_engine()) as other:
                with pytest.raises(Conflict) as refused:
                    scenario_service.start(other)
            seen["code"] = refused.value.code
            seen["after"] = scenario_service.current()
            super().build_output(*a, **k)

    app.dependency_overrides[deps.get_docker_ops] = lambda: Watching()
    api.post("/scenarios/rebuild")
    assert seen["state"]["status"] == "running" and "step 1\n" in seen["state"]["log"]
    assert seen["code"] == "cleanup_running" and seen["after"] == seen["state"]
    assert get_state(api)["status"] == "succeeded"


def test_background_closes_its_registry_client(api):
    api.post("/scenarios/rebuild")
    assert api.registry.closed is True


def test_rebuild_refused_while_publishing(api, db):
    challenge_service.create_challenge(db, "c1", "php", "C")
    publish_service.start_run(db, "c1")
    r = api.post("/scenarios/rebuild")
    assert r.status_code == 409 and r.json()["code"] == "publish_running"


def test_publish_refused_while_rebuilding(db):
    challenge_service.create_challenge(db, "c1", "php", "C")
    cleanup_service.begin(db)
    with pytest.raises(Conflict, match="scenario rebuild"):
        publish_service.start_run(db, "c1")


def test_startup_clears_a_stale_rebuild_mark(db):
    cleanup_service.begin(db)
    with TestClient(app):
        pass
    db.expire_all()
    assert not cleanup_service.cleanup_running(db)
