"""Optional intelligence tables are server-only; deny direct public REST access by default."""
from alembic import op

revision = '0033'
down_revision = '0032'
branch_labels = None
depends_on = None

TABLES = ('intelligence_controls', 'generation_learning_events', 'generation_feature_snapshots',
          'generation_quality_scores', 'generation_failure_events', 'garment_embeddings', 'fashion_sources',
          'fashion_observations', 'fashion_crawl_runs', 'fashion_trends', 'intelligence_model_versions',
          'intelligence_learning_checkpoints', 'customer_style_preferences', 'intelligence_feedback_ratings')


def upgrade():
    for table in TABLES:
        op.execute(f'ALTER TABLE {table} ENABLE ROW LEVEL SECURITY')


def downgrade():
    for table in TABLES:
        op.execute(f'ALTER TABLE {table} DISABLE ROW LEVEL SECURITY')
