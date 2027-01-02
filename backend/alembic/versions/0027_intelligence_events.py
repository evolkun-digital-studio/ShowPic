"""Optional intelligence events and transaction-bound processing metadata."""
import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import JSONB, UUID
from alembic import op

revision = '0027'
down_revision = '0026'
branch_labels = None
depends_on = None


def upgrade():
    op.create_table('intelligence_controls', sa.Column('id', sa.Integer(), primary_key=True),
        sa.Column('revision', sa.Integer(), nullable=False, server_default='1'),
        sa.Column('flags', JSONB(), nullable=False, server_default='{"event_collection":true,"human_approval_required":true}'),
        sa.Column('weights', JSONB(), nullable=False, server_default='{}'),
        sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.CheckConstraint('id = 1', name='ck_intelligence_controls_singleton'))
    op.execute("INSERT INTO intelligence_controls(id) VALUES(1)")
    op.create_table('generation_learning_events', sa.Column('id', UUID(as_uuid=True), primary_key=True),
        sa.Column('workspace_id', UUID(as_uuid=True), sa.ForeignKey('workspaces.id', ondelete='CASCADE'), nullable=False),
        sa.Column('output_id', UUID(as_uuid=True), sa.ForeignKey('outputs.id', ondelete='CASCADE')),
        sa.Column('shoot_id', UUID(as_uuid=True), sa.ForeignKey('shoots.id', ondelete='CASCADE')),
        sa.Column('event_key', sa.String(240), nullable=False), sa.Column('event_type', sa.String(64), nullable=False),
        sa.Column('version', sa.Integer(), nullable=False), sa.Column('payload', JSONB(), nullable=False),
        sa.Column('training_eligible', sa.Boolean(), nullable=False), sa.Column('status', sa.String(24), nullable=False),
        sa.Column('attempts', sa.Integer(), nullable=False),
        sa.Column('last_error', sa.String(100)),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column('processed_at', sa.DateTime(timezone=True)),
        sa.UniqueConstraint('workspace_id', 'event_key', name='uq_intelligence_event_key'))
    op.create_index('ix_generation_learning_events_workspace_id', 'generation_learning_events', ['workspace_id'])
    op.create_index('ix_generation_learning_events_status', 'generation_learning_events', ['status'])
    for name, columns in (
        ('generation_feature_snapshots', [sa.Column('schema_version', sa.String(40), nullable=False), sa.Column('features', JSONB(), nullable=False)]),
        ('generation_quality_scores', [sa.Column('measurements', JSONB(), nullable=False)]),
        ('generation_failure_events', [sa.Column('failure_code', sa.String(100), nullable=False)])):
        op.create_table(name,
            sa.Column('event_id', UUID(as_uuid=True), sa.ForeignKey('generation_learning_events.id', ondelete='CASCADE'), primary_key=True),
            sa.Column('workspace_id', UUID(as_uuid=True), sa.ForeignKey('workspaces.id', ondelete='CASCADE'), nullable=False), *columns)
        op.create_index(f'ix_{name}_workspace_id', name, ['workspace_id'])


def downgrade():
    for name in ('generation_failure_events', 'generation_quality_scores', 'generation_feature_snapshots',
                 'generation_learning_events', 'intelligence_controls'):
        op.drop_table(name)
