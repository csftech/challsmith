from sqlalchemy import select

from app.models import PublishBatchItem, PublishRun
from app.repositories import challenge_repository, publish_batch_repository
from app.services import challenge_service


def seed(db, *slugs):
    for slug in slugs:
        challenge_service.create_challenge(db, slug, "php", slug.upper())
    return [challenge_repository.get_by_slug(db, slug) for slug in slugs]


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
