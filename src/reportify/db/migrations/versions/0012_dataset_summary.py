"""add dataset snapshot summary

Revision ID: 0012
Revises: 0011
Create Date: 2026-12-06

"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0012"
down_revision: str | None = "0011"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # M36: aggregate-only statistics so a report stays explainable after the data
    # changes. Existing rows keep the empty object — they cannot be backfilled.
    op.add_column(
        "dataset_snapshot",
        sa.Column(
            "summary",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'{}'::jsonb"),
            nullable=False,
        ),
    )


def downgrade() -> None:
    op.drop_column("dataset_snapshot", "summary")
