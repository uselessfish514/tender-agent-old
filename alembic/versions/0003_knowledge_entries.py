"""Curated knowledge entries for agent1 retrieval.

Older SQLite databases were created by ``Base.metadata.create_all`` without ever being
stamped, so the table may already exist without ``content_sha256``. Handle both shapes:
create on a fresh database, add the missing column on an existing one.
"""
from alembic import op
import sqlalchemy as sa

revision = "0003_knowledge_entries"
down_revision = "0002_review_decisions"
branch_labels = None
depends_on = None

INDEXES = (
    ("ix_knowledge_entries_document_id", ["document_id"], True),
    ("ix_knowledge_entries_category", ["category"], False),
    ("ix_knowledge_entries_status", ["status"], False),
    ("ix_knowledge_entries_content_sha256", ["content_sha256"], False),
)


def upgrade():
    inspector = sa.inspect(op.get_bind())
    if "knowledge_entries" not in inspector.get_table_names():
        op.create_table(
            "knowledge_entries",
            sa.Column("id", sa.String(36), primary_key=True),
            sa.Column("document_id", sa.String(36), sa.ForeignKey("documents.id"), nullable=False),
            sa.Column("title", sa.String(255), nullable=False),
            sa.Column("category", sa.String(32), nullable=False, server_default="other"),
            sa.Column("vendor", sa.String(120), nullable=True),
            sa.Column("product_model", sa.String(200), nullable=True),
            sa.Column("tags", sa.String(500), nullable=False, server_default=""),
            sa.Column("note", sa.Text(), nullable=False, server_default=""),
            sa.Column("source_kind", sa.String(16), nullable=False, server_default="file"),
            sa.Column("status", sa.String(16), nullable=False, server_default="active"),
            sa.Column("priority", sa.Integer(), nullable=False, server_default="0"),
            sa.Column("chunk_count", sa.Integer(), nullable=False, server_default="0"),
            sa.Column("content_sha256", sa.String(64), nullable=True),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        )
        for name, columns, unique in INDEXES:
            op.create_index(name, "knowledge_entries", columns, unique=unique)
        return

    columns = {column["name"] for column in inspector.get_columns("knowledge_entries")}
    if "content_sha256" not in columns:
        op.add_column("knowledge_entries", sa.Column("content_sha256", sa.String(64), nullable=True))
    existing = {index["name"] for index in inspector.get_indexes("knowledge_entries")}
    for name, index_columns, unique in INDEXES:
        if name not in existing:
            op.create_index(name, "knowledge_entries", index_columns, unique=unique)


def downgrade():
    inspector = sa.inspect(op.get_bind())
    if "knowledge_entries" not in inspector.get_table_names():
        return
    columns = {column["name"] for column in inspector.get_columns("knowledge_entries")}
    if "content_sha256" in columns:
        op.drop_column("knowledge_entries", "content_sha256")
