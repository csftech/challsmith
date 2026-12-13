from datetime import datetime

from sqlalchemy import ForeignKey, false, func
from sqlalchemy.orm import Mapped, mapped_column

from .base import Base, ts


class PublishBatch(Base):
    __tablename__ = "publish_batches"
    id: Mapped[int] = mapped_column(primary_key=True)
    status: Mapped[str]  # running | finished | cancelled | interrupted
    cancel_requested: Mapped[bool] = mapped_column(server_default=false())
    created_at: Mapped[datetime] = ts(server_default=func.now())
    finished_at: Mapped[datetime | None] = ts()


class PublishBatchItem(Base):
    __tablename__ = "publish_batch_items"
    id: Mapped[int] = mapped_column(primary_key=True)
    batch_id: Mapped[int] = mapped_column(ForeignKey("publish_batches.id", ondelete="CASCADE"))
    challenge_id: Mapped[int | None] = mapped_column(ForeignKey("challenges.id", ondelete="SET NULL"))
    slug: Mapped[str]
    name: Mapped[str]
    position: Mapped[int]
    status: Mapped[str]  # waiting | running | succeeded | failed | skipped | cancelled
    note: Mapped[str | None]  # up_to_date | deleted | interrupted | error
    run_id: Mapped[int | None] = mapped_column(ForeignKey("publish_runs.id", ondelete="SET NULL"))
