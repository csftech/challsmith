from pathlib import Path

from app.clients import docker_client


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
    assert seen[1] is None  # push is the daemon's: no proxy for other commands
