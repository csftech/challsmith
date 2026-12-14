import io
import zipfile

import pytest
from sqlalchemy import select

from app.api import deps
from app.main import app
from app.repositories import challenge_repository, setting_repository
from app.schemas.challenge_schema import RESERVED_SLUGS
from app.services import challenge_service, publish_service
from app.models import Challenge
from test_auth import admin_env, bearer, login  # noqa: F401  (fixture reused)

BIG = 20 * 1024 * 1024 + 1


@pytest.fixture
def api(client, db):
    client.headers.update(bearer(login(client).json()["token"]))
    return client


def make(api, slug="c1", template="php"):
    return api.post("/challenges", json={"slug": slug, "template": template, "name": "C One"})


def folder_svc(api, slug="c1"):
    return next(s["name"] for s in api.get(f"/challenges/{slug}").json()["meta"]["services"] if not s.get("image"))


def zipped(members: dict[str, bytes]) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        for n, b in members.items():
            z.writestr(n, b)
    return buf.getvalue()


def test_create_list_get(api):
    assert make(api).status_code == 200
    rows = api.get("/challenges").json()["items"]
    assert len(rows) == 1
    r = rows[0]
    assert (r["slug"], r["name"], r["publish"], r["sync"]) == ("c1", "C One", "draft", "never")
    assert r["category"] and r["scenario"] and r["updated_at"]
    d = api.get("/challenges/c1").json()
    assert d["meta"]["slug"] == "c1" and d["status"] == {"publish": "draft", "sync": "never"}
    assert any(f["path"].startswith("services/") and f["size"] > 0 for f in d["files"])
    assert api.get("/challenges/nope").status_code == 404


def test_create_errors(api):
    assert make(api).status_code == 200
    assert make(api).status_code == 409
    assert make(api, "c2", "nope").status_code == 400
    assert make(api, "c3", "..").status_code == 400
    assert make(api, "BAD SLUG").status_code == 422


def test_file_edit_roundtrip_bumps_updated_at(api):
    make(api)
    svc = folder_svc(api)
    before = api.get("/challenges").json()["items"][0]["updated_at"]
    path = f"services/{svc}/Dockerfile"
    assert api.put(f"/challenges/c1/files/{path}", content=b"FROM x\r\n\0bin").status_code == 200
    assert api.get(f"/challenges/c1/files/{path}").content == b"FROM x\r\n\0bin"
    assert api.get("/challenges").json()["items"][0]["updated_at"] > before
    assert api.put(f"/challenges/c1/files/services/{svc}/new/n.txt", content=b"n").status_code == 200


def test_file_delete(api):
    make(api)
    path = f"services/{folder_svc(api)}/Dockerfile"
    before = api.get("/challenges").json()["items"][0]["updated_at"]
    assert api.delete(f"/challenges/c1/files/{path}").status_code == 200
    assert api.get("/challenges").json()["items"][0]["updated_at"] > before
    assert api.get(f"/challenges/c1/files/{path}").status_code == 404
    assert api.delete(f"/challenges/c1/files/{path}").status_code == 404


@pytest.mark.parametrize("path", ["..%2Fx", "services%2F..%2F..%2Fx", "challenge.yml", "services/nope/x", "services/SVC", "services/SVC/", "shared", "shared/", "shared%2F..%2Fchallenge.yml", "other/x"])
def test_put_file_bad_path(api, path):
    make(api)
    path = path.replace("SVC", folder_svc(api))
    assert api.put(f"/challenges/c1/files/{path}", content=b"x").status_code == 400


def test_put_file_to_image_service_rejected(api):
    make(api)
    meta = api.get("/challenges/c1").json()["meta"]
    assert api.put("/challenges/c1", json={**meta, "scenario": "multi", "services": [*meta["services"], {"name": "db", "image": "mariadb:lts"}]}).status_code == 200
    assert api.put("/challenges/c1/files/services/db/x", content=b"x").status_code == 400


def test_put_file_too_big(api):
    make(api)
    r = api.put(f"/challenges/c1/files/services/{folder_svc(api)}/big", content=b"a" * BIG)
    assert r.status_code == 413


def test_put_meta(api):
    make(api)
    meta = api.get("/challenges/c1").json()["meta"]
    assert api.put("/challenges/c1", json={**meta, "value": 250}).status_code == 200
    assert api.get("/challenges/c1").json()["meta"]["value"] == 250
    r = api.put("/challenges/c1", json={**meta, "value": -1})
    assert r.status_code == 422 and r.json()["detail"]
    assert api.put("/challenges/nope", json=meta).status_code == 404


def test_upload_zip(api):
    make(api)
    svc = folder_svc(api)
    z = zipped({"a/b.txt": b"hi", "top.txt": b"t"})
    r = api.post(f"/challenges/c1/upload?dir=services/{svc}/sub", files={"file": ("x.zip", z)})
    assert r.status_code == 200
    assert api.get(f"/challenges/c1/files/services/{svc}/sub/a/b.txt").content == b"hi"
    assert api.get(f"/challenges/c1/files/services/{svc}/sub/top.txt").content == b"t"


def test_upload_single_file(api):
    make(api)
    svc = folder_svc(api)
    r = api.post(f"/challenges/c1/upload?dir=services/{svc}", files={"file": ("../r.bin", b"data")})
    assert r.status_code == 200
    assert api.get(f"/challenges/c1/files/services/{svc}/r.bin").content == b"data"


def test_upload_rejections_change_nothing(api):
    make(api)
    svc = folder_svc(api)
    before = api.get("/challenges/c1").json()["files"]
    z = zipped({"ok.txt": b"ok", "../evil": b"x"})
    up = f"/challenges/c1/upload?dir=services/{svc}"
    assert api.post(up, files={"file": ("e.zip", z)}).status_code == 400
    assert api.post(up, files={"file": ("bad.zip", b"notzip")}).status_code == 400
    assert api.post("/challenges/c1/upload?dir=services/nope", files={"file": ("a.txt", b"x")}).status_code == 400
    assert api.post("/challenges/c1/upload?dir=..", files={"file": ("a.txt", b"x")}).status_code == 400
    assert api.post("/challenges/c1/upload?dir=shared/..", files={"file": ("a.txt", b"x")}).status_code == 400
    assert api.post(up, files={"file": ("a.bin", b"a" * BIG)}).status_code == 413
    assert api.get("/challenges/c1").json()["files"] == before


def test_shared_folder_files(api):
    make(api)
    assert api.put("/challenges/c1/files/shared/css/a.css", content=b"body{}").status_code == 200
    assert api.get("/challenges/c1/files/shared/css/a.css").content == b"body{}"
    z = zipped({"x/y.txt": b"z"})
    assert api.post("/challenges/c1/upload?dir=shared/app", files={"file": ("x.zip", z)}).status_code == 200
    assert api.get("/challenges/c1/files/shared/app/x/y.txt").content == b"z"
    assert api.post("/challenges/c1/upload?dir=shared", files={"file": ("r.bin", b"d")}).status_code == 200
    assert api.get("/challenges/c1/files/shared/r.bin").content == b"d"
    meta = api.get("/challenges/c1").json()["meta"]
    assert api.put("/challenges/c1", json={**meta, "value": 251}).status_code == 200
    assert "shared/css/a.css" in {f["path"] for f in api.get("/challenges/c1").json()["files"]}
    assert api.delete("/challenges/c1/files/shared/css/a.css").status_code == 200
    assert "shared/css/a.css" not in {f["path"] for f in api.get("/challenges/c1").json()["files"]}


def test_put_meta_rejects_shared_image_service(api):
    make(api)
    meta = api.get("/challenges/c1").json()["meta"]
    svcs = [{**s, "image": "php:8.6-cli-alpine", "shared": True} if s["name"] == folder_svc(api) else s for s in meta["services"]]
    assert api.put("/challenges/c1", json={**meta, "services": svcs}).status_code == 422


def test_status_published_then_modified(api, db):
    make(api)
    ch, _, _ = challenge_service.load_challenge(db, "c1")
    ch.ctfd_id, ch.published_hash = 1, challenge_service.current_hash(db, ch)
    db.commit()
    assert api.get("/challenges/c1").json()["status"]["publish"] == "published"
    api.put(f"/challenges/c1/files/services/{folder_svc(api)}/Dockerfile", content=b"changed")
    assert api.get("/challenges/c1").json()["status"]["publish"] == "modified"
    ch.sync_hash = "x"
    db.commit()
    assert api.get("/challenges").json()["items"][0]["sync"] == "modified"


class FakeCtfd:
    def __init__(self, additional=(), fail=False):
        self.additional, self.fail = list(additional), fail

    def list_iac_additional(self):
        if self.fail:
            raise RuntimeError("ctfd down")
        return self.additional


def test_delete_challenge(api, db):
    from test_image_cleanup import FakeDocker, FakeRegistry

    local = "localhost:5000/challsmith/"
    docker = FakeDocker([("a", local + "c1-app:1", 1), ("b", local + "c1-app-x:1", 1)])
    registry = FakeRegistry([("challsmith/c1-app", "1", "d1"), ("challsmith/c1-app-x", "1", "d2")])
    app.dependency_overrides[deps.get_docker_ops] = lambda: docker
    app.dependency_overrides[deps.get_registry_client] = lambda: registry
    app.dependency_overrides[deps.get_ctfd_client] = lambda: FakeCtfd()
    make(api)
    try:
        assert api.delete("/challenges/c1").status_code == 200
    finally:
        app.dependency_overrides.clear()
    assert docker.calls == [("rm", local + "c1-app:1")] and registry.deleted == [("challsmith/c1-app", "d1")]
    assert api.get("/challenges/c1").status_code == 404
    assert db.scalars(select(Challenge)).all() == []
    assert api.delete("/challenges/c1").status_code == 404


def _setup_multi(api):
    make(api, "m1", "nginx-php-db")
    return api.get("/challenges/m1").json()


def _state(api):
    d = api.get("/challenges/m1").json()
    return d["meta"], d["files"]


def test_put_meta_orphans(api):
    d = _setup_multi(api)
    meta = d["meta"]
    folder = [s["name"] for s in meta["services"] if not s.get("image") and not s["entry"]]
    assert folder
    gone = "db"  # php is the mount source of web, so removing it fails validation instead
    assert gone in folder
    gone_paths = sorted(f["path"] for f in d["files"] if f["path"].startswith(f"services/{gone}/"))
    # remove a service
    m2 = {**meta, "services": [s for s in meta["services"] if s["name"] != gone]}
    r = api.put("/challenges/m1", json=m2)
    assert r.status_code == 409 and r.json()["detail"] == {"orphans": gone_paths}
    assert _state(api) == (meta, d["files"])
    # rename -> 409
    m3 = {**meta, "services": [{**s, "name": "zz"} if s["name"] == gone else s for s in meta["services"]]}
    assert api.put("/challenges/m1", json=m3).status_code == 409
    # folder -> image -> 409
    m4 = {**meta, "services": [{**s, "image": "nginx:1.30-alpine", "shared": False} if s["name"] == gone else s for s in meta["services"]]}
    assert api.put("/challenges/m1", json=m4).status_code == 409
    # no orphans -> 200
    assert api.put("/challenges/m1", json={**meta, "value": 7}).status_code == 200
    # prune
    r = api.put("/challenges/m1?prune=true", json=m2)
    assert r.status_code == 200
    m, files = _state(api)
    assert m == api.get("/challenges/m1").json()["meta"] and m["services"] == m2["services"]
    paths = {f["path"] for f in files}
    assert not paths & set(gone_paths)
    assert {f["path"] for f in d["files"]} - set(gone_paths) == paths


def _put(api, cur, **over):
    meta = api.get(f"/challenges/{cur}").json()["meta"]
    return api.put(f"/challenges/{cur}", json={**meta, **over})


def test_rename_moves_everything(api, db):
    make(api)
    files = api.get("/challenges/c1").json()["files"]
    ch, _, _ = challenge_service.load_challenge(db, "c1")
    ch.ctfd_id, ch.sync_hash = 7, "h"
    db.commit()
    assert _put(api, "c1", slug="c2").status_code == 200
    assert api.get("/challenges/c1").status_code == 404
    d = api.get("/challenges/c2").json()
    assert d["files"] == files and d["meta"]["slug"] == "c2"
    ch = db.scalars(select(Challenge)).one()
    assert (ch.slug, ch.ctfd_id, ch.sync_hash) == ("c2", 7, "h")
    assert challenge_service.pending_git_removals(db) == ["c1"]


def test_rename_to_existing_is_409(api):
    make(api)
    make(api, "c2")
    r = _put(api, "c1", slug="c2")
    assert r.status_code == 409 and r.json()["code"] == "slug_exists"


def test_rename_to_reserved_is_400(api):
    make(api)
    r = _put(api, "c1", slug=next(iter(RESERVED_SLUGS)))
    assert r.status_code == 400 and r.json()["code"] == "slug_reserved"


def test_rename_during_publish_is_409(api, db):
    make(api)
    publish_service.start_run(db, "c1")
    r = _put(api, "c1", slug="c2")
    assert r.status_code == 409 and r.json()["code"] == "publish_running"
    assert api.get("/challenges/c1").status_code == 200


def test_rename_with_category_change(api, db):
    make(api)
    make(api, "c2")
    assert _put(api, "c2", category="other").status_code == 200
    assert _put(api, "c1", slug="c3", category="other").status_code == 200
    rows = {c.slug: c for c in db.scalars(select(Challenge))}
    assert set(rows) == {"c2", "c3"} and rows["c3"].meta["category"] == "other"
    assert rows["c3"].position > rows["c2"].position


def test_delete_marks_git_removal(api, db):
    from test_image_cleanup import FakeDocker, FakeRegistry

    app.dependency_overrides[deps.get_docker_ops] = lambda: FakeDocker([])
    app.dependency_overrides[deps.get_registry_client] = lambda: FakeRegistry([])
    make(api)
    try:
        assert api.delete("/challenges/c1").status_code == 200
    finally:
        app.dependency_overrides.clear()
    assert challenge_service.pending_git_removals(db) == ["c1"]


def test_git_removals_are_unique_and_clearable(db):
    for s in ("c1", "c1", "c2"):
        challenge_service.mark_git_removal(db, s)
    db.commit()
    assert challenge_service.pending_git_removals(db) == ["c1", "c2"]
    challenge_service.clear_git_removals(db, ["c1"])
    db.commit()
    assert challenge_service.pending_git_removals(db) == ["c2"]
    challenge_service.clear_git_removals(db, ["c2"])
    db.commit()
    assert challenge_service.pending_git_removals(db) == []
    assert setting_repository.get(db, challenge_service.GIT_REMOVALS_KEY) is None


def _delete_after_rename(api, ctfd):
    from test_image_cleanup import FakeDocker, FakeRegistry

    registry = FakeRegistry([("challsmith/c1-app", "x", "d1")])
    app.dependency_overrides[deps.get_docker_ops] = lambda: FakeDocker([])
    app.dependency_overrides[deps.get_registry_client] = lambda: registry
    app.dependency_overrides[deps.get_ctfd_client] = lambda: ctfd
    make(api)
    try:
        assert _put(api, "c1", slug="c2").status_code == 200
        make(api)  # a new c1 owns the old repo name again
        assert api.delete("/challenges/c1").status_code == 200
    finally:
        app.dependency_overrides.clear()
    return registry


def test_delete_keeps_images_ctfd_still_runs(api):
    ctfd = FakeCtfd([{"image": "localhost:5000/challsmith/c1-app:x"}])
    assert _delete_after_rename(api, ctfd).deleted == []


def test_delete_skips_images_when_ctfd_unreadable(api):
    assert _delete_after_rename(api, FakeCtfd(fail=True)).deleted == []


def test_rename_race_on_flush_is_409(api, monkeypatch):
    make(api)
    make(api, "c2")
    monkeypatch.setattr(challenge_repository, "slug_exists", lambda db, slug: False)
    r = _put(api, "c1", slug="c2")
    assert r.status_code == 409 and r.json()["code"] == "slug_exists"
    assert api.get("/challenges/c1").status_code == 200


def test_queue_read_under_lock_sees_other_sessions_commit(db):
    from sqlalchemy.orm import Session
    from app.core.db import get_engine
    from app.models import Setting

    challenge_service.mark_git_removal(db, "a")
    db.commit()
    held = db.get(Setting, challenge_service.GIT_REMOVALS_KEY)  # a live reference keeps it in the identity map
    assert held.value == {"slugs": ["a"]}
    with Session(get_engine()) as other:
        challenge_service.mark_git_removal(other, "b")
        other.commit()
    challenge_service.clear_git_removals(db, ["a"])
    db.commit()
    db.expire_all()
    assert challenge_service.pending_git_removals(db) == ["b"]
