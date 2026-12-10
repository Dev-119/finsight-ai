"""Record source-document embedding token usage.

Revision ID: 0003_document_embedding_usage
Revises: 0002_source_documents
Create Date: 2026-12-10
"""
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0003_document_embedding_usage"
down_revision: str | None = "0002_source_documents"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "source_documents",
        sa.Column("embedding_tokens", sa.Integer(), server_default="0", nullable=False),
    )


def downgrade() -> None:
    op.drop_column("source_documents", "embedding_tokens")
