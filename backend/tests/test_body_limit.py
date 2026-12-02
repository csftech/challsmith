from test_auth import admin_env  # noqa: F401  (fixture reused)
from test_challenges import api, folder_svc, make, zipped  # noqa: F401  (api is a fixture)

MIB = 1024 * 1024


def test_json_over_limit_is_413_before_auth(client):
    r = client.post("/challenges/c1/files-delete", content=b"x" * (MIB + 1), headers={"content-type": "application/json"})
    assert r.status_code == 413 and r.json()["code"] == "body_too_large"


def test_json_within_limit_passes(api):
    make(api)
    meta = api.get("/challenges/c1").json()["meta"]
    assert api.put("/challenges/c1", json=meta).status_code == 200


def test_chunked_over_limit_is_413(client):
    def chunks():
        for _ in range(3):
            yield b"x" * (MIB // 2 + 1)

    r = client.post("/challenges/c1/files-delete", content=chunks(), headers={"content-type": "application/json"})
    assert r.status_code == 413 and r.json()["code"] == "body_too_large"


def test_large_body_routes_are_exempt(api):
    make(api)
    svc = folder_svc(api)
    assert api.put(f"/challenges/c1/files/services/{svc}/big.bin", content=b"x" * (2 * MIB)).status_code == 200
    z = zipped({"big.bin": b"y" * (2 * MIB)})
    r = api.post("/challenges/c1/upload", params={"dir": f"services/{svc}"}, files={"file": ("a.zip", z)})
    assert r.status_code != 413
