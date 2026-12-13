from sqlalchemy import func, select, update
from sqlalchemy.orm import Session

from app.models import PublishBatch, PublishBatchItem


def add_running(db: Session, entries: list[tuple[int, str, str]]) -> PublishBatch:
    batch = PublishBatch(status="running")
    db.add(batch)
    db.flush()
    for position, (challenge_id, slug, name) in enumerate(entries):
        db.add(PublishBatchItem(
            batch_id=batch.id, challenge_id=challenge_id, slug=slug, name=name, position=position, status="waiting"))
    db.flush()
    return batch


def any_running(db: Session) -> bool:
    return db.scalar(select(func.count()).select_from(PublishBatch).where(PublishBatch.status == "running")) > 0


def get(db: Session, batch_id: int) -> PublishBatch | None:
    return db.get(PublishBatch, batch_id)


def latest(db: Session) -> PublishBatch | None:
    return db.scalar(select(PublishBatch).order_by(PublishBatch.id.desc()).limit(1))


def get_for_update(db: Session, batch_id: int) -> PublishBatch | None:
    """Same as get but takes a row lock held until the caller's transaction ends."""
    return db.scalar(select(PublishBatch).where(PublishBatch.id == batch_id).with_for_update().execution_options(populate_existing=True))


def items_of(db: Session, batch_id: int) -> list[PublishBatchItem]:
    rows = db.scalars(
        select(PublishBatchItem)
        .where(PublishBatchItem.batch_id == batch_id)
        .order_by(PublishBatchItem.position)
    )
    return list(rows)


def next_waiting(db: Session, batch_id: int) -> PublishBatchItem | None:
    return db.scalar(
        select(PublishBatchItem)
        .where(PublishBatchItem.batch_id == batch_id, PublishBatchItem.status == "waiting")
        .order_by(PublishBatchItem.position)
        .limit(1)
    )


def set_item(db: Session, item_id: int, status: str, note: str | None = None) -> None:
    db.execute(update(PublishBatchItem).where(PublishBatchItem.id == item_id).values(status=status, note=note))


def set_run(db: Session, item_id: int, run_id: int) -> None:
    db.execute(update(PublishBatchItem).where(PublishBatchItem.id == item_id).values(run_id=run_id))


def end(db: Session, batch: PublishBatch, status: str) -> None:
    batch.status = status
    batch.finished_at = func.now()


def cancel_waiting(db: Session, batch_id: int) -> None:
    db.execute(
        update(PublishBatchItem)
        .where(PublishBatchItem.batch_id == batch_id, PublishBatchItem.status == "waiting")
        .values(status="cancelled")
    )


def interrupt_running(db: Session, batch_id: int | None = None) -> None:
    """End every running batch as interrupted, or only batch_id when given."""
    running = [PublishBatch.status == "running"]
    if batch_id is not None:
        running.append(PublishBatch.id == batch_id)
    running_batches = select(PublishBatch.id).where(*running)
    db.execute(
        update(PublishBatchItem)
        .where(PublishBatchItem.batch_id.in_(running_batches), PublishBatchItem.status == "running")
        .values(status="failed", note="interrupted")
    )
    db.execute(
        update(PublishBatchItem)
        .where(PublishBatchItem.batch_id.in_(running_batches), PublishBatchItem.status == "waiting")
        .values(status="cancelled")
    )
    # last: the two item updates find their batches by this running status
    db.execute(
        update(PublishBatch)
        .where(*running)
        .values(status="interrupted", finished_at=func.now())
    )
