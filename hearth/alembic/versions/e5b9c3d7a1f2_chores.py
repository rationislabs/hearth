"""chores

Two new tables, nothing existing touched: /household's chores and one row
per time someone did one, by user id.

Revision ID: e5b9c3d7a1f2
Revises: d4a7c2e91f05
"""
from typing import Sequence, Union

import sqlalchemy as sa
import sqlmodel
from alembic import op

revision: str = "e5b9c3d7a1f2"
down_revision: Union[str, Sequence[str], None] = "d4a7c2e91f05"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

S = sqlmodel.sql.sqltypes.AutoString


def upgrade() -> None:
    op.create_table(
        "chore",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("name", S(), nullable=False),
        sa.Column("every_days", sa.Integer(), nullable=True),
        sa.Column("last_done", sa.Date(), nullable=True),
        sa.Column("notes", S(), nullable=False),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_chore_name", "chore", ["name"])
    op.create_table(
        "choredone",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("chore_id", sa.Integer(), nullable=False),
        sa.Column("user_id", sa.Integer(), nullable=False),
        sa.Column("day", sa.Date(), nullable=False),
        sa.ForeignKeyConstraint(["user_id"], ["user.id"]),
        sa.PrimaryKeyConstraint("id"),
    )
    for col in ("chore_id", "user_id", "day"):
        op.create_index(f"ix_choredone_{col}", "choredone", [col])


def downgrade() -> None:
    op.drop_table("choredone")
    op.drop_index("ix_chore_name", "chore")
    op.drop_table("chore")
