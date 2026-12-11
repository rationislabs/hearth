"""game plays and the ask log

Two new tables, the dated history /us shows under Lately. Nothing existing
touched; games played before this keep their count and last date only.

Revision ID: c3f9a1d7e5b2
Revises: b8e4f2a6d1c3
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "c3f9a1d7e5b2"
down_revision: Union[str, Sequence[str], None] = "b8e4f2a6d1c3"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "gameplay",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("game_id", sa.Integer(), nullable=False),
        sa.Column("played_on", sa.Date(), nullable=False),
        sa.ForeignKeyConstraint(["game_id"], ["game.id"]),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_gameplay_game_id", "gameplay", ["game_id"])
    op.create_index("ix_gameplay_played_on", "gameplay", ["played_on"])
    op.create_table(
        "asklog",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("question_id", sa.Integer(), nullable=False),
        sa.Column("asked_on", sa.Date(), nullable=False),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_asklog_question_id", "asklog", ["question_id"])
    op.create_index("ix_asklog_asked_on", "asklog", ["asked_on"])


def downgrade() -> None:
    op.drop_table("asklog")
    op.drop_table("gameplay")
