import hashlib
import json

import httpx2 as httpx
import pytest

from app.clients.registry_client import RegistryClient, RegistryError

MANIFEST = "application/vnd.oci.image.manifest.v1+json"


def sha(b: bytes) -> str:
    return "sha256:" + hashlib.sha256(b).hexdigest()


def make(manifest_status=201, location="/v2/r/blobs/uploads/u1?_state=x"):
    reqs = []

    def handler(req: httpx.Request) -> httpx.Response:
        reqs.append(req)
        if req.method == "POST":
            return httpx.Response(202, headers={"Location": location})
        if "/manifests/" in req.url.path:
            return httpx.Response(manifest_status, text="bad")
        return httpx.Response(201)

    return RegistryClient("http://reg", transport=httpx.MockTransport(handler)), reqs


def test_push_artifact_uploads_blobs_then_manifest():
    c, reqs = make()
    files = {"main": b"BIN", "Pulumi.yaml": b"name: x\n"}
    digest = c.push_artifact("challsmith/scenarios/x", "v1", files, "application/vnd.t.scenario", "application/vnd.t.file")
    posts = [r for r in reqs if r.method == "POST"]
    puts = [r for r in reqs if r.method == "PUT" and "/blobs/" in r.url.path]
    assert len(posts) == len(puts) == 3  # two files + the empty config
    assert all(r.url.path == "/v2/challsmith/scenarios/x/blobs/uploads/" for r in posts)
    assert sorted(r.url.params["digest"] for r in puts) == sorted(sha(b) for b in [b"BIN", b"name: x\n", b"{}"])
    assert all(r.url.params["_state"] == "x" for r in puts)
    assert {r.url.params["digest"]: r.content for r in puts}[sha(b"BIN")] == b"BIN"
    m = reqs[-1]
    assert m.method == "PUT" and m.url.path == "/v2/challsmith/scenarios/x/manifests/v1"
    assert m.headers["content-type"] == MANIFEST
    body = json.loads(m.content)
    assert body["mediaType"] == MANIFEST and body["artifactType"] == "application/vnd.t.scenario"
    assert body["config"] == {"mediaType": "application/vnd.oci.empty.v1+json", "digest": sha(b"{}"), "size": 2, "data": "e30="}
    assert body["layers"] == [
        {"mediaType": "application/vnd.t.file", "digest": sha(b"name: x\n"), "size": 8,
         "annotations": {"org.opencontainers.image.title": "Pulumi.yaml"}},
        {"mediaType": "application/vnd.t.file", "digest": sha(b"BIN"), "size": 3,
         "annotations": {"org.opencontainers.image.title": "main"}},
    ]
    assert digest == sha(m.content)


def test_push_artifact_handles_absolute_location():
    c, reqs = make(location="http://reg/v2/r/blobs/uploads/u2")
    c.push_artifact("r", "v1", {"main": b"B"}, "a", "f")
    put = [r for r in reqs if r.method == "PUT" and "/blobs/" in r.url.path][0]
    assert put.url.path == "/v2/r/blobs/uploads/u2" and put.url.params["digest"].startswith("sha256:")


def test_push_artifact_raises_on_registry_error():
    c, _ = make(manifest_status=400)
    with pytest.raises(RegistryError) as e:
        c.push_artifact("r", "v1", {"main": b"SECRET-CONTENT"}, "a", "f")
    assert "SECRET-CONTENT" not in str(e.value)
