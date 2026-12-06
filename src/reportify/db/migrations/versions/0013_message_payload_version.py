"""add message payload version

Revision ID: 0013
Revises: 0012
Create Date: 2026-12-06

"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0013"
down_revision: str | None = "0012"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # M39: payload structure changes bump this instead of silently breaking readers.
    # A NOT NULL column with a constant default is a metadata-only change on PG 11+.
    op.add_column(
        "message",
        sa.Column("payload_version", sa.Integer(), server_default="1", nullable=False),
    )


def downgrade() -> None:
    op.drop_column("message", "payload_version")
