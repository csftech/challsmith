import dataclasses
import os
import stat

import pytest

from app.services import startup_service
from test_auth import admin_env, bearer, login  # noqa: F401  (fixture reused)


@pytest.fixture
def api(client, db):
    client.headers.update(bearer(login(client).json()["token"]))
    return client


@pytest.fixture
def net_dir(tmp_path, monkeypatch):
    stub = dataclasses.replace(startup_service.get_settings(), network_dir=str(tmp_path))
    monkeypatch.setattr(startup_service, "get_settings", lambda: stub)
    return tmp_path


def test_wait_default(api, net_dir):
    r = api.get("/settings/instance-start")
    assert r.status_code == 200
    assert r.json() == {"wait_seconds": 30}


@pytest.mark.parametrize("seconds", [0, 120])
def test_put_wait_writes_file(api, net_dir, seconds):
    r = api.put("/settings/instance-start", json={"wait_seconds": seconds})
    assert r.status_code == 200
    assert r.json() == {"wait_seconds": seconds}
    path = net_dir / "wait-timeout"
    assert path.read_text() == f"{seconds}\n"
    assert stat.S_IMODE(os.stat(path).st_mode) == 0o644
    assert api.get("/settings/instance-start").json() == {"wait_seconds": seconds}


@pytest.mark.parametrize("bad", [121, -1])
def test_put_wait_rejects_range(api, net_dir, bad):
    r = api.put("/settings/instance-start", json={"wait_seconds": bad})
    assert r.status_code == 400
    assert r.json()["code"] == "invalid_wait_seconds"
    assert not (net_dir / "wait-timeout").exists()


@pytest.mark.parametrize("bad", ["30", 30.5, True])
def test_put_wait_rejects_type(api, net_dir, bad):
    r = api.put("/settings/instance-start", json={"wait_seconds": bad})
    assert r.status_code == 422


@pytest.mark.parametrize("content", ["abc", "999", "-5", "  \n", "", "1.5", "+7"])
def test_get_wait_bad_file(api, net_dir, content):
    (net_dir / "wait-timeout").write_text(content)
    assert api.get("/settings/instance-start").json() == {"wait_seconds": 30}


def test_wait_requires_session(client):
    assert client.get("/settings/instance-start").status_code == 401


def test_get_wait_non_ascii_bytes(api, net_dir):
    (net_dir / "wait-timeout").write_bytes(bytes([0xFF, 0xFE]))
    assert api.get("/settings/instance-start").json() == {"wait_seconds": 30}


def test_get_wait_huge_digit_string(api, net_dir):
    (net_dir / "wait-timeout").write_text("7" * 5000)
    assert api.get("/settings/instance-start").json() == {"wait_seconds": 30}


def test_get_wait_directory(api, net_dir):
    (net_dir / "wait-timeout").mkdir()
    assert api.get("/settings/instance-start").json() == {"wait_seconds": 30}
