"""add mcp oauth metadata

Revision ID: 0011
Revises: 0010
Create Date: 2026-12-02

"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0011"
down_revision: str | None = "0010"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # M15: discovered endpoints, client id and redirect uri. Never secrets.
    op.add_column(
        "mcp_server",
        sa.Column(
            "oauth_metadata",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'{}'::jsonb"),
            nullable=False,
        ),
    )


def downgrade() -> None:
    op.drop_column("mcp_server", "oauth_metadata")
