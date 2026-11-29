from pathlib import Path

from app.clients import docker_client


def test_build_passes_secrets(monkeypatch):
    seen = []
    monkeypatch.setattr(docker_client.DockerOps, "_run", lambda self, cmd, log, *a, **k: seen.append(cmd) or [])
    docker_client.DockerOps().build(Path("/ctx"), "t:1", print, {"pip_conf": Path("/t/pip_conf")})
    cmd = seen[0]
    assert ["--secret", "id=pip_conf,src=/t/pip_conf"] == cmd[cmd.index("--secret"):cmd.index("--secret") + 2]
    assert "--build-arg" not in cmd
