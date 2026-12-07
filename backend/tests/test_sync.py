import dataclasses
import io
import subprocess
import tarfile

import pytest
import yaml
from sqlalchemy import select

from app.clients.git_client import GitRepo
from app.utils import archive_util, hash_util
from app.schemas import challenge_schema
from app.models import Challenge
from app.services import challenge_service, sync_service
from test_auth import admin_env, bearer, login  # noqa: F401  (fixture reused)


@pytest.fixture
def api(client, db, tmp_path, monkeypatch):
    monkeypatch.setattr(sync_service, "git_root", lambda: tmp_path / "git")
    client.headers.update(bearer(login(client).json()["token"]))
    return client


def make(api, slug="c1"):
    assert api.post("/challenges", json={"slug": slug, "template": "php", "name": "C"}).status_code == 200


def folder_of(db, slug="c1"):
    _, meta, files = challenge_service.load_challenge(db, slug)
    return challenge_schema.to_folder(meta, files)


def folder_hash(folder):
    meta, files = challenge_schema.from_folder(folder)
    return hash_util.content_hash(meta, files)


def sync_hash(db, slug="c1"):
    db.expire_all()
    return db.scalar(select(Challenge.sync_hash).where(Challenge.slug == slug))


def set_base(db, base, slug="c1"):
    db.scalar(select(Challenge).where(Challenge.slug == slug)).sync_hash = base
    db.commit()


def rename(folder, name):
    meta, files = challenge_schema.from_folder(folder)
    return challenge_schema.to_folder(meta.model_copy(update={"name": name}), files)


def edit(db, name="edited", slug="c1"):
    _, meta, files = challenge_service.load_challenge(db, slug)
    challenge_service.save_challenge(db, slug, meta.model_copy(update={"name": name}), files)


def bare(tmp_path):
    remote = tmp_path / "remote.git"
    subprocess.run(["git", "init", "--bare", str(remote)], check=True, capture_output=True)
    return remote


def configure(api, remote):
    r = api.put("/settings/git", json={"remote_url": str(remote), "username": "u", "token": "tok"})
    assert r.status_code == 200, r.text


def archive_preview(api, data):
    return api.post("/sync/archive/preview", files={"file": ("b.tar.gz", data)})


@pytest.mark.parametrize("base,db,src,want", [
    (None, None, "s", "new"),
    ("b", None, "s", "new"),
    ("b", "s", "s", "unchanged"),
    ("b", "b", "s", "source_changed"),
    ("b", "d", "b", "db_changed"),
    ("b", "d", "s", "conflict"),
    (None, "d", "s", "conflict"),
    (None, "s", "s", "unchanged"),
])
def test_classify(base, db, src, want):
    assert sync_service.classify(base, db, src) == want


def test_repo_gets_proxy_env_from_settings(api, db, monkeypatch):
    api.put("/settings/git", json={"remote_url": "https://x/y.git", "token": "tok"})
    stub = dataclasses.replace(sync_service.get_settings(), upstream_http_proxy="http://p:1",
                               upstream_https_proxy="http://p:2", upstream_no_proxy="n")
    monkeypatch.setattr(sync_service, "get_settings", lambda: stub)
    seen = []
    monkeypatch.setattr(sync_service.git_client, "GitRepo", lambda root, s, proxy: seen.append(proxy))
    sync_service._repo(db)
    assert seen == [{"http_proxy": "http://p:1", "https_proxy": "http://p:2", "no_proxy": "n"}]


def test_git_settings_mask_token_and_keep_on_null(api):
    assert api.put("/settings/git", json={"remote_url": "https://x/y.git", "token": "tok"}).status_code == 200
    got = api.get("/settings/git").json()
    assert got["token_set"] is True and "token" not in got
    api.put("/settings/git", json={"remote_url": "https://x/z.git", "token": None})
    assert api.get("/settings/git").json()["token_set"] is True
    assert api.put("/settings/git", json={"remote_url": "ext::sh -c id"}).status_code == 400
    assert api.put("/settings/git", json={"remote_url": "https://x/y.git", "branch": "--x"}).status_code == 400
    for url in ("https://u@x/y.git", "https://u:p@x/y.git"):
        assert api.put("/settings/git", json={"remote_url": url}).status_code == 400


def test_archive_roundtrip_all_unchanged(api):
    make(api)
    make(api, "c2")
    data = api.get("/backup")
    assert data.headers["content-type"].startswith("application/gzip")
    assert "challsmith-backup-" in data.headers["content-disposition"]
    r = archive_preview(api, data.content)
    assert r.status_code == 200
    assert {i["status"] for i in r.json()["items"]} == {"unchanged"}


def test_archive_roundtrip_keeps_shared(api):
    assert api.post("/challenges", json={"slug": "m1", "template": "nginx-php-db", "name": "M"}).status_code == 200
    data = api.get("/backup").content
    with tarfile.open(fileobj=io.BytesIO(data)) as tar:
        names = tar.getnames()
        meta = yaml.safe_load(tar.extractfile("challenges/m1/challenge.yml").read())
    assert "challenges/m1/shared/app/index.php" in names
    assert [s.get("shared", False) for s in meta["services"]] == [False, True, True]
    assert meta["services"][0]["mount"] == "php:/app"
    r = archive_preview(api, data)
    assert {i["status"] for i in r.json()["items"]} == {"unchanged"}


def test_archive_rejects_foreign_paths(api):
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w:gz") as tf:
        tf.addfile(tarfile.TarInfo("other/file"), io.BytesIO(b""))
    assert archive_preview(api, buf.getvalue()).status_code == 400


def test_invalid_folder_is_reported_not_fatal(api, db):
    make(api)
    good = folder_of(db)
    data = archive_util.make_tar_gz({"c1": good, "bad": {"readme": b"x"}, "c9": good})
    items = {i["slug"]: i for i in archive_preview(api, data).json()["items"]}
    assert items["c1"]["status"] == "unchanged"
    assert items["bad"]["status"] == "invalid" and items["bad"]["error"]
    assert items["c9"]["status"] == "invalid"  # folder name differs from challenge.yml slug


def test_reserved_slug_is_invalid_at_preview(api, db):
    make(api)
    meta, files = challenge_schema.from_folder(folder_of(db))
    data = archive_util.make_tar_gz({"order": challenge_schema.to_folder(meta.model_copy(update={"slug": "order"}), files)})
    pv = archive_preview(api, data).json()
    assert pv["items"] == [{"slug": "order", "status": "invalid", "error": "slug 'order' is reserved"}]
    r = api.post("/sync/apply", json={"preview_id": pv["preview_id"], "decisions": {}})
    assert r.status_code == 200 and r.json()["applied"] == []
    assert db.scalar(select(Challenge).where(Challenge.slug == "order")) is None


def test_unknown_preview_is_404(api):
    assert api.post("/sync/apply", json={"preview_id": "nope", "decisions": {}}).status_code == 404


def conflict_setup(api, db):
    """A challenge whose db and source both moved off the base; returns (archive bytes, source folder)."""
    make(api)
    base_folder = folder_of(db)
    set_base(db, folder_hash(base_folder))
    edit(db, name="db-side")
    src = rename(base_folder, "src-side")
    return archive_util.make_tar_gz({"c1": src}), src


def test_apply_requires_conflict_decisions(api, db):
    data, _ = conflict_setup(api, db)
    pv = archive_preview(api, data).json()
    assert pv["items"][0]["status"] == "conflict"
    assert api.post("/sync/apply", json={"preview_id": pv["preview_id"], "decisions": {}}).status_code == 400
    assert challenge_service.load_challenge(db, "c1")[1].name == "db-side"


def test_apply_rejects_stale_preview(api, db):
    data, _ = conflict_setup(api, db)
    pid = archive_preview(api, data).json()["preview_id"]
    edit(db, name="third")
    assert api.post("/sync/apply", json={"preview_id": pid, "decisions": {"c1": "source"}}).status_code == 409
    assert challenge_service.load_challenge(db, "c1")[1].name == "third"


def test_conflict_choose_source_writes_and_keeps_base(api, db):
    data, src = conflict_setup(api, db)
    base = sync_hash(db)
    pid = archive_preview(api, data).json()["preview_id"]
    assert api.post("/sync/apply", json={"preview_id": pid, "decisions": {"c1": "source"}}).status_code == 200
    db.expire_all()
    assert challenge_service.load_challenge(db, "c1")[1].name == "src-side"
    assert sync_hash(db) == base  # archives never move the git base
    # the preview is single use
    assert api.post("/sync/apply", json={"preview_id": pid, "decisions": {"c1": "source"}}).status_code == 404


def test_conflict_keep_db_keeps_base(api, db):
    data, _ = conflict_setup(api, db)
    base = sync_hash(db)
    pid = archive_preview(api, data).json()["preview_id"]
    assert api.post("/sync/apply", json={"preview_id": pid, "decisions": {"c1": "db"}}).status_code == 200
    db.expire_all()
    assert challenge_service.load_challenge(db, "c1")[1].name == "db-side"
    assert sync_hash(db) == base


def test_new_challenge_from_archive_has_no_base(api, db):
    make(api)
    folder = folder_of(db)
    data = archive_util.make_tar_gz({"c1": folder})
    db.delete(db.scalar(select(Challenge)))
    db.commit()
    pv = archive_preview(api, data).json()
    assert pv["items"][0]["status"] == "new"
    assert api.post("/sync/apply", json={"preview_id": pv["preview_id"], "decisions": {}}).status_code == 200
    assert sync_hash(db) is None


def test_archive_apply_keeps_base_for_source_changed_and_unchanged(api, db):
    make(api)
    make(api, "c2")
    c1, c2 = folder_of(db), folder_of(db, "c2")
    set_base(db, "old1")
    set_base(db, "old2", "c2")
    data = archive_util.make_tar_gz({"c1": rename(c1, "newer"), "c2": c2})
    set_base(db, folder_hash(c1))  # c1: db == base, src differs -> source_changed
    pv = archive_preview(api, data).json()
    assert {i["slug"]: i["status"] for i in pv["items"]} == {"c1": "source_changed", "c2": "unchanged"}
    assert api.post("/sync/apply", json={"preview_id": pv["preview_id"], "decisions": {}}).status_code == 200
    assert challenge_service.load_challenge(db, "c1")[1].name == "newer"
    assert sync_hash(db) == folder_hash(c1) and sync_hash(db, "c2") == "old2"


def test_backup_import_does_not_let_git_overwrite_newer_content(api, db, tmp_path):
    make(api)
    h1 = folder_of(db)
    configure(api, bare(tmp_path))
    assert api.post("/sync/git/export", json={"push": True}).json()["pushed"] is True  # home: base H1
    data = archive_util.make_tar_gz({"c1": rename(h1, "h2")})  # the company's backup, content H2
    pv = archive_preview(api, data).json()
    assert pv["items"][0]["status"] == "source_changed"
    assert api.post("/sync/apply", json={"preview_id": pv["preview_id"], "decisions": {}}).status_code == 200
    assert challenge_service.load_challenge(db, "c1")[1].name == "h2"
    pv = api.post("/sync/git/preview").json()
    assert pv["items"][0]["status"] == "db_changed"
    assert api.post("/sync/apply", json={"preview_id": pv["preview_id"], "decisions": {}}).status_code == 200
    db.expire_all()
    assert challenge_service.load_challenge(db, "c1")[1].name == "h2"


def test_backup_download_keeps_base(api, db, tmp_path):
    make(api)
    b_folder = folder_of(db)
    base = folder_hash(b_folder)
    set_base(db, base)
    edit(db)
    assert api.get("/backup").status_code == 200
    assert sync_hash(db) == base
    remote = bare(tmp_path)
    configure(api, remote)
    GitRepo(tmp_path / "pusher", {"remote_url": str(remote), "branch": "main", "dir": "challenges",
                                  "author_name": "a", "author_email": "a@a"}, {}).commit_and_push(
        {"c1": b_folder}, "seed", push=True)
    r = api.post("/sync/git/preview")
    assert r.status_code == 200, r.text
    assert r.json()["items"][0]["status"] == "db_changed"


def test_git_export_sets_base_and_preview_unchanged(api, db, tmp_path):
    make(api)
    configure(api, bare(tmp_path))
    r = api.post("/sync/git/export", json={"push": True})
    assert r.status_code == 200 and r.json()["pushed"] is True and r.json()["skipped"] == [], r.text
    assert sync_hash(db) == folder_hash(folder_of(db))
    assert [i["status"] for i in api.post("/sync/git/preview").json()["items"]] == ["unchanged"]


def test_git_export_push_failure_keeps_base(api, db, tmp_path):
    make(api)
    configure(api, tmp_path / "missing.git")
    r = api.post("/sync/git/export", json={"push": True})
    assert r.status_code == 200 and r.json()["error"]
    assert sync_hash(db) is None


def test_git_export_without_push_keeps_base(api, db, tmp_path):
    make(api)
    remote = bare(tmp_path)
    configure(api, remote)
    assert api.post("/sync/git/export", json={"push": True}).json()["pushed"] is True
    base = sync_hash(db)
    edit(db)
    r = api.post("/sync/git/export", json={"push": False}).json()
    assert r["commit"] and r["pushed"] is False
    assert sync_hash(db) == base
    assert api.post("/sync/git/preview").json()["items"][0]["status"] == "db_changed"


def test_git_preview_symlink_invalidates_only_that_slug(api, db, tmp_path):
    make(api)
    make(api, "c2")
    remote = bare(tmp_path)
    configure(api, remote)
    api.post("/sync/git/export", json={"push": True})
    subprocess.run(["git", "clone", "-q", "-b", "main", str(remote), "cl"], cwd=tmp_path, check=True)
    cl = tmp_path / "cl"
    (cl / "challenges/c1/link").symlink_to("/etc/passwd")
    for cmd in (["add", "-A"], ["-c", "user.name=x", "-c", "user.email=x@x", "commit", "-qm", "l"], ["push", "-q"]):
        subprocess.run(["git", *cmd], cwd=cl, check=True)
    items = {i["slug"]: i for i in api.post("/sync/git/preview").json()["items"]}
    assert items["c1"]["status"] == "invalid" and items["c1"]["error"]
    assert items["c2"]["status"] == "unchanged"


def test_preview_store_is_bounded_and_apply_is_single_use(api, db):
    make(api)
    data = archive_util.make_tar_gz({"c1": folder_of(db)})
    ids = [archive_preview(api, data).json()["preview_id"] for _ in range(sync_service.MAX_PREVIEWS + 2)]
    assert len(sync_service._previews) == sync_service.MAX_PREVIEWS
    assert api.post("/sync/apply", json={"preview_id": ids[0], "decisions": {}}).status_code == 404
    assert api.post("/sync/apply", json={"preview_id": ids[-1], "decisions": {}}).status_code == 200
    assert api.post("/sync/apply", json={"preview_id": ids[-1], "decisions": {}}).status_code == 404


def rename_slug(api, cur, new):
    meta = api.get(f"/challenges/{cur}").json()["meta"]
    r = api.put(f"/challenges/{cur}", json={**meta, "slug": new})
    assert r.status_code == 200, r.text


def export(api, push=True):
    return api.post("/sync/git/export", json={"push": push}).json()


def remote_slugs(tmp_path, remote):
    subprocess.run(["git", "clone", "-q", "-b", "main", str(remote), str(tmp_path / "chk")], check=True, capture_output=True)
    return sorted(p.name for p in (tmp_path / "chk/challenges").iterdir())


def test_rename_then_export_removes_old_folder(api, db, tmp_path):
    make(api)
    remote = bare(tmp_path)
    configure(api, remote)
    assert export(api)["pushed"] is True
    rename_slug(api, "c1", "c2")
    assert export(api)["pushed"] is True
    assert remote_slugs(tmp_path, remote) == ["c2"]
    assert challenge_service.pending_git_removals(db) == []
    items = api.post("/sync/git/preview").json()["items"]
    assert [(i["slug"], i["status"]) for i in items] == [("c2", "unchanged")]


def test_delete_then_export_removes_folder(api, db, tmp_path):
    make(api)
    make(api, "c2")
    remote = bare(tmp_path)
    configure(api, remote)
    assert export(api)["pushed"] is True
    assert api.delete("/challenges/c1").status_code == 200
    assert export(api)["pushed"] is True
    assert remote_slugs(tmp_path, remote) == ["c2"]
    assert challenge_service.pending_git_removals(db) == []


def test_rename_back_before_export_keeps_folder(api, db, tmp_path):
    make(api)
    remote = bare(tmp_path)
    configure(api, remote)
    assert export(api)["pushed"] is True
    rename_slug(api, "c1", "c2")
    rename_slug(api, "c2", "c1")
    assert challenge_service.pending_git_removals(db) == ["c1", "c2"]
    assert export(api)["error"] is None  # content is unchanged, so no commit
    assert remote_slugs(tmp_path, remote) == ["c1"]
    assert challenge_service.pending_git_removals(db) == []


def test_never_exported_removal_is_cleared(api, db, tmp_path):
    make(api)
    configure(api, bare(tmp_path))
    assert export(api)["pushed"] is True
    make(api, "c9")
    assert api.delete("/challenges/c9").status_code == 200
    assert challenge_service.pending_git_removals(db) == ["c9"]
    r = export(api)
    assert r["error"] is None and r["commit"] is None
    assert challenge_service.pending_git_removals(db) == []


def test_export_without_push_keeps_removals(api, db, tmp_path):
    make(api)
    configure(api, bare(tmp_path))
    assert export(api)["pushed"] is True
    rename_slug(api, "c1", "c2")
    r = export(api, push=False)
    assert r["commit"] and r["pushed"] is False
    assert challenge_service.pending_git_removals(db) == ["c1"]


def test_export_push_failure_keeps_removals(api, db, tmp_path):
    make(api)
    configure(api, tmp_path / "missing.git")
    rename_slug(api, "c1", "c2")
    assert export(api)["error"]
    assert challenge_service.pending_git_removals(db) == ["c1"]


def test_preview_marks_deleted_here_and_apply_skips(api, db, tmp_path):
    make(api)
    configure(api, bare(tmp_path))
    assert export(api)["pushed"] is True
    rename_slug(api, "c1", "c2")
    pv = api.post("/sync/git/preview").json()
    assert {i["slug"]: i["status"] for i in pv["items"]} == {"c1": "deleted_here"}
    r = api.post("/sync/apply", json={"preview_id": pv["preview_id"], "decisions": {}})
    assert r.status_code == 200, r.text
    assert "c1" not in r.json()["applied"]
    assert api.get("/challenges/c1").status_code == 404


def test_archive_preview_ignores_removals(api, db):
    make(api)
    data = api.get("/backup").content
    rename_slug(api, "c1", "c2")
    items = {i["slug"]: i["status"] for i in archive_preview(api, data).json()["items"]}
    assert items == {"c1": "new"}


def test_rename_during_export_stays_queued(api, db, tmp_path, monkeypatch):
    make(api)
    remote = bare(tmp_path)
    configure(api, remote)
    assert export(api)["pushed"] is True
    orig = sync_service._folders

    def snapshot_then_rename(d):
        out = orig(d)
        monkeypatch.setattr(sync_service, "_folders", orig)
        rename_slug(api, "c1", "c2")  # lands after the snapshot, before the push
        return out

    monkeypatch.setattr(sync_service, "_folders", snapshot_then_rename)
    assert export(api)["error"] is None
    assert challenge_service.pending_git_removals(db) == ["c1"]
    assert export(api)["pushed"] is True
    assert remote_slugs(tmp_path, remote) == ["c2"]
    assert challenge_service.pending_git_removals(db) == []


def test_rename_during_export_keeps_earlier_queue_entries_straight(api, db, tmp_path, monkeypatch):
    from app.main import app
    from app.api import deps
    from test_challenges import FakeCtfd
    from test_image_cleanup import FakeDocker, FakeRegistry

    make(api, "c0")
    make(api)
    remote = bare(tmp_path)
    configure(api, remote)
    assert export(api)["pushed"] is True
    app.dependency_overrides[deps.get_docker_ops] = lambda: FakeDocker([])
    app.dependency_overrides[deps.get_registry_client] = lambda: FakeRegistry([])
    app.dependency_overrides[deps.get_ctfd_client] = lambda: FakeCtfd()
    try:
        assert api.delete("/challenges/c0").status_code == 200
    finally:
        app.dependency_overrides.clear()
    assert challenge_service.pending_git_removals(db) == ["c0"]
    orig = sync_service._folders

    def snapshot_then_rename(d):
        out = orig(d)
        monkeypatch.setattr(sync_service, "_folders", orig)
        rename_slug(api, "c1", "c2")
        return out

    monkeypatch.setattr(sync_service, "_folders", snapshot_then_rename)
    assert export(api)["error"] is None
    db.expire_all()
    assert challenge_service.pending_git_removals(db) == ["c1"]


def test_preview_rejects_file_folder_clash_per_slug(api, db):
    make(api)
    make(api, "c2")
    good = folder_of(db, "c2")
    clash = dict(folder_of(db, "c1"))
    clash["shared/x"] = b"1"
    clash["shared/x/y"] = b"2"
    data = archive_util.make_tar_gz({"c1": clash, "c2": good})
    items = {i["slug"]: i for i in archive_preview(api, data).json()["items"]}
    assert items["c1"]["status"] == "invalid" and "shared/x" in items["c1"]["error"]
    assert items["c2"]["status"] == "unchanged"


# ---- export without a work tree; paths git cannot store are skipped ----

LEGACY = {"shared/a": b"1", "shared/a/b": b"2", "shared/c\rd": b"3",  # a clash and a control character
          "git~1/x": b"4", ".GIT./x": b"5", ".git /x": b"6", ".git:x/y": b"7"}  # NTFS/HFS aliases of .git


def git_in(cwd, *args):
    return subprocess.run(["git", *args], cwd=cwd, check=True, capture_output=True).stdout


def remote_paths(remote):
    return sorted(p.decode() for p in git_in(remote, "ls-tree", "-r", "-z", "--name-only", "main").split(b"\0") if p)


def add_files(db, extra, slug="c1"):
    _, meta, files = challenge_service.load_challenge(db, slug)
    challenge_service.save_challenge(db, slug, meta, {**files, **extra})  # skips the upload checks, like legacy data


def test_export_skips_embedded_git_without_running_it(api, db, tmp_path):
    emb, proof = tmp_path / "emb", tmp_path / "proof"
    emb.mkdir()
    git_in(emb, "init", "-q", "-b", "main")
    (emb / "f").write_bytes(b"x")
    git_in(emb, "add", "f")
    git_in(emb, "-c", "user.name=x", "-c", "user.email=x@x", "commit", "-qm", "m")
    git_in(emb, "config", "core.fsmonitor", f"touch {proof} #")  # '#' drops the arguments git appends
    leaked = {f"shared/.git/{p.relative_to(emb / '.git').as_posix()}": p.read_bytes()
              for p in (emb / ".git").rglob("*") if p.is_file()}
    make(api)
    clean = folder_of(db)
    add_files(db, leaked)
    remote = bare(tmp_path)
    configure(api, remote)
    r = export(api)
    assert r["error"] is None and r["pushed"] is True, r
    assert not proof.exists()
    assert [p.name for p in (tmp_path / "git").iterdir()] == [".git"]  # nothing written to the work tree
    assert remote_paths(remote) == sorted(f"challenges/c1/{p}" for p in clean)
    assert r["skipped"] == sorted(f"c1/{p}" for p in leaked)
    assert sync_hash(db) == folder_hash(clean)


def test_export_ignores_remote_symlink(api, db, tmp_path):
    outside, seed = tmp_path / "outside", tmp_path / "seed"
    outside.mkdir()
    (outside / "keep").write_bytes(b"k")
    (seed / "challenges").mkdir(parents=True)
    (seed / "challenges/c1").symlink_to(outside)
    remote = bare(tmp_path)
    git_in(seed, "init", "-q", "-b", "main")
    git_in(seed, "add", "-A")
    git_in(seed, "-c", "user.name=x", "-c", "user.email=x@x", "commit", "-qm", "link")
    git_in(seed, "push", "-q", str(remote), "main")
    make(api)
    configure(api, remote)
    r = export(api)
    assert r["error"] is None and r["pushed"] is True, r
    assert [(p.name, p.read_bytes()) for p in outside.iterdir()] == [("keep", b"k")]
    assert git_in(remote, "ls-tree", "main", "challenges/c1").startswith(b"040000 tree ")
    assert remote_paths(remote) == sorted(f"challenges/c1/{p}" for p in folder_of(db))


def test_export_skips_legacy_clash_and_control_chars(api, db, tmp_path):
    make(api)
    clean = folder_of(db)
    add_files(db, LEGACY)
    remote = bare(tmp_path)
    configure(api, remote)
    r = export(api)
    assert r["error"] is None and r["pushed"] is True, r
    assert r["skipped"] == sorted(f"c1/{p}" for p in LEGACY)
    assert remote_paths(remote) == sorted(f"challenges/c1/{p}" for p in clean)


def test_skipped_files_survive_git_import(api, db, tmp_path):
    make(api)
    add_files(db, LEGACY)
    configure(api, bare(tmp_path))
    assert export(api)["pushed"] is True
    pv = api.post("/sync/git/preview").json()
    assert [(i["slug"], i["status"]) for i in pv["items"]] == [("c1", "db_changed")]
    assert api.post("/sync/apply", json={"preview_id": pv["preview_id"], "decisions": {}}).status_code == 200
    db.expire_all()
    assert LEGACY.items() <= challenge_service.load_challenge(db, "c1")[2].items()


# ---- flag_prefix: stored data exports, imports stay strict ----

def store_empty_prefix(db, slug="c1"):
    ch = db.scalar(select(Challenge).where(Challenge.slug == slug))
    ch.meta = {**ch.meta, "flag_prefix": ""}  # saved before the prefix rule existed
    db.commit()


def test_git_export_of_stored_empty_prefix_sets_hashes_and_import_is_invalid(api, db, tmp_path):
    make(api)
    store_empty_prefix(db)
    configure(api, bare(tmp_path))
    r = api.post("/sync/git/export", json={"push": True})
    assert r.status_code == 200, r.text
    assert sync_hash(db)

    items = api.post("/sync/git/preview").json()["items"]
    assert [i["status"] for i in items] == ["invalid"]
    assert "flag_prefix" in items[0]["error"]


def test_archive_preview_rejects_bad_flag_prefix(api, db):
    make(api)
    meta, files = challenge_schema.from_folder(folder_of(db))
    folder = challenge_schema.to_folder(meta, files)
    text = folder["challenge.yml"].decode()
    folder["challenge.yml"] = text.replace("flag_prefix: CTF", "flag_prefix: A B").encode()
    assert b"flag_prefix: A B" in folder["challenge.yml"]
    items = archive_preview(api, archive_util.make_tar_gz({"c1": folder})).json()["items"]
    assert items[0]["status"] == "invalid"
    assert "flag_prefix" in items[0]["error"]
