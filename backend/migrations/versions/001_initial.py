"""Initial schema, daily partitions and HNSW cluster index."""

from alembic import op
from app.models import Base

revision = "001"
down_revision = None
branch_labels = None
depends_on = None


def upgrade():
    op.execute("CREATE EXTENSION IF NOT EXISTS vector")
    Base.metadata.create_all(op.get_bind())
    op.execute("CREATE INDEX clusters_hnsw ON clusters USING hnsw (centroid vector_cosine_ops)")
    op.execute("CREATE INDEX logs_service_time ON logs (service, timestamp DESC)")
    op.execute("CREATE INDEX outbox_unsent ON outbox (created_at) WHERE sent_at IS NULL")
    op.execute("GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA public TO logs_app")
    op.execute(
        "ALTER DEFAULT PRIVILEGES IN SCHEMA public GRANT SELECT, INSERT, UPDATE, DELETE ON TABLES TO logs_app"
    )


def downgrade():
    Base.metadata.drop_all(op.get_bind())
