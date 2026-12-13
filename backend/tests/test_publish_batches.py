import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select, text
from sqlalchemy.exc import OperationalError

from app.main import app
from app.models import PublishBatchItem, PublishRun
from app.repositories import challenge_repository, publish_batch_repository, publish_run_repository, setting_repository
from app.services import challenge_service, cleanup_service, publish_batch_service, publish_service
from app.services.errors import BadRequest, Conflict, NotFound
from test_auth import admin_env  # noqa: F401  (fixture reused)
from test_publish import FakeCtfd, FakeDocker, api, factory  # noqa: F401  (api fixture reused)


def seed(db, *slugs):
    for slug in slugs:
        challenge_service.create_challenge(db, slug, "php", slug.upper())
    return [challenge_repository.get_by_slug(db, slug) for slug in slugs]


class FailFor(FakeDocker):
    """Fails only the builds of the given slugs."""

    def __init__(self, *slugs):
        super().__init__()
        self.slugs = slugs

    def build(self, context_dir, tag, log, secrets=None, proxy_env=None):
        self.fail_build = any(f"/{slug}-app:" in tag for slug in self.slugs)
        super().build(context_dir, tag, log, secrets, proxy_env)


def builds(docker):
    return [call[1] for call in docker.calls if call[0] == "build"]


def publish_now(db, slug):
    run_id = publish_service.start_run(db, slug)
    publish_service.run_publish(factory, run_id, slug, FakeDocker(), FakeCtfd())


def run(db, slugs, docker=None, ctfd=None):
    batch_id = publish_batch_service.create_batch(db, slugs)
    publish_batch_service.run_batch(factory, batch_id, docker or FakeDocker(), ctfd or FakeCtfd())
    return batch_id


def latest(db):
    db.expire_all()
    return publish_batch_service.latest(db)


def items(db):
    return [(i["slug"], i["status"], i["note"]) for i in latest(db)["items"]]


def test_no_batch_yet(db):
    assert publish_batch_repository.latest(db) is None
    assert not publish_batch_repository.any_running(db)


def test_batch_round_trip(db):
    a, b = seed(db, "a", "b")
    batch = publish_batch_repository.add_running(db, [(b.id, "b", "B"), (a.id, "a", "A")])
    db.commit()
    assert publish_batch_repository.latest(db).id == batch.id
    assert (batch.status, batch.cancel_requested, batch.finished_at) == ("running", False, None)
    assert publish_batch_repository.any_running(db)
    rows = [(i.slug, i.name, i.position, i.status, i.note, i.run_id) for i in publish_batch_repository.items_of(db, batch.id)]
    assert rows == [("b", "B", 0, "waiting", None, None), ("a", "A", 1, "waiting", None, None)]
    assert publish_batch_repository.next_waiting(db, batch.id).slug == "b"


def test_deleting_a_challenge_keeps_its_item(db):
    (a,) = seed(db, "a")
    publish_run = PublishRun(challenge_id=a.id, status="failed")
    db.add(publish_run)
    batch = publish_batch_repository.add_running(db, [(a.id, "a", "A")])
    item = publish_batch_repository.items_of(db, batch.id)[0]
    publish_batch_repository.set_run(db, item.id, publish_run.id)
    publish_batch_repository.set_item(db, item.id, "failed")
    db.commit()
    challenge_repository.delete_challenge(db, a)  # the database also deletes its publish runs
    db.commit()
    db.expire_all()
    item = db.scalar(select(PublishBatchItem))
    assert (item.challenge_id, item.run_id, item.slug, item.name, item.status) == (None, None, "a", "A", "failed")


def test_create_keeps_the_order_and_the_first_of_each_slug(db):
    seed(db, "a", "b")
    publish_batch_service.create_batch(db, ["b", "a", "b"])
    assert not db.in_transaction()  # the request's session stays idle while the runner works
    batch = latest(db)
    assert (batch["status"], batch["cancel_requested"]) == ("running", False)
    assert [(i["slug"], i["name"], i["status"], i["note"], i["run_id"]) for i in batch["items"]] == [
        ("b", "B", "waiting", None, None), ("a", "A", "waiting", None, None)]


def test_publishes_in_order_skips_up_to_date_and_goes_on_after_a_failure(db):
    seed(db, "a", "b", "c")
    publish_now(db, "a")
    docker = FailFor("b")
    run(db, ["b", "a", "c"], docker)
    assert items(db) == [("b", "failed", None), ("a", "skipped", "up_to_date"), ("c", "succeeded", None)]
    tags = builds(docker)
    assert len(tags) == 2 and "/b-app:" in tags[0] and "/c-app:" in tags[1]
    batch = latest(db)
    b_run, a_run, c_run = (i["run_id"] for i in batch["items"])
    assert batch["status"] == "finished" and a_run is None and b_run < c_run
    assert "boom" in db.get(PublishRun, b_run).log


def test_waits_for_a_single_publish_of_the_same_challenge(db, monkeypatch):
    seed(db, "a")
    single = publish_service.start_run(db, "a")
    batch_id = publish_batch_service.create_batch(db, ["a"])
    waits = []

    def single_publish_ends():
        waits.append(1)
        publish_service.run_publish(factory, single, "a", FakeDocker(), FakeCtfd())

    monkeypatch.setattr(publish_batch_service, "_wait", single_publish_ends)
    publish_batch_service.run_batch(factory, batch_id, FakeDocker(), FakeCtfd())
    assert waits == [1]
    assert items(db) == [("a", "skipped", "up_to_date")]  # judged only after the single publish ended


def test_a_single_publish_that_wins_the_race_is_waited_for(db, monkeypatch):
    seed(db, "a")
    real = publish_service.start_run
    calls = []
    waits = []

    def raced(session, slug):
        calls.append(slug)
        if len(calls) == 1:
            raise Conflict("a publish is already running for this challenge", code="publish_running")
        return real(session, slug)

    monkeypatch.setattr(publish_service, "start_run", raced)
    monkeypatch.setattr(publish_batch_service, "_wait", lambda: waits.append(1))
    run(db, ["a"])
    assert calls == ["a", "a"] and waits == [1]
    assert items(db) == [("a", "succeeded", None)]


def test_waits_without_holding_the_gate_or_the_challenge_lock(db, monkeypatch):
    # waiting with them held would block cleanups, other publishes and the single publish being waited for
    seed(db, "a")
    single = publish_service.start_run(db, "a")
    batch_id = publish_batch_service.create_batch(db, ["a"])
    real_get_running = publish_run_repository.get_running
    checks = []
    gate_free = []

    def first_check_misses_it(session, ch):  # so the refusal comes from start_run, which holds both locks
        checks.append(1)
        return None if len(checks) == 1 else real_get_running(session, ch)

    def wait():
        with factory() as s:
            got_gate = s.scalar(select(func.pg_try_advisory_xact_lock(cleanup_service.GATE)))
            gate_free.append(got_gate)
            s.execute(text("SET LOCAL lock_timeout = '1s'"))  # fail fast instead of hanging on a held row lock
            challenge_repository.get_by_slug_for_update(s, "a")
        publish_service.run_publish(factory, single, "a", FakeDocker(), FakeCtfd())

    monkeypatch.setattr(publish_run_repository, "get_running", first_check_misses_it)
    monkeypatch.setattr(publish_batch_service, "_wait", wait)
    publish_batch_service.run_batch(factory, batch_id, FakeDocker(), FakeCtfd())
    assert len(checks) >= 2 and gate_free == [True]  # start_run made its own check and refused
    assert items(db) == [("a", "skipped", "up_to_date")]


def test_create_rejects_an_unknown_slug(db):
    seed(db, "a")
    with pytest.raises(BadRequest) as e:
        publish_batch_service.create_batch(db, ["a", "nope"])
    assert e.value.code == "unknown_challenge" and "nope" not in str(e.value.detail)
    assert latest(db) is None


def test_create_refused_while_a_batch_runs(db):
    seed(db, "a")
    publish_batch_service.create_batch(db, ["a"])
    with pytest.raises(Conflict) as e:
        publish_batch_service.create_batch(db, ["a"])
    assert e.value.code == "batch_running"


def test_create_refused_while_cleaning(db):
    seed(db, "a")
    cleanup_service.begin(db)
    with pytest.raises(Conflict) as e:
        publish_batch_service.create_batch(db, ["a"])
    assert e.value.code == "cleanup_running"
    assert latest(db) is None


def test_modified_while_waiting_is_published(db):
    (a,) = seed(db, "a")
    publish_now(db, "a")
    batch_id = publish_batch_service.create_batch(db, ["a"])
    challenge_service.put_files(db, a, {"services/app/note.txt": b"note"})
    publish_batch_service.run_batch(factory, batch_id, FakeDocker(), FakeCtfd())
    assert items(db) == [("a", "succeeded", None)]


def test_missing_on_ctfd_is_published_again(db):
    seed(db, "a")
    publish_now(db, "a")
    challenge_repository.update_by_slug(db, "a", {"ctfd_id": 7})  # FakeCtfd lists only 12
    db.commit()
    ctfd = FakeCtfd(missing=True)
    run(db, ["a"], ctfd=ctfd)
    assert items(db) == [("a", "succeeded", None)]
    assert ctfd.created


def test_deleted_while_waiting_is_skipped(db):
    _, b = seed(db, "a", "b")
    batch_id = publish_batch_service.create_batch(db, ["a", "b"])
    challenge_repository.delete_challenge(db, b)
    db.commit()
    publish_batch_service.run_batch(factory, batch_id, FakeDocker(), FakeCtfd())
    assert items(db) == [("a", "succeeded", None), ("b", "skipped", "deleted")]
    assert latest(db)["items"][1]["name"] == "B"


def test_deleted_at_its_turn_is_skipped(db, monkeypatch):
    seed(db, "a")

    def gone(session, slug):
        raise NotFound("challenge not found")

    monkeypatch.setattr(publish_service, "start_run", gone)
    run(db, ["a"])
    assert items(db) == [("a", "skipped", "deleted")]


def test_renamed_while_waiting_is_published_under_its_new_slug(db):
    (a,) = seed(db, "a")
    batch_id = publish_batch_service.create_batch(db, ["a"])
    renamed = challenge_service.meta_of(a).model_copy(update={"slug": "a2"})
    challenge_service.update_meta(db, "a", renamed, False)
    docker = FakeDocker()
    publish_batch_service.run_batch(factory, batch_id, docker, FakeCtfd())
    assert items(db) == [("a", "succeeded", None)]  # the item keeps the slug it was queued under
    assert "/a2-app:" in builds(docker)[0]


def rename(session, slug, new_slug):
    meta = challenge_service.meta_of(challenge_repository.get_by_slug(session, slug))
    challenge_service.update_meta(session, slug, meta.model_copy(update={"slug": new_slug}), False)


def renames_at_its_turn(*renames):
    """An _up_to_date that makes the renames from another session on its first call, then says publish."""
    done = []

    def renaming(session, ch, ctfd):
        if not done:
            done.append(1)
            with factory() as other:
                for slug, new_slug in renames:
                    rename(other, slug, new_slug)
        return False

    return renaming


def test_a_slug_swap_at_its_turn_still_publishes_the_queued_challenge(db, monkeypatch):
    a, _ = seed(db, "a", "b")
    a_id = a.id
    monkeypatch.setattr(publish_batch_service, "_up_to_date", renames_at_its_turn(("a", "c"), ("b", "a")))
    docker = FakeDocker()
    run(db, ["a"], docker)
    assert db.scalar(select(PublishRun.challenge_id)) == a_id
    tags = builds(docker)
    assert len(tags) == 1 and "/c-app:" in tags[0]  # b, now called a, is not built
    assert items(db) == [("a", "succeeded", None)]


def test_a_rename_at_its_turn_publishes_the_new_slug(db, monkeypatch):
    seed(db, "a")
    monkeypatch.setattr(publish_batch_service, "_up_to_date", renames_at_its_turn(("a", "c")))
    docker = FakeDocker()
    run(db, ["a"], docker)
    assert items(db) == [("a", "succeeded", None)]
    assert "/c-app:" in builds(docker)[0]


def test_an_unexpected_error_fails_the_item_and_the_batch_goes_on(db, monkeypatch):
    seed(db, "a", "b")
    real = publish_service.start_run

    def bug_for_a(session, slug):
        if slug == "a":
            raise RuntimeError("bug")
        return real(session, slug)

    monkeypatch.setattr(publish_service, "start_run", bug_for_a)
    run(db, ["a", "b"])
    assert items(db) == [("a", "failed", "error"), ("b", "succeeded", None)]
    batch = latest(db)
    assert batch["status"] == "finished" and "bug" not in str(batch)


def fail_with_a_database_error(*args):
    raise OperationalError("UPDATE publish_batch_items", {}, Exception("connection lost"))


def test_a_database_error_linking_the_run_still_publishes_it(db, monkeypatch):
    seed(db, "a")
    monkeypatch.setattr(publish_batch_repository, "set_run", fail_with_a_database_error)
    run(db, ["a"])
    assert not publish_run_repository.any_running(db)  # a run left running blocks this challenge until a restart
    assert not publish_batch_repository.any_running(db)
    assert items(db) == [("a", "succeeded", None)]


def test_a_database_error_in_the_runner_ends_the_batch(db, monkeypatch):
    seed(db, "a", "b")
    real = publish_batch_repository.set_item

    def result_write_fails(session, item_id, status, note=None):
        if status != "running":  # the write of an item's result, not its claim
            fail_with_a_database_error()
        real(session, item_id, status, note)

    monkeypatch.setattr(publish_batch_repository, "set_item", result_write_fails)
    with pytest.raises(OperationalError):
        run(db, ["a", "b"])
    assert latest(db)["status"] == "interrupted"  # a running batch would refuse cleanups and new batches
    assert items(db) == [("a", "failed", "interrupted"), ("b", "cancelled", None)]


class CancelDuringBuild(FakeDocker):
    """Cancels the batch from another session while its first build runs, and notes the statuses that left."""

    def __init__(self, batch_id):
        super().__init__()
        self.batch_id, self.seen = batch_id, None

    def build(self, context_dir, tag, log, secrets=None, proxy_env=None):
        if self.seen is None:
            with factory() as other:
                publish_batch_service.cancel(other, self.batch_id)
                self.seen = [i["status"] for i in publish_batch_service.latest(other)["items"]]
        super().build(context_dir, tag, log, secrets, proxy_env)


def test_cancel_marks_waiting_items_at_once_and_lets_the_running_one_finish(db):
    seed(db, "a", "b", "c")
    batch_id = publish_batch_service.create_batch(db, ["a", "b", "c"])
    docker = CancelDuringBuild(batch_id)
    publish_batch_service.run_batch(factory, batch_id, docker, FakeCtfd())
    assert docker.seen == ["running", "cancelled", "cancelled"]
    assert items(db) == [("a", "succeeded", None), ("b", "cancelled", None), ("c", "cancelled", None)]
    assert (latest(db)["status"], latest(db)["cancel_requested"]) == ("cancelled", True)


def test_cancel_during_the_last_item_still_ends_cancelled(db):
    seed(db, "a")
    batch_id = publish_batch_service.create_batch(db, ["a"])
    publish_batch_service.run_batch(factory, batch_id, CancelDuringBuild(batch_id), FakeCtfd())
    assert items(db) == [("a", "succeeded", None)]
    assert latest(db)["status"] == "cancelled"


def test_cancel_after_the_end_changes_nothing(db):
    seed(db, "a")
    batch_id = run(db, ["a"])
    publish_batch_service.cancel(db, batch_id)
    assert (latest(db)["status"], latest(db)["cancel_requested"]) == ("finished", False)
    with pytest.raises(NotFound) as e:
        publish_batch_service.cancel(db, batch_id + 1)
    assert e.value.code == "publish_batch_not_found"


def test_cancel_while_waiting_for_a_single_publish(db, monkeypatch):
    seed(db, "a", "b")
    publish_service.start_run(db, "a")  # a single publish that never ends in this test
    batch_id = publish_batch_service.create_batch(db, ["a", "b"])
    waits = []

    def cancel_instead_of_waiting():
        waits.append(1)
        assert len(waits) < 5, "the wait loop ignores the cancel"
        with factory() as other:
            publish_batch_service.cancel(other, batch_id)

    monkeypatch.setattr(publish_batch_service, "_wait", cancel_instead_of_waiting)
    publish_batch_service.run_batch(factory, batch_id, FakeDocker(), FakeCtfd())
    assert items(db) == [("a", "cancelled", None), ("b", "cancelled", None)]
    assert latest(db)["status"] == "cancelled"


def test_cleanup_and_rebuild_refused_between_two_items(db):
    seed(db, "a")
    publish_batch_service.create_batch(db, ["a"])  # running with no publish run: the gap between two items
    with pytest.raises(Conflict) as e:
        cleanup_service.begin(db)  # the cleanup and the scenario rebuild both start here
    assert e.value.code == "publish_running"
    assert setting_repository.get(db, cleanup_service.MARK) is None
    with pytest.raises(Conflict):
        cleanup_service.refuse_if_publishing(db)  # the image list the Cleanup page loads first


def test_startup_interrupts_a_running_batch(db):
    seed(db, "a", "b")
    batch_id = publish_batch_service.create_batch(db, ["a", "b"])
    first = publish_batch_repository.next_waiting(db, batch_id)
    publish_batch_repository.set_item(db, first.id, "running")
    db.commit()
    with TestClient(app):
        pass
    assert items(db) == [("a", "failed", "interrupted"), ("b", "cancelled", None)]
    assert latest(db)["status"] == "interrupted"


def make(api, *slugs):
    for slug in slugs:
        api.post("/challenges", json={"slug": slug, "template": "php", "name": slug.upper()})


def test_batch_routes_need_a_session(client):
    assert client.post("/publish-batches", json={"slugs": ["a"]}).status_code == 401
    assert client.get("/publish-batches/latest").status_code == 401
    assert client.post("/publish-batches/1/cancel").status_code == 401


def test_latest_is_null_before_any_batch(api):
    r = api.get("/publish-batches/latest")
    assert r.status_code == 200 and r.json() is None


def test_post_runs_the_batch(api):
    make(api, "a", "b")
    r = api.post("/publish-batches", json={"slugs": ["b", "a"]})
    assert r.status_code == 200
    batch = api.get("/publish-batches/latest").json()
    assert batch["id"] == r.json()["batch_id"] and batch["status"] == "finished"
    assert [(i["slug"], i["name"], i["status"]) for i in batch["items"]] == [("b", "B", "succeeded"), ("a", "A", "succeeded")]
    assert api.get(f"/publish-runs/{batch['items'][0]['run_id']}").json()["status"] == "succeeded"


@pytest.mark.parametrize("body", [{}, {"slugs": []}, {"slugs": "a"}, {"slugs": [1]}, {"slugs": ["a"] * 2001},
                                  {"slugs": ["a"], "extra": 1}])
def test_post_rejects_a_bad_body(api, body):
    make(api, "a")
    assert api.post("/publish-batches", json=body).status_code == 422
    assert api.get("/publish-batches/latest").json() is None


def test_post_with_a_deleted_challenge_starts_nothing(api):
    make(api, "a")
    r = api.post("/publish-batches", json={"slugs": ["a", "gone"]})
    assert r.status_code == 400 and r.json()["code"] == "unknown_challenge"
    assert api.get("/publish-batches/latest").json() is None


def test_post_conflicts(api, db):
    make(api, "a")
    cleanup_service.begin(db)
    r = api.post("/publish-batches", json={"slugs": ["a"]})
    assert r.status_code == 409 and r.json()["code"] == "cleanup_running"
    cleanup_service.end(db)
    publish_batch_service.create_batch(db, ["a"])
    r = api.post("/publish-batches", json={"slugs": ["a"]})
    assert r.status_code == 409 and r.json()["code"] == "batch_running"


def test_cancel_route(api, db):
    make(api, "a")
    batch_id = publish_batch_service.create_batch(db, ["a"])
    assert api.post(f"/publish-batches/{batch_id}/cancel").json() == {"ok": True}
    batch = api.get("/publish-batches/latest").json()
    assert batch["cancel_requested"] is True and [i["status"] for i in batch["items"]] == ["cancelled"]
    r = api.post(f"/publish-batches/{batch_id + 1}/cancel")
    assert r.status_code == 404 and r.json()["code"] == "publish_batch_not_found"
    assert api.post("/publish-batches/x/cancel").status_code == 422
