from pathlib import Path

import pytest

from app.clients import docker_client


@pytest.mark.parametrize("raw, expected", [
    ("null", False), ('{"Test":["NONE"]}', False), ('{"Test":[]}', False),
    ('{"Test":["CMD","healthcheck.sh","--connect"],"Interval":30000000000}', True),
    ('{"Test":["CMD-SHELL","curl -f localhost"]}', True),
])
def test_healthcheck_enabled(raw, expected):
    assert docker_client.healthcheck_enabled(raw) is expected


def test_build_passes_secrets(monkeypatch):
    seen = []
    monkeypatch.setattr(docker_client.DockerOps, "_run", lambda self, cmd, log, *a, **k: seen.append(cmd) or [])
    docker_client.DockerOps().build(Path("/ctx"), "t:1", print, {"pip_conf": Path("/t/pip_conf")})
    cmd = seen[0]
    assert ["--secret", "id=pip_conf,src=/t/pip_conf"] == cmd[cmd.index("--secret"):cmd.index("--secret") + 2]
    assert "--build-arg" not in cmd


def test_build_gives_proxy_to_the_cli_only(monkeypatch):
    seen = []

    class P:
        def __init__(self, cmd, **kw):
            seen.append(kw.get("env"))
            self.stdout, self.returncode = iter(()), 0

        def wait(self):
            return 0

    monkeypatch.setattr(docker_client.subprocess, "Popen", P)
    monkeypatch.setenv("PATH", "/bin")
    proxy = {"https_proxy": "http://p:3128", "no_proxy": "n"}
    docker_client.DockerOps().build(Path("/ctx"), "t:1", print, None, proxy)
    docker_client.DockerOps().push("t:1", print)
    assert seen[0]["https_proxy"] == "http://p:3128" and seen[0]["PATH"] == "/bin"
    assert seen[0]["BUILDX_GIT_INFO"] == "0" and seen[0]["BUILDX_GIT_LABELS"] == "0"
    assert seen[1] is None  # push is the daemon's: no proxy for other commands


def test_build_output_passes_dest_secrets_and_proxy(monkeypatch):
    seen = []
    monkeypatch.setattr(docker_client.DockerOps, "_run", lambda self, cmd, log, *a, **k: seen.append((cmd, k)) or [])
    proxy = {"https_proxy": "http://p:3128"}
    docker_client.DockerOps().build_output(Path("/ctx"), Path("/out"), print, {"goproxy": Path("/t/goproxy")}, proxy)
    cmd, kw = seen[0]
    assert cmd[:4] == ["docker", "build", "--progress=plain", "--output"] and cmd[4] == "type=local,dest=/out"
    assert ["--secret", "id=goproxy,src=/t/goproxy"] == cmd[cmd.index("--secret"):cmd.index("--secret") + 2]
    assert cmd[-1] == "/ctx" and kw["env"] == {**proxy, "BUILDX_GIT_INFO": "0", "BUILDX_GIT_LABELS": "0"}


def test_service_container_finds_the_only_one(monkeypatch):
    seen = []
    monkeypatch.setattr(docker_client.DockerOps, "_run", lambda self, cmd, log, *a, **k: seen.append(cmd) or ["abc"])
    assert docker_client.DockerOps().service_container("p", "s", print) == "abc"
    assert "label=com.docker.compose.project=p" in seen[0] and "label=com.docker.compose.service=s" in seen[0]


def test_service_container_missing_raises(monkeypatch):
    monkeypatch.setattr(docker_client.DockerOps, "_run", lambda self, cmd, log, *a, **k: [])
    with pytest.raises(docker_client.DockerError, match="expected one p s container, found 0"):
        docker_client.DockerOps().service_container("p", "s", print)


def test_exec_and_restart(monkeypatch):
    seen = []
    monkeypatch.setattr(docker_client.DockerOps, "_run", lambda self, cmd, log, *a, **k: seen.append(cmd) or [])
    docker_client.DockerOps().exec("c1", ["rm", "-rf", "/x"], print)
    docker_client.DockerOps().restart("c1", print)
    assert seen == [["docker", "exec", "c1", "rm", "-rf", "/x"], ["docker", "restart", "c1"]]


def test_remove_volumes_matches_the_name_prefix(monkeypatch):
    seen = []
    monkeypatch.setattr(docker_client.DockerOps, "_run", lambda self, cmd, log, *a, **k: seen.append(cmd) or ["v1", "v2"])
    assert docker_client.DockerOps().remove_volumes("challenge-", print) == 2
    assert seen == [["docker", "volume", "ls", "-q", "--filter", "name=^challenge-"], ["docker", "volume", "rm", "v1", "v2"]]


def test_builds_never_let_buildx_run_git_in_the_context(monkeypatch):
    seen = []
    monkeypatch.setattr(docker_client.DockerOps, "_run", lambda self, cmd, log, *a, **k: seen.append(k["env"]) or [])
    ops = docker_client.DockerOps()
    ops.build(Path("/ctx"), "t:1", print)
    ops.build_output(Path("/ctx"), Path("/out"), print, None, {})
    assert seen == [{"BUILDX_GIT_INFO": "0", "BUILDX_GIT_LABELS": "0"}] * 2
