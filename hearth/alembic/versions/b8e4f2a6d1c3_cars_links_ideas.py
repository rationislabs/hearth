"""cars, links, ideas

Three new tables for /admin, nothing existing touched.

Revision ID: b8e4f2a6d1c3
Revises: a7d2e9f3c4b5
"""
from typing import Sequence, Union

import sqlalchemy as sa
import sqlmodel
from alembic import op

revision: str = "b8e4f2a6d1c3"
down_revision: Union[str, Sequence[str], None] = "a7d2e9f3c4b5"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

S = sqlmodel.sql.sqltypes.AutoString


def upgrade() -> None:
    op.create_table(
        "car",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("name", S(), nullable=False),
        sa.Column("kind", S(), nullable=False),
        sa.Column("plate", S(), nullable=False),
        sa.Column("km", sa.Integer(), nullable=True),
        sa.Column("service_due", sa.Date(), nullable=True),
        sa.Column("inspection_due", sa.Date(), nullable=True),
        sa.Column("insurance_due", sa.Date(), nullable=True),
        sa.Column("cents", sa.Integer(), nullable=True),
        sa.Column("url", S(), nullable=False),
        sa.Column("notes", S(), nullable=False),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_car_name", "car", ["name"])
    op.create_index("ix_car_kind", "car", ["kind"])
    op.create_table(
        "link",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("name", S(), nullable=False),
        sa.Column("url", S(), nullable=False),
        sa.Column("group", S(), nullable=False),
        sa.Column("notes", S(), nullable=False),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_link_group", "link", ["group"])
    op.create_table(
        "idea",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("text", S(), nullable=False),
        sa.Column("added_on", sa.Date(), nullable=False),
        sa.Column("status", S(), nullable=False),
        sa.Column("notes", S(), nullable=False),
        sa.Column("project", S(), nullable=False),
        sa.PrimaryKeyConstraint("id"),
    )
    for col in ("added_on", "status", "project"):
        op.create_index(f"ix_idea_{col}", "idea", [col])


def downgrade() -> None:
    op.drop_table("idea")
    op.drop_index("ix_link_group", "link")
    op.drop_table("link")
    op.drop_index("ix_car_kind", "car")
    op.drop_index("ix_car_name", "car")
    op.drop_table("car")
