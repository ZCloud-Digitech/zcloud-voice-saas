"""phase 5: client api keys, webhooks, crm vault, human escalations

Revision ID: a5b1c2d3e4f6
Revises: d4e9a1b7c352
Create Date: 2026-12-10 10:00:00.000000

"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "a5b1c2d3e4f6"
down_revision: Union[str, Sequence[str], None] = "d4e9a1b7c352"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

_ORG = lambda: sa.Column("organization_id", sa.Integer(), sa.ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False, index=True)  # noqa: E731


def upgrade() -> None:
    op.create_table(
        "client_api_keys",
        sa.Column("id", sa.Integer(), primary_key=True),
        _ORG(),
        sa.Column("name", sa.String(), nullable=False),
        sa.Column("key_hash", sa.String(), nullable=False, unique=True),
        sa.Column("key_prefix", sa.String(), nullable=False),
        sa.Column("scopes", sa.JSON(), nullable=False),
        sa.Column("created_by", sa.Integer(), sa.ForeignKey("users.id"), nullable=True),
        sa.Column("last_used_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("revoked_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.create_index("ix_client_api_keys_key_hash", "client_api_keys", ["key_hash"])
    op.create_table(
        "org_webhook_endpoints",
        sa.Column("id", sa.Integer(), primary_key=True),
        _ORG(),
        sa.Column("url", sa.String(), nullable=False),
        sa.Column("events", sa.JSON(), nullable=False),
        sa.Column("secret", sa.String(), nullable=False),
        sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.create_table(
        "crm_integrations",
        sa.Column("id", sa.Integer(), primary_key=True),
        _ORG(),
        sa.Column("provider", sa.String(32), nullable=False),
        sa.Column("name", sa.String(), nullable=False),
        sa.Column("endpoint_url", sa.String(), nullable=True),
        sa.Column("encrypted_credentials", sa.Text(), nullable=False),
        sa.Column("field_mapping", sa.JSON(), nullable=False),
        sa.Column("sync_on_outcomes", sa.JSON(), nullable=False),
        sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("last_synced_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_error", sa.String(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.create_table(
        "human_escalations",
        sa.Column("id", sa.Integer(), primary_key=True),
        _ORG(),
        sa.Column("workflow_run_id", sa.Integer(), nullable=True),
        sa.Column("trigger", sa.String(32), nullable=False),
        sa.Column("brief", sa.JSON(), nullable=False),
        sa.Column("delivery", sa.JSON(), nullable=False),
        sa.Column("acknowledged_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.create_index("ix_human_escalations_created_at", "human_escalations", ["created_at"])


def downgrade() -> None:
    op.drop_index("ix_human_escalations_created_at", table_name="human_escalations")
    op.drop_table("human_escalations")
    op.drop_table("crm_integrations")
    op.drop_table("org_webhook_endpoints")
    op.drop_index("ix_client_api_keys_key_hash", table_name="client_api_keys")
    op.drop_table("client_api_keys")
