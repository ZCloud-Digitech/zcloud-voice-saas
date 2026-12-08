"""add anonymised demo_training_patterns

Revision ID: d4e9a1b7c352
Revises: c8d3e51f2b47
Create Date: 2026-12-07 15:00:00.000000

"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "d4e9a1b7c352"
down_revision: Union[str, Sequence[str], None] = "c8d3e51f2b47"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "demo_training_patterns",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("duration_bucket", sa.String(12), nullable=False),
        sa.Column("turns", sa.Integer(), nullable=False),
        sa.Column("avg_user_latency_ms", sa.Integer(), nullable=False),
        sa.Column("p90_user_latency_ms", sa.Integer(), nullable=False),
        sa.Column("interruptions", sa.Integer(), nullable=False),
        sa.Column("interruptions_recovered", sa.Integer(), nullable=False),
        sa.Column("mood_start", sa.String(12), nullable=False),
        sa.Column("mood_end", sa.String(12), nullable=False),
        sa.Column("mood_shift_success", sa.Boolean(), nullable=False),
        sa.Column("avg_words_per_turn", sa.Float(), nullable=False),
        sa.Column("voice_gender", sa.String(12), nullable=False),
        sa.Column("grounded_ratio", sa.Float(), nullable=False),
    )
    op.create_index("ix_demo_training_patterns_id", "demo_training_patterns", ["id"])
    op.create_index("ix_demo_training_patterns_created_at", "demo_training_patterns", ["created_at"])


def downgrade() -> None:
    op.drop_table("demo_training_patterns")
