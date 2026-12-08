"""Auditable review submissions and immutable task revisions."""
from alembic import op
import sqlalchemy as sa

revision = "0002_review_decisions"
down_revision = "0001_initial"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "review_decisions",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("task_id", sa.String(36), sa.ForeignKey("agent_tasks.id"), nullable=False),
        sa.Column("revision_task_id", sa.String(36), sa.ForeignKey("agent_tasks.id"), nullable=False),
        sa.Column("reviewer", sa.String(120), nullable=False),
        sa.Column("submission_json", sa.Text(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_review_decisions_task_id", "review_decisions", ["task_id"])
    op.create_index("ix_review_decisions_revision_task_id", "review_decisions", ["revision_task_id"])


def downgrade():
    op.drop_table("review_decisions")
