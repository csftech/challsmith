import dataclasses
import os
import stat

import pytest

from app.main import app
from app.services import network_service
from test_auth import admin_env, bearer, login  # noqa: F401  (fixture reused)


@pytest.fixture
def api(client, db):
    client.headers.update(bearer(login(client).json()["token"]))
    return client


@pytest.fixture
def net_dir(tmp_path, monkeypatch):
    stub = dataclasses.replace(network_service.get_settings(), network_dir=str(tmp_path))
    monkeypatch.setattr(network_service, "get_settings", lambda: stub)
    return tmp_path


def test_network_defaults(api, net_dir):
    r = api.get("/settings/network")
    assert r.status_code == 200
    assert r.json() == {"listen": "0.0.0.0", "host_ip": None}


def test_network_host_ip(api, net_dir):
    (net_dir / "host-ip").write_text("192.168.56.20\n")
    assert api.get("/settings/network").json()["host_ip"] == "192.168.56.20"

    for content in ("garbage", "127.0.0.1", "0.0.0.0"):
        (net_dir / "host-ip").write_text(content + "\n")
        assert api.get("/settings/network").json()["host_ip"] is None


def test_put_network_normalizes_and_writes(api, net_dir):
    r = api.put("/settings/network", json={"listen": " 127.0.0.1 "})
    assert r.status_code == 200
    assert r.json()["listen"] == "127.0.0.1"
    listen = net_dir / "listen"
    assert listen.read_text() == "127.0.0.1\n"
    assert stat.S_IMODE(os.stat(listen).st_mode) == 0o644
    assert os.listdir(net_dir) == ["listen"]


@pytest.mark.parametrize("bad", ["::", "::ffff:10.0.0.1", "010.0.0.1", "256.0.0.1", "", "0.0.0.0/0", "abc"])
def test_put_network_rejects(api, net_dir, bad):
    r = api.put("/settings/network", json={"listen": bad})
    assert r.status_code == 400
    assert r.json()["code"] == "invalid_listen"
    assert not (net_dir / "listen").exists()


def test_get_shows_hand_edited_listen(api, net_dir):
    (net_dir / "listen").write_text("bogus\n")
    assert api.get("/settings/network").json()["listen"] == "bogus"


def test_network_requires_session(client):
    assert client.get("/settings/network").status_code == 401
