"""add Z Cloud Voice HQ admin, invites, demo requests, events and webhooks

Revision ID: b7c2d94e1a30
Revises: eac3f1de7658
Create Date: 2026-12-07 10:00:00.000000

"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision: str = "b7c2d94e1a30"
down_revision: Union[str, Sequence[str], None] = "eac3f1de7658"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # --- organization account control -------------------------------------
    op.add_column(
        "organizations",
        sa.Column(
            "account_status",
            sa.String(length=16),
            nullable=False,
            server_default=sa.text("'ACTIVE'"),
        ),
    )
    op.add_column("organizations", sa.Column("plan_name", sa.String(64), nullable=True))
    op.add_column(
        "organizations", sa.Column("monthly_minutes_quota", sa.Integer(), nullable=True)
    )
    op.add_column(
        "organizations",
        sa.Column("plan_expires_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.add_column(
        "organizations", sa.Column("suspended_reason", sa.String(500), nullable=True)
    )
    op.add_column(
        "organizations",
        sa.Column("suspended_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.add_column(
        "organizations",
        sa.Column("onboarded_by_user_id", sa.Integer(), nullable=True),
    )

    # --- platform admins ----------------------------------------------------
    op.create_table(
        "platform_admins",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("user_id", sa.Integer(), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("role", sa.String(32), nullable=False),
        sa.Column("status", sa.String(16), nullable=False),
        sa.Column("invited_by_user_id", sa.Integer(), sa.ForeignKey("users.id")),
        sa.Column("created_at", sa.DateTime(timezone=True)),
        sa.UniqueConstraint("user_id", name="uq_platform_admins_user_id"),
    )
    op.create_index("ix_platform_admins_id", "platform_admins", ["id"])

    op.create_table(
        "hq_invites",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("kind", sa.String(16), nullable=False),
        sa.Column("email", sa.String(), nullable=False),
        sa.Column("role", sa.String(32)),
        sa.Column("organization_id", sa.Integer(), sa.ForeignKey("organizations.id")),
        sa.Column("token_hash", sa.String(64), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("accepted_at", sa.DateTime(timezone=True)),
        sa.Column("revoked_at", sa.DateTime(timezone=True)),
        sa.Column("invited_by_user_id", sa.Integer(), sa.ForeignKey("users.id")),
        sa.Column("email_sent_at", sa.DateTime(timezone=True)),
        sa.Column("email_error", sa.String(500)),
        sa.Column("created_at", sa.DateTime(timezone=True)),
        sa.UniqueConstraint("token_hash", name="uq_hq_invites_token_hash"),
    )
    op.create_index("ix_hq_invites_id", "hq_invites", ["id"])
    op.create_index("ix_hq_invites_email", "hq_invites", ["email"])

    op.create_table(
        "demo_requests",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("name", sa.String(200), nullable=False),
        sa.Column("email", sa.String(320), nullable=False),
        sa.Column("company", sa.String(200)),
        sa.Column("phone", sa.String(50)),
        sa.Column("message", sa.String(2000)),
        sa.Column("country", sa.String(2)),
        sa.Column("status", sa.String(16), nullable=False),
        sa.Column("handled_by_user_id", sa.Integer(), sa.ForeignKey("users.id")),
        sa.Column("created_at", sa.DateTime(timezone=True)),
    )
    op.create_index("ix_demo_requests_id", "demo_requests", ["id"])
    op.create_index("ix_demo_requests_email", "demo_requests", ["email"])

    op.create_table(
        "hq_audit_logs",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("actor_user_id", sa.Integer(), sa.ForeignKey("users.id")),
        sa.Column("actor_email", sa.String()),
        sa.Column("action", sa.String(64), nullable=False),
        sa.Column("target_type", sa.String(32)),
        sa.Column("target_id", sa.String(64)),
        sa.Column("detail", postgresql.JSONB(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True)),
    )
    op.create_index("ix_hq_audit_logs_id", "hq_audit_logs", ["id"])
    op.create_index("ix_hq_audit_logs_action", "hq_audit_logs", ["action"])
    op.create_index("ix_hq_audit_logs_created_at", "hq_audit_logs", ["created_at"])

    # --- event bus + webhooks ----------------------------------------------
    op.create_table(
        "platform_events",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("type", sa.String(64), nullable=False),
        sa.Column("organization_id", sa.Integer()),
        sa.Column("data", postgresql.JSONB(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True)),
    )
    op.create_index("ix_platform_events_type", "platform_events", ["type"])
    op.create_index("ix_platform_events_created_at", "platform_events", ["created_at"])

    op.create_table(
        "platform_webhook_endpoints",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("name", sa.String(120), nullable=False),
        sa.Column("url", sa.String(2000), nullable=False),
        sa.Column("secret", sa.String(128), nullable=False),
        sa.Column("events", postgresql.JSONB(), nullable=False),
        sa.Column("enabled", sa.Boolean(), nullable=False),
        sa.Column("created_by_user_id", sa.Integer(), sa.ForeignKey("users.id")),
        sa.Column("created_at", sa.DateTime(timezone=True)),
    )
    op.create_index(
        "ix_platform_webhook_endpoints_id", "platform_webhook_endpoints", ["id"]
    )

    op.create_table(
        "platform_webhook_deliveries",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column(
            "event_id", sa.String(36), sa.ForeignKey("platform_events.id"), nullable=False
        ),
        sa.Column(
            "endpoint_id",
            sa.Integer(),
            sa.ForeignKey("platform_webhook_endpoints.id"),
            nullable=False,
        ),
        sa.Column("status", sa.String(16), nullable=False),
        sa.Column("attempts", sa.Integer(), nullable=False),
        sa.Column("next_attempt_at", sa.DateTime(timezone=True)),
        sa.Column("response_status", sa.Integer()),
        sa.Column("last_error", sa.String(500)),
        sa.Column("delivered_at", sa.DateTime(timezone=True)),
        sa.Column("created_at", sa.DateTime(timezone=True)),
    )
    op.create_index(
        "ix_platform_webhook_deliveries_id", "platform_webhook_deliveries", ["id"]
    )
    op.create_index(
        "ix_platform_webhook_deliveries_due",
        "platform_webhook_deliveries",
        ["status", "next_attempt_at"],
    )


def downgrade() -> None:
    op.drop_table("platform_webhook_deliveries")
    op.drop_table("platform_webhook_endpoints")
    op.drop_table("platform_events")
    op.drop_table("hq_audit_logs")
    op.drop_table("demo_requests")
    op.drop_table("hq_invites")
    op.drop_table("platform_admins")
    for col in (
        "onboarded_by_user_id",
        "suspended_at",
        "suspended_reason",
        "plan_expires_at",
        "monthly_minutes_quota",
        "plan_name",
        "account_status",
    ):
        op.drop_column("organizations", col)
