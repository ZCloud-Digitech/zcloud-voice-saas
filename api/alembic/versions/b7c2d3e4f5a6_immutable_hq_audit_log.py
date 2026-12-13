"""Make hq_audit_logs append-only

Revision ID: b7c2d3e4f5a6
Revises: a5b1c2d3e4f6
"""

from alembic import op

revision = "b7c2d3e4f5a6"
down_revision = "a5b1c2d3e4f6"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        """
        CREATE OR REPLACE FUNCTION hq_audit_logs_append_only() RETURNS trigger AS $$
        BEGIN
            RAISE EXCEPTION 'hq_audit_logs is append-only';
        END $$ LANGUAGE plpgsql
        """
    )
    op.execute(
        "CREATE TRIGGER hq_audit_logs_immutable BEFORE UPDATE OR DELETE ON hq_audit_logs "
        "FOR EACH ROW EXECUTE FUNCTION hq_audit_logs_append_only()"
    )


def downgrade() -> None:
    op.execute("DROP TRIGGER IF EXISTS hq_audit_logs_immutable ON hq_audit_logs")
    op.execute("DROP FUNCTION IF EXISTS hq_audit_logs_append_only()")
