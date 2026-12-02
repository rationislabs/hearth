"""bills, workout sets and the stretch log

Three new tables, nothing existing touched: /admin's bills, and /fitness's
sets and finished stretch routines, each person's rows by user id.

Revision ID: d4a7c2e91f05
Revises: b3e8f1a2c4d6
"""
from typing import Sequence, Union

import sqlalchemy as sa
import sqlmodel
from alembic import op

revision: str = "d4a7c2e91f05"
down_revision: Union[str, Sequence[str], None] = "b3e8f1a2c4d6"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

S = sqlmodel.sql.sqltypes.AutoString


def upgrade() -> None:
    op.create_table(
        "bill",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("name", S(), nullable=False),
        sa.Column("cents", sa.Integer(), nullable=False),
        sa.Column("due_day", sa.Integer(), nullable=True),
        sa.Column("paid_month", S(), nullable=False),
        sa.Column("notes", S(), nullable=False),
        sa.Column("every_months", sa.Integer(), nullable=False),
        sa.Column("due_month", sa.Integer(), nullable=True),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_bill_name", "bill", ["name"])
    for table, extra in (("workoutset", [sa.Column("exercise", S(), nullable=False),
                                         sa.Column("kg", sa.Float(), nullable=False),
                                         sa.Column("reps", sa.Integer(), nullable=False)]),
                         ("stretchlog", [sa.Column("routine", S(), nullable=False),
                                         sa.Column("minutes", sa.Integer(), nullable=False)])):
        op.create_table(
            table,
            sa.Column("id", sa.Integer(), nullable=False),
            sa.Column("user_id", sa.Integer(), nullable=False),
            sa.Column("day", sa.Date(), nullable=False),
            *extra,
            sa.ForeignKeyConstraint(["user_id"], ["user.id"]),
            sa.PrimaryKeyConstraint("id"),
        )
        for col in ("user_id", "day") + (("exercise",) if table == "workoutset" else ()):
            op.create_index(f"ix_{table}_{col}", table, [col])


def downgrade() -> None:
    op.drop_table("stretchlog")
    op.drop_table("workoutset")
    op.drop_index("ix_bill_name", "bill")
    op.drop_table("bill")
