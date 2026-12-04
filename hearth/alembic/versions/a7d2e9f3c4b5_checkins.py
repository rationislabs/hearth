"""check-ins

One new table, nothing existing touched: /checkin's one entry per person per
day, seen only by its author.

Revision ID: a7d2e9f3c4b5
Revises: f6c1d8e2b3a4
"""
from typing import Sequence, Union

import sqlalchemy as sa
import sqlmodel
from alembic import op

revision: str = "a7d2e9f3c4b5"
down_revision: Union[str, Sequence[str], None] = "f6c1d8e2b3a4"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "checkin",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("user_id", sa.Integer(), nullable=False),
        sa.Column("day", sa.Date(), nullable=False),
        sa.Column("mood", sa.Integer(), nullable=False),
        sa.Column("connection", sa.Integer(), nullable=False),
        sa.Column("note", sqlmodel.sql.sqltypes.AutoString(), nullable=False),
        sa.ForeignKeyConstraint(["user_id"], ["user.id"]),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("user_id", "day"),
    )
    for col in ("user_id", "day"):
        op.create_index(f"ix_checkin_{col}", "checkin", [col])


def downgrade() -> None:
    op.drop_table("checkin")
