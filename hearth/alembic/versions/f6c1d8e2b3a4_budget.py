"""budget

Two new tables, nothing existing touched: /admin's budget categories and one
row per spend or settlement, by who paid.

Revision ID: f6c1d8e2b3a4
Revises: e5b9c3d7a1f2
"""
from typing import Sequence, Union

import sqlalchemy as sa
import sqlmodel
from alembic import op

revision: str = "f6c1d8e2b3a4"
down_revision: Union[str, Sequence[str], None] = "e5b9c3d7a1f2"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

S = sqlmodel.sql.sqltypes.AutoString


def upgrade() -> None:
    op.create_table(
        "budgetcategory",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("name", S(), nullable=False),
        sa.Column("monthly_cents", sa.Integer(), nullable=False),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_budgetcategory_name", "budgetcategory", ["name"])
    op.create_table(
        "spend",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("day", sa.Date(), nullable=False),
        sa.Column("cents", sa.Integer(), nullable=False),
        sa.Column("category_id", sa.Integer(), nullable=True),
        sa.Column("user_id", sa.Integer(), nullable=False),
        sa.Column("note", S(), nullable=False),
        sa.Column("settle", sa.Boolean(), nullable=False),
        sa.ForeignKeyConstraint(["user_id"], ["user.id"]),
        sa.PrimaryKeyConstraint("id"),
    )
    for col in ("day", "category_id", "user_id"):
        op.create_index(f"ix_spend_{col}", "spend", [col])


def downgrade() -> None:
    op.drop_table("spend")
    op.drop_index("ix_budgetcategory_name", "budgetcategory")
    op.drop_table("budgetcategory")
