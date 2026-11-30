import dataclasses

import httpx2 as httpx
import pytest
from fastapi.testclient import TestClient

from app.api import deps
from app.clients.docker_client import DockerError
from app.clients.registry_client import RegistryError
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

    def close(self):
        pass


@pytest.fixture
def settings(monkeypatch):
    s = scenario_service.get_settings()
    s = dataclasses.replace(s, scenarios_dir="/app/scenarios", upstream_http_proxy="http://proxy:3128",
                            nexus_env={"NEXUS_GOPROXY": "http://nexus/go", "NEXUS_GOSUMDB": "off", "NEXUS_PYPI_URL": "http://nexus/pypi"})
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


@pytest.fixture
def api(client, db, settings):
    client.headers.update(bearer(login(client).json()["token"]))
    app.dependency_overrides[deps.get_docker_ops] = lambda: FakeDocker()
    app.dependency_overrides[deps.get_registry_client] = lambda: FakeRegistry()
    yield client
    app.dependency_overrides.clear()


def test_routes(api):
    body = api.post("/scenarios/rebuild").json()
    assert body["digests"] == {"single": "sha256:single", "multi": "sha256:multi"}
    assert any("pushed" in line for line in body["log"])
    assert api.get("/scenarios").json() == {"single": None, "multi": None}


def test_route_turns_a_build_failure_into_502(api):
    app.dependency_overrides[deps.get_docker_ops] = lambda: FakeDocker(fail_build=True)
    r = api.post("/scenarios/rebuild")
    assert r.status_code == 502 and r.json()["code"] == "scenario_rebuild_failed" and "go: boom" in r.json()["detail"]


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


def test_route_turns_a_registry_transport_error_into_502(api):
    class Down(FakeRegistry):
        def push_artifact(self, *a):
            raise httpx.ConnectError("registry down")

    app.dependency_overrides[deps.get_registry_client] = lambda: Down()
    r = api.post("/scenarios/rebuild")
    assert r.status_code == 502 and r.json()["code"] == "scenario_rebuild_failed" and "registry down" in r.json()["detail"]


def test_route_turns_an_os_error_into_502(api):
    class NoOutput(FakeDocker):
        def build_output(self, *a, **k):
            raise FileNotFoundError("out/single/main")

    app.dependency_overrides[deps.get_docker_ops] = lambda: NoOutput()
    r = api.post("/scenarios/rebuild")
    assert r.status_code == 502 and r.json()["code"] == "scenario_rebuild_failed" and "out/single/main" in r.json()["detail"]


def test_startup_clears_a_stale_rebuild_mark(db):
    cleanup_service.begin(db)
    with TestClient(app):
        pass
    db.expire_all()
    assert not cleanup_service.cleanup_running(db)
