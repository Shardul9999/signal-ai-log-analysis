"""Record detection-to-summary timing."""

from alembic import op

revision = "002"
down_revision = "001"
branch_labels = None
depends_on = None


def upgrade():
    # Fresh 001 uses current metadata; existing installations need the new column.
    op.execute("ALTER TABLE incidents ADD COLUMN IF NOT EXISTS summary_ready_at TIMESTAMPTZ")


def downgrade():
    op.drop_column("incidents", "summary_ready_at")
