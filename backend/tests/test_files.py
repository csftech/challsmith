import io
import tarfile

import pytest
from sqlalchemy.orm import Session

from app.core.db import get_engine
from app.models import Challenge
from app.services import challenge_service
from app.services.errors import BadRequest
from app.utils import archive_util
from test_auth import admin_env  # noqa: F401  (fixture reused)
from test_challenges import api, folder_svc, make, zipped  # noqa: F401


def put(api, path, data=b"x"):
    assert api.put(f"/challenges/c1/files/{path}", content=data).status_code == 200


def get(api, path):
    return api.get(f"/challenges/c1/files/{path}")


def mv(api, items, **kw):
    return api.post("/challenges/c1/files-move", json={"items": [{"src": s, "dst": d} for s, d in items], **kw})


def test_move_file_rename(api):
    make(api)
    p = f"services/{folder_svc(api)}"
    put(api, f"{p}/index.php", b"<?php")
    r = mv(api, [(f"{p}/index.php", f"{p}/home.php")])
    assert r.status_code == 200 and r.json() == {"files": [f"{p}/home.php"]}
    assert get(api, f"{p}/index.php").status_code == 404
    assert get(api, f"{p}/home.php").content == b"<?php"


def test_move_folder_deep(api):
    make(api)
    p = f"services/{folder_svc(api)}"
    z = zipped({"a/b/c.txt": b"1", "a/d.txt": b"2", "top.txt": b"3"})
    assert api.post(f"/challenges/c1/upload?dir={p}/site", files={"file": ("x.zip", z)}).status_code == 200
    r = mv(api, [(f"{p}/site", "shared/web")])
    assert r.status_code == 200
    assert r.json()["files"] == ["shared/web/a/b/c.txt", "shared/web/a/d.txt", "shared/web/top.txt"]
    assert get(api, "shared/web/a/b/c.txt").content == b"1"
    assert get(api, f"{p}/site/top.txt").status_code == 404


def test_move_many_into_folder(api):
    make(api)
    put(api, "shared/a.txt", b"A")
    put(api, "shared/d/b.txt", b"B")
    assert mv(api, [("shared/a.txt", "shared/x/a.txt"), ("shared/d", "shared/x/d")]).status_code == 200
    assert get(api, "shared/x/a.txt").content == b"A"
    assert get(api, "shared/x/d/b.txt").content == b"B"
    assert get(api, "shared/a.txt").status_code == 404


def test_move_chain_and_swap(api):
    make(api)
    put(api, "shared/a", b"A")
    put(api, "shared/b", b"B")
    assert mv(api, [("shared/a", "shared/b"), ("shared/b", "shared/c")]).status_code == 200
    assert (get(api, "shared/b").content, get(api, "shared/c").content) == (b"A", b"B")
    assert get(api, "shared/a").status_code == 404
    put(api, "shared/p", b"P")
    put(api, "shared/q", b"Q")
    assert mv(api, [("shared/p", "shared/q"), ("shared/q", "shared/p")]).status_code == 200
    assert (get(api, "shared/p").content, get(api, "shared/q").content) == (b"Q", b"P")


def test_copy_keeps_source(api):
    make(api)
    put(api, "shared/a.txt", b"A")
    put(api, "shared/d/b.txt", b"B")
    r = mv(api, [("shared/a.txt", "shared/a2.txt"), ("shared/d", "shared/d2")], mode="copy")
    assert r.status_code == 200
    assert get(api, "shared/a.txt").content == b"A" and get(api, "shared/a2.txt").content == b"A"
    assert get(api, "shared/d/b.txt").content == b"B" and get(api, "shared/d2/b.txt").content == b"B"


def test_conflict_lists_all_then_overwrite(api):
    make(api)
    put(api, "shared/s/1", b"S1")
    put(api, "shared/s/2", b"S2")
    put(api, "shared/t/1", b"T1")
    put(api, "shared/t/2", b"T2")
    r = mv(api, [("shared/s", "shared/t")])
    assert r.status_code == 409
    assert r.json()["code"] == "file_conflict"
    assert r.json()["detail"]["conflicts"] == ["shared/t/1", "shared/t/2"]
    assert get(api, "shared/t/1").content == b"T1" and get(api, "shared/s/1").content == b"S1"
    assert mv(api, [("shared/s", "shared/t")], overwrite=True).status_code == 200
    assert get(api, "shared/t/1").content == b"S1" and get(api, "shared/t/2").content == b"S2"


@pytest.mark.parametrize("src,dst", [
    ("shared", "shared/x"), ("services/app", "shared/app"),
    ("shared/d", "shared/d/sub"),
    ("shared/d/f.txt", "shared/d/f.txt"),
    ("shared/f.txt", "shared/d"),
    ("shared/d", "shared/f.txt"),
])
def test_move_invalid(api, src, dst):
    make(api)
    put(api, "shared/d/f.txt")
    put(api, "shared/f.txt")
    before = api.get("/challenges/c1").json()["files"]
    for mode in ("move", "copy"):
        r = mv(api, [(src, dst)], mode=mode)
        assert r.status_code == 400 and r.json()["code"] == "invalid_move"
    assert api.get("/challenges/c1").json()["files"] == before


def test_move_duplicate_targets(api):
    make(api)
    put(api, "shared/a")
    put(api, "shared/b")
    r = mv(api, [("shared/a", "shared/t"), ("shared/b", "shared/t")])
    assert r.status_code == 400 and r.json()["code"] == "invalid_move"


@pytest.mark.parametrize("items", [
    [("shared/d", "shared/x/d"), ("shared/d/f.txt", "shared/x/f.txt")],
    [("shared/d/f.txt", "shared/x/f.txt"), ("shared/d", "shared/x/d")],
    [("shared/d/f.txt", "shared/x/f.txt"), ("shared/d/f.txt", "shared/y/f.txt")],
])
def test_move_rejects_nested_or_repeated_sources(api, items):
    make(api)
    put(api, "shared/d/f.txt")
    before = api.get("/challenges/c1").json()["files"]
    for mode in ("move", "copy"):
        r = mv(api, items, mode=mode)
        assert r.status_code == 400 and r.json()["code"] == "invalid_move"
    assert api.get("/challenges/c1").json()["files"] == before


@pytest.mark.parametrize("dst", ["challenge.yml", "shared/../x", "services/nope/x", "other/x", "services/db/x"])
def test_move_bad_target(api, dst):
    make(api)
    meta = api.get("/challenges/c1").json()["meta"]
    svcs = [*meta["services"], {"name": "db", "image": "mariadb:lts"}]
    assert api.put("/challenges/c1", json={**meta, "scenario": "multi", "services": svcs}).status_code == 200
    put(api, "shared/a")
    before = api.get("/challenges/c1").json()["files"]
    r = mv(api, [("shared/a", dst)])
    assert r.status_code == 400 and r.json()["code"] == "invalid_path"
    assert api.get("/challenges/c1").json()["files"] == before


def test_move_missing_source(api):
    make(api)
    put(api, "shared/a")
    before = api.get("/challenges/c1").json()["files"]
    r = mv(api, [("shared/a", "shared/b"), ("shared/nope", "shared/c")])
    assert r.status_code == 404 and r.json()["code"] == "file_not_found", r.text
    assert api.get("/challenges/c1").json()["files"] == before


def test_move_rejects_stale_copy_field(api):
    make(api)
    put(api, "shared/a")
    before = api.get("/challenges/c1").json()["files"]
    r = api.post("/challenges/c1/files-move", json={"items": [{"src": "shared/a", "dst": "shared/b"}], "copy": True})
    assert r.status_code == 422
    assert api.get("/challenges/c1").json()["files"] == before


def rm(api, paths):
    return api.post("/challenges/c1/files-delete", json={"paths": paths})


def zip_of(r):
    return archive_util.extract_zip(r.content)


def test_delete_folder_and_files(api):
    make(api)
    for p in ("shared/web/a", "shared/web/b", "shared/c", "shared/keep"):
        put(api, p)
    r = rm(api, ["shared/web", "shared/c", "shared/web/a"])
    assert r.status_code == 200 and r.json() == {"removed": ["shared/c", "shared/web/a", "shared/web/b"]}
    assert get(api, "shared/web/a").status_code == 404 and get(api, "shared/c").status_code == 404
    assert get(api, "shared/keep").status_code == 200


def test_delete_root_contents(api):
    make(api)
    put(api, "shared/a")
    put(api, "shared/d/b")
    assert rm(api, ["shared"]).json() == {"removed": ["shared/a", "shared/d/b"]}
    assert get(api, "shared/a").status_code == 404


def test_delete_missing_is_atomic(api):
    make(api)
    put(api, "shared/a")
    before = api.get("/challenges/c1").json()["files"]
    r = rm(api, ["shared/a", "shared/nope"])
    assert r.status_code == 404 and r.json()["code"] == "file_not_found"
    assert api.get("/challenges/c1").json()["files"] == before


@pytest.mark.parametrize("path", ["challenge.yml", "../x", "shared/../../x"])
def test_delete_bad_path(api, path):
    make(api)
    r = rm(api, [path])
    assert r.status_code == 400 and r.json()["code"] == "invalid_path"


def test_archive_folder(api):
    make(api)
    put(api, "shared/web/a", b"1")
    put(api, "shared/web/d/b", b"2")
    put(api, "shared/other", b"3")
    r = api.post("/challenges/c1/files-archive", json={"paths": ["shared/web"]})
    assert r.status_code == 200 and r.headers["content-type"] == "application/zip"
    assert 'filename="c1.zip"' in r.headers["content-disposition"]
    assert zip_of(r) == {"web/a": b"1", "web/d/b": b"2"}


def test_archive_mixed(api):
    make(api)
    p = f"services/{folder_svc(api)}"
    put(api, f"{p}/index.php", b"1")
    put(api, "shared/a", b"2")
    r = api.post("/challenges/c1/files-archive", json={"paths": [f"{p}/index.php", "shared/a", "shared"]})
    assert zip_of(r) == {f"{p}/index.php": b"1", "shared/a": b"2"}


def test_archive_missing(api):
    make(api)
    r = api.post("/challenges/c1/files-archive", json={"paths": ["shared/nope"]})
    assert r.status_code == 404 and r.json()["code"] == "file_not_found"


def test_upload_overdeep_zip_rejected(api):
    make(api)
    p = f"services/{folder_svc(api)}"
    z = zipped({"ok.txt": b"1", "/".join(["a"] * 40) + "/f": b"2"})
    r = api.post(f"/challenges/c1/upload?dir={p}/site", files={"file": ("x.zip", z)})
    assert r.status_code == 400
    assert get(api, f"{p}/site/ok.txt").status_code == 404


def test_put_clash_rejected(api):
    make(api)
    p = f"services/{folder_svc(api)}"
    put(api, f"{p}/x/y")
    assert api.put(f"/challenges/c1/files/{p}/x", content=b"1").status_code == 400
    put(api, f"{p}/f")
    assert api.put(f"/challenges/c1/files/{p}/f/g", content=b"1").status_code == 400
    assert get(api, f"{p}/x/y").status_code == 200 and get(api, f"{p}/f").content == b"x"


def test_upload_clash_rejected(api):
    make(api)
    p = f"services/{folder_svc(api)}"
    put(api, f"{p}/dir/y")
    r = api.post(f"/challenges/c1/upload?dir={p}", files={"file": ("dir", b"1")})
    assert r.status_code == 400
    r = api.post(f"/challenges/c1/upload?dir={p}/site", files={"file": ("x.zip", zipped({"x": b"1", "x/y": b"2", "o": b"3"}))})
    assert r.status_code == 400
    assert get(api, f"{p}/site/o").status_code == 404


def test_upload_dot_name_rejected(api):
    make(api)
    p = f"services/{folder_svc(api)}"
    for name in (".", ".."):
        r = api.post(f"/challenges/c1/upload?dir={p}", files={"file": (name, b"1")})
        assert r.status_code == 400


def stored(db, paths, slug="c1"):
    """Write paths straight to the repository, bypassing every validation."""
    ch, _, _ = challenge_service.load_challenge(db, slug)
    challenge_service.put_files(db, ch, {p: b"x" for p in paths})


def test_move_composed_path_over_depth_rejected(api):
    make(api)
    put(api, "shared/s/" + "/".join(["d"] * 20) + "/f")
    r = mv(api, [("shared/s", "shared/" + "/".join(["x"] * 15))])
    assert r.status_code == 400 and r.json()["code"] == "invalid_path"
    assert get(api, "shared/s/" + "/".join(["d"] * 20) + "/f").status_code == 200


def test_move_composed_path_over_bytes_rejected(api):
    make(api)
    put(api, f"shared/s/{'a' * 200}/{'b' * 200}/f")
    dst = f"shared/{'c' * 200}/{'d' * 200}/{'e' * 200}/{'g' * 50}"
    r = mv(api, [("shared/s", dst)])
    assert r.status_code == 400 and r.json()["code"] == "invalid_path"
    assert get(api, f"shared/s/{'a' * 200}/{'b' * 200}/f").status_code == 200


def test_upload_zip_joined_path_over_limit_rejected(api):
    make(api)
    d = "shared/" + "/".join(["x"] * 27)
    z = zipped({"ok.txt": b"1", "a/b/c/d/e/f": b"2"})
    r = api.post(f"/challenges/c1/upload?dir={d}", files={"file": ("x.zip", z)})
    assert r.status_code == 400
    assert get(api, f"{d}/ok.txt").status_code == 404


def test_existing_clash_does_not_block_unrelated_writes(api, db):
    make(api)
    stored(db, ["shared/a", "shared/a/b", "shared/other"])
    put(api, "shared/a/b", b"new")
    assert mv(api, [("shared/other", "shared/moved")]).status_code == 200
    r = mv(api, [("shared/moved", "shared/a/b/c")])  # a NEW clash: a/b becomes a folder
    assert r.status_code == 400 and r.json()["code"] == "invalid_move"
    assert api.put("/challenges/c1/files/shared/m2/z", content=b"1").status_code == 200
    assert api.put("/challenges/c1/files/shared/m2", content=b"1").status_code == 400


def test_commit_put_rechecks_clash_under_lock(api, db):
    make(api)
    ch, path = challenge_service.prepare_put(db, "c1", "shared/p")
    stored(db, ["shared/p/q"])  # a concurrent write lands after the pre-check
    with pytest.raises(BadRequest):
        challenge_service.commit_put(db, "c1", "shared/p", b"1")


def test_commit_put_rechecks_meta_under_lock(api, db):
    make(api)
    meta = api.get("/challenges/c1").json()["meta"]
    assert api.put("/challenges/c1", json={**meta, "scenario": "multi", "services": [*meta["services"], {"name": "db", "image": "mariadb:lts"}]}).status_code == 200
    svc = folder_svc(api)
    path = f"services/{svc}/f.txt"
    keep, _ = challenge_service.prepare_put(db, "c1", path)  # the loaded row stays in the identity map
    with Session(get_engine()) as other:  # the service becomes an image service after the pre-check
        ch = other.query(Challenge).filter_by(slug="c1").one()
        ch.meta = {**ch.meta, "services": [{**s, "image": "nginx:1"} if s["name"] == svc else s for s in ch.meta["services"]]}
        other.commit()
    with pytest.raises(BadRequest) as e:
        challenge_service.commit_put(db, "c1", path, b"1")
    assert e.value.code == "invalid_path"
    assert get(api, path).status_code == 404


def test_backup_exports_stored_path_over_limits(api, db):
    make(api)
    bad = "shared/" + "/".join(["x"] * 40) + "/f"
    stored(db, [bad])
    r = api.get("/backup")
    assert r.status_code == 200
    with tarfile.open(fileobj=io.BytesIO(r.content)) as tar:
        assert f"challenges/c1/{bad}" in tar.getnames()


def test_backup_of_max_depth_path_roundtrips(api, db):
    make(api)
    ok = "shared/" + "/".join(["x"] * 30) + "/f"  # 32 segments
    stored(db, [ok])
    r = api.post("/sync/archive/preview", files={"file": ("b.tar.gz", api.get("/backup").content)})
    assert r.status_code == 200
    assert all(i["status"] != "invalid" for i in r.json()["items"])


@pytest.mark.parametrize("url", ["/challenges/c1/upload?dir=shared", "/sync/archive/preview"])
def test_multipart_not_parsed_before_auth(client, monkeypatch, url):
    from starlette.requests import Request

    async def boom(*a, **k):
        raise AssertionError("body read")
        yield  # async generator, like Request.stream

    monkeypatch.setattr(Request, "stream", boom)  # form, body and json all read through it
    r = client.post(url, files={"file": ("a.txt", b"x")})
    assert r.status_code == 401


@pytest.mark.parametrize("url", ["/challenges/c1/upload?dir=shared", "/sync/archive/preview"])
def test_upload_without_file_part_is_422(api, url):
    make(api)
    for kw in ({"files": {"other": ("a.txt", b"x")}}, {"data": {"file": "text"}, "files": {"other": ("a.txt", b"x")}}):  # multipart, no file part
        r = api.post(url, **kw)
        assert r.status_code == 422 and r.json()["detail"] == "file field required"
    assert get(api, "shared/a.txt").status_code == 404


@pytest.mark.parametrize("url", ["/challenges/c1/upload?dir=shared", "/sync/archive/preview"])
def test_non_multipart_body_is_422_without_parsing(api, monkeypatch, url):
    from starlette.requests import Request

    def boom(*a, **k):
        raise AssertionError("form parsed")

    make(api)
    monkeypatch.setattr(Request, "form", boom)  # urlencoded bodies are parsed with no limits
    assert api.post(url, data={"file": "x"}).status_code == 422


def test_upload_rechecks_meta_under_lock(api, db):
    make(api)
    meta = api.get("/challenges/c1").json()["meta"]
    assert api.put("/challenges/c1", json={**meta, "scenario": "multi", "services": [*meta["services"], {"name": "db", "image": "mariadb:lts"}]}).status_code == 200
    svc = folder_svc(api)

    class Switching(io.BytesIO):
        def read(self, n=-1):
            with Session(get_engine()) as other:  # the service becomes an image service mid-upload
                ch = other.query(Challenge).filter_by(slug="c1").one()
                ch.meta = {**ch.meta, "services": [{**s, "image": "nginx:1"} if s["name"] == svc else s for s in ch.meta["services"]]}
                other.commit()
            return super().read(n)

    with pytest.raises(BadRequest) as e:
        challenge_service.upload(db, "c1", f"services/{svc}", "f.txt", Switching(b"1"))
    assert e.value.code == "invalid_path"
    assert get(api, f"services/{svc}/f.txt").status_code == 404
