"""publish batches"""
import sqlalchemy as sa
from alembic import op

revision = "0003"
down_revision = "0002"


def upgrade() -> None:
    op.create_table(
        "publish_batches",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("status", sa.String, nullable=False),
        sa.Column("cancel_requested", sa.Boolean, nullable=False, server_default=sa.false()),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("finished_at", sa.DateTime(timezone=True)),
    )
    op.create_table(
        "publish_batch_items",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("batch_id", sa.Integer, sa.ForeignKey("publish_batches.id", ondelete="CASCADE"), nullable=False),
        sa.Column("challenge_id", sa.Integer, sa.ForeignKey("challenges.id", ondelete="SET NULL")),
        sa.Column("slug", sa.String, nullable=False),
        sa.Column("name", sa.String, nullable=False),
        sa.Column("position", sa.Integer, nullable=False),
        sa.Column("status", sa.String, nullable=False),
        sa.Column("note", sa.String),
        sa.Column("run_id", sa.Integer, sa.ForeignKey("publish_runs.id", ondelete="SET NULL")),
    )


def downgrade() -> None:
    op.drop_table("publish_batch_items")
    op.drop_table("publish_batches")
