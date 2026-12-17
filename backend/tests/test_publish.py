import base64
import dataclasses
import json
import os
import threading

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.clients import ctfd_client, docker_client
from app.api import deps
from app.core.db import get_engine
from app.main import app
from app.models import Challenge, PublishRun
from app.schemas import challenge_schema
from app.services import challenge_service, publish_service
from app.services.errors import BadRequest, NotFound
from app.utils import hash_util, nexus_util, proxy_secret_util
from test_auth import admin_env, bearer, login  # noqa: F401  (fixture reused)

PREFIX = "localhost:5000/challsmith"
ALL_SECRET_IDS = set(nexus_util.SECRET_IDS) | set(proxy_secret_util.SECRET_IDS)


class FakeDocker:
    def __init__(self, fail_build=False):
        self.calls, self.fail_build, self.leak, self.contexts = [], fail_build, [], {}

    def build(self, context_dir, tag, log, secrets=None, proxy_env=None):
        self.secrets, self.proxy_env = secrets, proxy_env
        # the secret directory is removed once the build returns, so read the files now
        self.secret_values = {sid: path.read_text() for sid, path in (secrets or {}).items()}
        for line in self.leak:
            log(line)
        assert (context_dir / "Dockerfile").exists()
        self.contexts[tag] = sorted(str(p.relative_to(context_dir).as_posix()) for p in context_dir.rglob("*") if p.is_file())
        self.calls.append(("build", tag))
        log("step 1/1")
        if self.fail_build:
            raise docker_client.DockerError("boom")

    def push(self, tag, log):
        self.calls.append(("push", tag))

    def pull(self, image, log):
        self.calls.append(("pull", image))

    def tag(self, src, dst, log):
        self.calls.append(("tag", src, dst))


class FakeCtfd:
    def __init__(self, missing=False, tags_fail=False):
        self.tags_fail = tags_fail
        self.created, self.updated, self.tags, self.deleted, self.missing = [], [], [], [], missing

    def create_challenge(self, payload):
        self.created.append(payload)
        return 12

    def update_challenge(self, cid, payload):
        if self.missing:
            raise ctfd_client.CtfdNotFound("gone")
        self.updated.append((cid, payload))

    def set_tags(self, cid, tags):
        if self.tags_fail:
            raise ctfd_client.CtfdError("tags down")
        self.tags.append((cid, tags))

    def delete_challenge(self, cid):
        self.deleted.append(cid)

    def list_positions(self):
        return {12: (1, 100)}  # the challenge create_challenge returns

    def set_position(self, cid, position):
        if getattr(self, "position_fail", False):
            raise ctfd_client.CtfdError("positions down")


def factory():
    return Session(get_engine())


def test_build_additional_single(db):
    challenge_service.create_challenge(db, "php-strcmp", "php", "P")
    meta = challenge_service.meta_of(db.scalar(select(Challenge)))
    meta = meta.model_copy(update={"flag": "php_strcmp_array"})
    img = f"{PREFIX}/php-strcmp-app:abc"
    assert publish_service.build_additional(meta, {"app": img}) == (
        "registry:5000/challsmith/scenarios/single:v1",
        {"image": img, "port": "80", "protocol": "http", "flag": "php_strcmp_array", "flag_prefix": "CTF",
         "memory": "256m", "cpus": "0.5"},
    )


def test_build_additional_mount(db):
    challenge_service.create_challenge(db, "n", "nginx-php-db", "N")
    meta = challenge_service.meta_of(db.scalar(select(Challenge)))
    meta = meta.model_copy(update={"services": [
        s.model_copy(update={"mount": "php:/app"}) if s.name == "web" else s for s in meta.services]})
    _, add = publish_service.build_additional(meta, {"web": "r/w:1", "php": "r/p:1", "db": "r/d:1"})
    svcs = {s["name"]: s for s in json.loads(add["services"])}
    assert svcs["web"]["mount"] == {"from": "php", "path": "/app"}
    assert "mount" not in svcs["php"]


def test_build_additional_mount_rw(db):
    challenge_service.create_challenge(db, "n", "nginx-php-db", "N")
    meta = challenge_service.meta_of(db.scalar(select(Challenge)))
    mounts = {"web": "php:/app", "db": "php:/app:rw"}
    meta = meta.model_copy(update={"services": [
        s.model_copy(update={"mount": mounts[s.name]}) if s.name in mounts else s for s in meta.services]})
    _, add = publish_service.build_additional(meta, {"web": "r/w:1", "php": "r/p:1", "db": "r/d:1"})
    svcs = {s["name"]: s for s in json.loads(add["services"])}
    assert svcs["web"]["mount"] == {"from": "php", "path": "/app"}
    assert svcs["db"]["mount"] == {"from": "php", "path": "/app", "rw": True}


def test_build_additional_multi(db):
    challenge_service.create_challenge(db, "n", "nginx-php-db", "N")
    meta = challenge_service.meta_of(db.scalar(select(Challenge)))
    images = {"web": f"{PREFIX}/n-web:1", "php": f"{PREFIX}/n-php:1", "db": f"{PREFIX}/n-db:1"}
    ref, add = publish_service.build_additional(meta, images)
    assert ref.endswith("multi:v1")
    svcs = {s["name"]: s for s in json.loads(add["services"])}
    assert svcs["db"]["image"] == f"{PREFIX}/n-db:1"
    mirrored = meta.model_copy(update={"services": [
        s.model_copy(update={"image": "mariadb:lts", "shared": False}) if s.name == "db" else s for s in meta.services]})
    _, add2 = publish_service.build_additional(mirrored, {"web": images["web"], "php": images["php"]})
    assert {s["name"]: s for s in json.loads(add2["services"])}["db"]["image"] == f"{PREFIX}/mirror/mariadb:lts"
    assert svcs["web"]["entry"] is True and svcs["web"]["port"] == 80
    assert add["memory"] == "512m" and all(isinstance(v, str) for v in add.values())


def test_write_context_modes(tmp_path):
    old = os.umask(0o077)
    try:
        ctx = tmp_path / "ctx"
        ctx.mkdir(mode=0o700)
        publish_service._write_context(ctx, {"services/app/a/b.php": b"x", "services/app/Dockerfile": b"y",
                                             "services/other/z": b"z"}, "app")
    finally:
        os.umask(old)
    modes = {str(p.relative_to(ctx)): oct(p.stat().st_mode & 0o777) for p in [ctx, *ctx.rglob("*")]}
    assert modes == {".": "0o755", "a": "0o755", "a/b.php": "0o644", "Dockerfile": "0o644"}


def test_write_context_shared(tmp_path):
    files = {"services/app/Dockerfile": b"y", "shared/a/b.css": b"c", "services/other/z": b"z"}
    old = os.umask(0o077)
    try:
        ctx = tmp_path / "ctx"
        ctx.mkdir(mode=0o700)
        publish_service._write_context(ctx, files, "app", True)
        plain = tmp_path / "plain"
        plain.mkdir()
        publish_service._write_context(plain, files, "app")
    finally:
        os.umask(old)
    modes = {str(p.relative_to(ctx)): oct(p.stat().st_mode & 0o777) for p in [ctx, *ctx.rglob("*")]}
    assert modes == {".": "0o755", "Dockerfile": "0o644", "shared": "0o755", "shared/a": "0o755", "shared/a/b.css": "0o644"}
    assert {str(p.relative_to(plain)) for p in [plain, *plain.rglob("*")]} == {".", "Dockerfile"}


def test_write_context_shared_clash(tmp_path):
    files = {"services/app/Dockerfile": b"y", "services/app/shared/x": b"1", "shared/x": b"2"}
    with pytest.raises(ValueError, match="services/app/shared/x"):
        publish_service._write_context(tmp_path / "c", files, "app", True)
    with pytest.raises(ValueError, match="services/app/shared"):
        publish_service._write_context(tmp_path / "e", {"services/app/Dockerfile": b"y", "services/app/shared": b"1"}, "app", True)
    publish_service._write_context(tmp_path / "d", files, "app")
    assert (tmp_path / "d" / "shared" / "x").read_bytes() == b"1"


def _shared_setup(db, opt_in, extra=None):
    challenge_service.create_challenge(db, "c1", "php", "C")
    ch = db.scalar(select(Challenge))
    if opt_in:
        meta = challenge_service.meta_of(ch)
        meta = meta.model_copy(update={"services": [s.model_copy(update={"shared": True}) for s in meta.services]})
        challenge_service.update_meta(db, "c1", meta, False)
    challenge_service.put_files(db, ch, {"shared/s.css": b"c", **(extra or {})})
    return ch


def _publish_shared(db):
    run_id = publish_service.start_run(db, "c1")
    docker, ctfd = FakeDocker(), FakeCtfd()
    publish_service.run_publish(factory, run_id, "c1", docker, ctfd)
    db.expire_all()
    return db.get(PublishRun, run_id), docker, ctfd


def test_publish_builds_with_shared_folder(db):
    _shared_setup(db, True)
    run, docker, _ = _publish_shared(db)
    files = challenge_service.load_challenge(db, "c1")[2]
    assert run.status == "succeeded"
    assert list(docker.contexts) == [f"{PREFIX}/c1-app:{hash_util.service_hash(files, 'app', True)[:12]}"]
    assert "shared/s.css" in next(iter(docker.contexts.values()))


def test_publish_ignores_unused_shared_folder(db):
    _shared_setup(db, False)
    run, docker, _ = _publish_shared(db)
    files = challenge_service.load_challenge(db, "c1")[2]
    assert run.status == "succeeded"
    assert list(docker.contexts) == [f"{PREFIX}/c1-app:{hash_util.service_hash(files, 'app')[:12]}"]
    assert not any(f.startswith("shared/") for f in next(iter(docker.contexts.values())))


def test_publish_fails_on_shared_clash(db):
    _shared_setup(db, True, {"services/app/shared/x": b"1"})
    run, _, ctfd = _publish_shared(db)
    assert run.status == "failed" and "services/app/shared/x" in run.log
    assert not (ctfd.created or ctfd.updated)


def test_mirror_ref():
    m = publish_service.mirror_ref
    assert m("mariadb:lts", PREFIX) == f"{PREFIX}/mirror/mariadb:lts"
    assert m("library/redis:8", PREFIX) == f"{PREFIX}/mirror/library/redis:8"
    assert m("nginx", PREFIX) == f"{PREFIX}/mirror/nginx:latest"
    assert m("localhost:5000/x:1", PREFIX) == "localhost:5000/x:1"
    with pytest.raises(BadRequest, match="digest"):
        m("nginx@sha256:" + "a" * 64, PREFIX)


def test_publish_success(db):
    challenge_service.create_challenge(db, "c1", "nginx-php-db", "C")
    ch = db.scalar(select(Challenge))
    before = challenge_service.current_hash(db, ch)
    run_id = publish_service.start_run(db, "c1")
    docker, ctfd = FakeDocker(), FakeCtfd()
    publish_service.run_publish(factory, run_id, "c1", docker, ctfd)
    db.expire_all()
    run = db.get(PublishRun, run_id)
    assert run.status == "succeeded" and run.finished_at and "step 1/1" in run.log
    assert (ch.ctfd_id, ch.published_hash) == (12, before)
    assert "flags" not in ctfd.created[0] and ctfd.created[0]["type"] == "dynamic_iac"
    assert ctfd.tags == [(12, [])]
    assert [c[0] for c in docker.calls].count("build") == 3 and not any(c[0] == "pull" for c in docker.calls)


def test_publish_mirrors_image_service(db):
    challenge_service.create_challenge(db, "c1", "php", "C")
    meta = challenge_service.meta_of(db.scalar(select(Challenge)))
    challenge_service.update_meta(db, "c1", meta.model_copy(update={"scenario": "multi", "services": [
        *meta.services, challenge_schema.ServiceSpec(name="db", image="mariadb:lts")]}), False)
    run_id = publish_service.start_run(db, "c1")
    docker = FakeDocker()
    publish_service.run_publish(factory, run_id, "c1", docker, FakeCtfd())
    db.expire_all()
    assert db.get(PublishRun, run_id).status == "succeeded"
    assert ("pull", "mariadb:lts") in docker.calls
    assert ("push", f"{PREFIX}/mirror/mariadb:lts") in docker.calls


def test_publish_build_failure_stops(db):
    challenge_service.create_challenge(db, "c1", "php", "C")
    run_id = publish_service.start_run(db, "c1")
    ctfd = FakeCtfd()
    publish_service.run_publish(factory, run_id, "c1", FakeDocker(fail_build=True), ctfd)
    db.expire_all()
    run, ch = db.get(PublishRun, run_id), db.scalar(select(Challenge))
    assert run.status == "failed" and "boom" in run.log
    assert not (ctfd.created or ctfd.updated)
    assert ch.ctfd_id is None and ch.published_hash is None


def test_publish_recreates_when_ctfd_missing(db):
    challenge_service.create_challenge(db, "c1", "php", "C")
    db.scalar(select(Challenge)).ctfd_id = 7
    db.commit()
    run_id = publish_service.start_run(db, "c1")
    ctfd = FakeCtfd(missing=True)
    publish_service.run_publish(factory, run_id, "c1", FakeDocker(), ctfd)
    db.expire_all()
    assert db.scalar(select(Challenge)).ctfd_id == 12 and ctfd.created[0]["type"] == "dynamic_iac"


@pytest.mark.parametrize("start_id,missing", [(None, False), (7, True)])
def test_created_id_survives_set_tags_failure(db, start_id, missing):
    challenge_service.create_challenge(db, "c1", "php", "C")
    ch = db.scalar(select(Challenge))
    ch.ctfd_id = start_id
    db.commit()
    run1 = publish_service.start_run(db, "c1")
    publish_service.run_publish(factory, run1, "c1", FakeDocker(), FakeCtfd(missing=missing, tags_fail=True))
    db.expire_all()
    assert db.get(PublishRun, run1).status == "failed"
    assert (ch.ctfd_id, ch.published_hash) == (12, None)
    run2 = publish_service.start_run(db, "c1")
    ctfd = FakeCtfd()
    publish_service.run_publish(factory, run2, "c1", FakeDocker(), ctfd)
    db.expire_all()
    assert db.get(PublishRun, run2).status == "succeeded"
    assert ctfd.updated and not ctfd.created and ch.published_hash


@pytest.fixture
def api(client, db):
    client.headers.update(bearer(login(client).json()["token"]))
    app.dependency_overrides[deps.get_docker_ops] = lambda: FakeDocker()
    app.dependency_overrides[deps.get_ctfd_client] = lambda: FakeCtfd()
    yield client
    app.dependency_overrides.clear()


def test_publish_route_and_conflict(api, db):
    api.post("/challenges", json={"slug": "c1", "template": "php", "name": "C"})
    r = api.post("/challenges/c1/publish")
    assert r.status_code == 200
    run = api.get(f"/publish-runs/{r.json()['run_id']}").json()
    assert run["status"] == "succeeded" and run["finished_at"] and run["created_at"]
    assert api.get("/publish-runs/999").status_code == 404
    db.add(PublishRun(challenge_id=db.scalar(select(Challenge.id)), status="running"))
    db.commit()
    assert api.post("/challenges/c1/publish").status_code == 409
    assert api.post("/challenges/nope/publish").status_code == 404


def test_fail_interrupted(db):
    challenge_service.create_challenge(db, "c1", "php", "C")
    run_id = publish_service.start_run(db, "c1")
    publish_service.fail_interrupted(db)
    db.expire_all()
    run = db.get(PublishRun, run_id)
    assert run.status == "failed" and "restart" in run.log and run.finished_at


def test_delete_removes_ctfd_challenge(api, db):
    api.post("/challenges", json={"slug": "c1", "template": "php", "name": "C"})
    db.scalar(select(Challenge)).ctfd_id = 5
    db.commit()
    fake = FakeCtfd()
    app.dependency_overrides[deps.get_ctfd_client] = lambda: fake
    assert api.delete("/challenges/c1").status_code == 200
    assert fake.deleted == [5]


def test_delete_refused_while_publish_running(api, db):
    api.post("/challenges", json={"slug": "c1", "template": "php", "name": "C"})
    db.add(PublishRun(challenge_id=db.scalar(select(Challenge.id)), status="running"))
    db.commit()
    assert api.delete("/challenges/c1").status_code == 409
    assert api.get("/challenges/c1").status_code == 200


def test_a_publish_started_during_a_delete_finds_nothing(api, db):
    api.post("/challenges", json={"slug": "c1", "template": "php", "name": "C"})
    db.scalar(select(Challenge)).ctfd_id = 5
    db.commit()
    started = []

    def start_publish():
        with factory() as other:
            try:
                started.append(publish_service.start_run(other, "c1"))
            except NotFound:
                started.append("not found")

    class StartsAPublish(FakeCtfd):
        def delete_challenge(self, cid):
            self.publish = threading.Thread(target=start_publish)
            self.publish.start()
            self.publish.join(timeout=1)  # long enough to finish, unless the row lock holds it back
            super().delete_challenge(cid)

    ctfd = StartsAPublish()
    app.dependency_overrides[deps.get_ctfd_client] = lambda: ctfd
    assert api.delete("/challenges/c1").status_code == 200
    ctfd.publish.join(timeout=10)
    assert started == ["not found"]  # a run would re-create the deleted challenge on CTFd


def test_ctfd_payload_mana_cost(db):
    challenge_service.create_challenge(db, "p", "php", "P")
    meta = challenge_service.meta_of(db.scalar(select(Challenge)))
    assert publish_service.ctfd_payload(meta, "ref", {}, 1)["mana_cost"] == 0
    meta.instance.mana = 2
    assert publish_service.ctfd_payload(meta, "ref", {}, 1)["mana_cost"] == 2


def test_publish_sends_current_position(db):
    challenge_service.create_challenge(db, "a", "php", "A")
    challenge_service.create_challenge(db, "b", "php", "B")
    ch = db.scalar(select(Challenge).where(Challenge.slug == "b"))
    ch.position = 7
    db.commit()
    run = publish_service.start_run(db, "b")
    ctfd = FakeCtfd()
    publish_service.run_publish(factory, run, "b", FakeDocker(), ctfd)
    assert ctfd.created[0]["position"] == 7


def test_position_push_failure_keeps_run_succeeded(db):
    challenge_service.create_challenge(db, "c1", "php", "C")
    run = publish_service.start_run(db, "c1")
    ctfd = FakeCtfd()
    ctfd.position_fail = True
    publish_service.run_publish(factory, run, "c1", FakeDocker(), ctfd)
    db.expire_all()
    r = db.get(PublishRun, run)
    assert r.status == "succeeded" and "warning: could not push CTFd positions" in r.log


def _nexus_settings(monkeypatch, tmp_path, env, creds=None):
    if creds is not None:
        (tmp_path / "nexus.credentials").write_text(creds)
    stub = dataclasses.replace(publish_service.get_settings(), nexus_env=env, secrets_dir=str(tmp_path))
    monkeypatch.setattr(publish_service, "get_settings", lambda: stub)


def _publish(db, leak=()):
    challenge_service.create_challenge(db, "c1", "php", "C")
    run_id = publish_service.start_run(db, "c1")
    docker = FakeDocker()
    docker.leak = list(leak)
    publish_service.run_publish(factory, run_id, "c1", docker, FakeCtfd())
    db.expire_all()
    return db.get(PublishRun, run_id), docker


def test_build_log_has_no_credentials(db, monkeypatch, tmp_path):
    _nexus_settings(monkeypatch, tmp_path, {"NEXUS_PYPI_URL": "https://nexus.example/pypi/simple"},
                    "NEXUS_USER=u\nNEXUS_PASSWORD=s3cret\n")
    run, docker = _publish(db)
    assert run.status == "succeeded" and "s3cret" not in run.log
    assert "no Nexus credentials found" not in run.log and set(docker.secrets) == ALL_SECRET_IDS


def test_build_output_is_masked(db, monkeypatch, tmp_path):
    _nexus_settings(monkeypatch, tmp_path, {"NEXUS_PYPI_URL": "https://n.example/pypi/simple"},
                    "NEXUS_USER=u@x\nNEXUS_PASSWORD=p:w\n")
    auth = nexus_util.basic_auth(("u@x", "p:w"))
    run, _ = _publish(db, ["fetch https://u%40x:p%3Aw@n.example/pypi/simple", "bad password p:w here",
                           f"Authorization: Basic {auth}", "user u@x wrote /dev/null"])
    assert run.status == "succeeded" and "p%3Aw" not in run.log and "p:w" not in run.log and auth not in run.log
    assert "https://u%40x:***@n.example/pypi/simple" in run.log and "Authorization: Basic ***" in run.log
    assert "user u@x wrote /dev/null" in run.log


def test_unused_bad_credentials_do_not_fail_publish(db, monkeypatch, tmp_path):
    _nexus_settings(monkeypatch, tmp_path, {}, "garbage\n")
    run, _ = _publish(db)
    assert run.status == "succeeded"


def test_missing_credentials_logs_notice(db, monkeypatch, tmp_path):
    _nexus_settings(monkeypatch, tmp_path, {"NEXUS_PYPI_URL": "https://nexus.example/pypi/simple"})
    run, _ = _publish(db)
    assert run.status == "succeeded" and "no Nexus credentials found" in run.log


def test_build_gets_company_proxy(db, monkeypatch, proxy_files):
    stub = proxy_files(publish_service.get_settings(), upstream_https_proxy="http://p:3128", upstream_no_proxy="n")
    monkeypatch.setattr(publish_service, "get_settings", lambda: stub)
    _, docker = _publish(db)
    assert docker.proxy_env == {"http_proxy": "", "https_proxy": "http://p:3128", "no_proxy": "n"}


def test_build_gets_proxy_secrets(db, monkeypatch, proxy_files):
    stub = proxy_files(dataclasses.replace(publish_service.get_settings(), git_ssl_no_verify="true"),
                       upstream_https_proxy="http://p.example:3128", upstream_no_proxy="n.example")
    monkeypatch.setattr(publish_service, "get_settings", lambda: stub)
    _, docker = _publish(db)
    assert set(docker.secrets) == ALL_SECRET_IDS
    assert docker.secret_values["https_proxy"] == "http://p.example:3128"
    assert docker.secret_values["no_proxy"] == "n.example" and docker.secret_values["git_ssl_no_verify"] == "true"


@pytest.mark.parametrize("setting", ["upstream_http_proxy", "upstream_https_proxy"])
def test_proxy_login_is_masked(db, monkeypatch, proxy_files, setting):
    stub = proxy_files(publish_service.get_settings(), **{setting: "http://u:pr0xy%40pw@p.example:3128"})
    monkeypatch.setattr(publish_service, "get_settings", lambda: stub)
    auth = base64.b64encode(b"u:pr0xy@pw").decode()
    run, _ = _publish(db, ["via http://u:pr0xy%40pw@p.example:3128", "password pr0xy@pw", f"Proxy-Authorization: Basic {auth}"])
    assert run.status == "succeeded"
    assert "pr0xy" not in run.log and auth not in run.log
    assert "http://u:***@p.example:3128" in run.log


@pytest.mark.parametrize("url", ["http://u:pr0xy＠pw@p.example:3128", "http://u:pr0xy#pw@p.example:3128"])
def test_unparseable_proxy_login_never_reaches_the_log(db, monkeypatch, proxy_files, url):
    stub = proxy_files(publish_service.get_settings(), upstream_https_proxy=url)
    monkeypatch.setattr(publish_service, "get_settings", lambda: stub)
    run, _ = _publish(db, [f"fatal: unable to access 'https://github.com/x.git/': Unsupported proxy syntax in '{url}'"])
    assert "pr0xy" not in run.log


@pytest.mark.parametrize("url, secret, notes", [
    ("http://u:pr0xy@p.example:3128", "", 1),
    ("http://p.example:3128", "http://p.example:3128", 0),
])
def test_build_secrets_never_carry_the_proxy_login(db, monkeypatch, proxy_files, url, secret, notes):
    stub = proxy_files(publish_service.get_settings(), upstream_https_proxy=url)
    monkeypatch.setattr(publish_service, "get_settings", lambda: stub)
    run, docker = _publish(db)
    assert docker.secret_values["https_proxy"] == secret
    assert run.log.count("proxy URL has a login") == notes
    assert "pr0xy" not in run.log


def test_proxy_form_containing_nexus_form_is_fully_masked(db, monkeypatch, tmp_path, proxy_files):
    _nexus_settings(monkeypatch, tmp_path, {"NEXUS_PYPI_URL": "https://nexus.example/pypi/simple"},
                    "NEXUS_USER=u\nNEXUS_PASSWORD=s3cret\n")
    stub = proxy_files(publish_service.get_settings(), upstream_https_proxy="http://alice:s3cretTAIL@p.example:3128")
    monkeypatch.setattr(publish_service, "get_settings", lambda: stub)
    run, _ = _publish(db, ["via http://alice:s3cretTAIL@p.example:3128"])
    assert run.status == "succeeded" and "TAIL" not in run.log and "s3cret" not in run.log


def test_no_nexus_no_notice(db, monkeypatch, tmp_path):
    _nexus_settings(monkeypatch, tmp_path, {})
    run, docker = _publish(db)
    assert run.status == "succeeded" and "no Nexus credentials found" not in run.log
    assert set(docker.secrets) == ALL_SECRET_IDS


def test_bad_credentials_fail_publish(db, monkeypatch, tmp_path):
    _nexus_settings(monkeypatch, tmp_path, {"NEXUS_PYPI_URL": "https://nexus.example/pypi/simple"},
                    "NEXUS_USER=u\nNEXUS_PASSWORD=\n")
    run, _ = _publish(db)
    assert run.status == "failed" and "NEXUS_PASSWORD" in run.log
