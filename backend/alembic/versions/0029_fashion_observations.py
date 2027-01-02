"""Attributed permission-controlled fashion observations and evidence-backed trend snapshots."""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import JSONB, UUID

revision = '0029'
down_revision = '0028'
branch_labels = None
depends_on = None


def upgrade():
    op.create_table('fashion_sources',
        sa.Column('id', UUID(as_uuid=True), primary_key=True), sa.Column('name', sa.String(120), nullable=False),
        sa.Column('connector', sa.String(32), nullable=False), sa.Column('enabled', sa.Boolean(), nullable=False),
        sa.Column('permissions', JSONB(), nullable=False), sa.Column('checkpoint', JSONB(), nullable=False),
        sa.Column('next_fetch_at', sa.DateTime(timezone=True)), sa.Column('last_success_at', sa.DateTime(timezone=True)),
        sa.Column('failures', sa.Integer(), nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()))
    op.create_table('fashion_observations',
        sa.Column('id', UUID(as_uuid=True), primary_key=True),
        sa.Column('source_id', UUID(as_uuid=True), sa.ForeignKey('fashion_sources.id', ondelete='CASCADE'), nullable=False),
        sa.Column('external_id', sa.String(160), nullable=False), sa.Column('content_hash', sa.String(64), nullable=False),
        sa.Column('source_url', sa.String(500), nullable=False), sa.Column('attributes', JSONB(), nullable=False),
        sa.Column('historical', sa.Boolean(), nullable=False), sa.Column('fixture', sa.Boolean(), nullable=False),
        sa.Column('published_at', sa.DateTime(timezone=True)),
        sa.Column('collected_at', sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.UniqueConstraint('source_id', 'external_id', name='uq_fashion_observation_source'))
    for column in ('source_id', 'content_hash', 'published_at'):
        op.create_index(f'ix_fashion_observations_{column}', 'fashion_observations', [column])
    op.create_table('fashion_crawl_runs', sa.Column('id', UUID(as_uuid=True), primary_key=True),
        sa.Column('source_id', UUID(as_uuid=True), sa.ForeignKey('fashion_sources.id', ondelete='CASCADE'), nullable=False),
        sa.Column('status', sa.String(32), nullable=False), sa.Column('records', sa.Integer(), nullable=False),
        sa.Column('error_code', sa.String(100)),
        sa.Column('started_at', sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column('finished_at', sa.DateTime(timezone=True)))
    op.create_index('ix_fashion_crawl_runs_source_id', 'fashion_crawl_runs', ['source_id'])
    op.create_table('fashion_trends', sa.Column('id', UUID(as_uuid=True), primary_key=True),
        sa.Column('key', sa.String(240), nullable=False), sa.Column('window_days', sa.Integer(), nullable=False),
        sa.Column('evidence', JSONB(), nullable=False),
        sa.Column('calculated_at', sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column('valid_until', sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint('key', 'window_days', name='uq_fashion_trend_window'))


def downgrade():
    for table in ('fashion_trends', 'fashion_crawl_runs', 'fashion_observations', 'fashion_sources'):
        op.drop_table(table)
