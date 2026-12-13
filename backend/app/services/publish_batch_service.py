import logging
import time
from collections.abc import Callable

from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.clients import ctfd_client, docker_client
from app.models import Challenge
from app.repositories import challenge_repository, publish_batch_repository, publish_run_repository
from app.services import challenge_service, cleanup_service, publish_service
from app.services.errors import BadRequest, Conflict, NotFound

WAIT_SECONDS = 2  # between checks while a single publish of the same challenge runs

logger = logging.getLogger(__name__)


def _wait() -> None:
    # a function of its own so that tests can replace the sleep
    time.sleep(WAIT_SECONDS)


def create_batch(db: Session, slugs: list[str]) -> int:
    slugs = list(dict.fromkeys(slugs))  # drops repeats; the first of each slug keeps its place
    cleanup_service.lock_gate(db)
    if cleanup_service.cleanup_running(db):
        db.rollback()
        raise Conflict("a cleanup or a scenario rebuild is running; publish again when it has finished", code="cleanup_running")
    if publish_batch_repository.any_running(db):
        db.rollback()
        raise Conflict("a bulk publish is already running; wait for it to finish", code="batch_running")
    by_slug = {ch.slug: ch for ch in challenge_repository.list_by_slugs(db, slugs)}
    if len(by_slug) != len(slugs):
        db.rollback()
        raise BadRequest("some of the challenges do not exist", code="unknown_challenge")
    chs = [by_slug[slug] for slug in slugs]
    entries = [(ch.id, ch.slug, challenge_service.meta_of(ch).name) for ch in chs]
    try:
        batch = publish_batch_repository.add_running(db, entries)
        batch_id = batch.id  # read before the commit expires it: reading it after would open a new transaction here
        db.commit()
    except IntegrityError:  # a challenge was deleted after the check above
        db.rollback()
        raise BadRequest("some of the challenges do not exist", code="unknown_challenge")
    return batch_id


def latest(db: Session) -> dict | None:
    batch = publish_batch_repository.latest(db)
    if batch is None:
        return None
    items = [
        {"slug": i.slug, "name": i.name, "status": i.status, "note": i.note, "run_id": i.run_id}
        for i in publish_batch_repository.items_of(db, batch.id)
    ]
    return {"id": batch.id, "status": batch.status, "cancel_requested": batch.cancel_requested, "items": items}


def cancel(db: Session, batch_id: int) -> None:
    batch = publish_batch_repository.get_for_update(db, batch_id)  # the runner claims items under this lock
    if batch is None:
        raise NotFound("bulk publish not found", code="publish_batch_not_found")
    if batch.status == "running":
        batch.cancel_requested = True
        publish_batch_repository.cancel_waiting(db, batch_id)
    db.commit()  # also when the batch had ended: it releases the row lock


def interrupt_running(db: Session) -> None:
    publish_batch_repository.interrupt_running(db)
    db.commit()


def run_batch(
    db_factory: Callable[[], Session],
    batch_id: int,
    docker: docker_client.DockerOps,
    ctfd: ctfd_client.CtfdClient,
) -> None:
    try:
        while True:
            claimed = _claim_next(db_factory, batch_id)
            if claimed is None:
                return
            item_id, challenge_id = claimed
            try:
                status, note = _publish_item(db_factory, batch_id, item_id, challenge_id, docker, ctfd)
            except Exception:
                # the reason goes to the api log only; the batch keeps just the code
                logger.exception("bulk publish %s: item %s failed", batch_id, item_id)
                status, note = "failed", "error"
            with db_factory() as db:
                publish_batch_repository.set_item(db, item_id, status, note)
                db.commit()
    except Exception:
        # the runner's own writes failed: a batch left running would refuse cleanups and new batches until a restart
        logger.exception("bulk publish %s stopped", batch_id)
        with db_factory() as db:
            publish_batch_repository.get_for_update(db, batch_id)  # the batch row before its items, as cancel locks them
            publish_batch_repository.interrupt_running(db, batch_id)
            db.commit()
        raise


def _claim_next(db_factory: Callable[[], Session], batch_id: int) -> tuple[int, int | None] | None:
    """Mark the next waiting item running and return (item id, challenge id); with none left, end the batch."""
    with db_factory() as db:
        batch = publish_batch_repository.get_for_update(db, batch_id)  # a cancel takes this lock too
        item = publish_batch_repository.next_waiting(db, batch_id)
        if item is None:
            status = "cancelled" if batch.cancel_requested else "finished"
            publish_batch_repository.end(db, batch, status)
            db.commit()
            return None
        claimed = (item.id, item.challenge_id)
        publish_batch_repository.set_item(db, item.id, "running")
        db.commit()
        return claimed


def _publish_item(
    db_factory: Callable[[], Session],
    batch_id: int,
    item_id: int,
    challenge_id: int | None,
    docker: docker_client.DockerOps,
    ctfd: ctfd_client.CtfdClient,
) -> tuple[str, str | None]:
    """Publish one item once no single publish of its challenge runs; returns the item's final (status, note)."""
    if challenge_id is None:  # deleted while the item waited
        return "skipped", "deleted"
    while True:
        with db_factory() as db:
            ch = challenge_repository.get(db, challenge_id)  # by id: a rename while queued publishes the new slug
            if ch is None:
                return "skipped", "deleted"
            if publish_run_repository.get_running(db, ch) is None:
                if _up_to_date(db, ch, ctfd):
                    return "skipped", "up_to_date"
                slug = ch.slug
                # start_run's locks in its order, held into start_run so that no rename lands before the run exists
                cleanup_service.lock_gate(db)
                locked = challenge_repository.get_for_update(db, challenge_id)
                if locked is None:
                    return "skipped", "deleted"
                if locked.slug != slug:  # renamed during the checks above: check it again
                    continue
                try:
                    run_id = publish_service.start_run(db, slug)  # same transaction: the gate is re-entrant, the row ours
                    break
                except NotFound:
                    return "skipped", "deleted"
                except Conflict as e:
                    if e.code != "publish_running":  # only a single publish that started first is waited for
                        raise
        _wait()  # outside the session: a refused start_run holds the gate and the challenge row until it closes
        with db_factory() as db:
            if publish_batch_repository.get(db, batch_id).cancel_requested:
                return "cancelled", None
    try:
        with db_factory() as db:
            publish_batch_repository.set_run(db, item_id, run_id)
            db.commit()
    except Exception:
        # the run exists now and must still be published and finished; the item only loses its link to the log
        logger.exception("bulk publish %s: could not link item %s to run %s", batch_id, item_id, run_id)
    publish_service.run_publish(db_factory, run_id, slug, docker, ctfd)
    with db_factory() as db:
        run = publish_run_repository.get(db, run_id)
        if run is None:  # deleted with its challenge
            return "skipped", "deleted"
        return run.status, None


def _up_to_date(db: Session, ch: Challenge, ctfd: ctfd_client.CtfdClient) -> bool:
    current = challenge_service.current_hash(db, ch)
    if challenge_service.status_of(ch, current)["publish"] != "published":
        return False
    # the list shows a challenge gone from CTFd as missing there, and the confirm dialog does not count it as skipped
    try:
        return ch.ctfd_id in ctfd.list_positions()
    except ctfd_client.CtfdError:
        return False  # publish anyway, so the run log shows the CTFd error
