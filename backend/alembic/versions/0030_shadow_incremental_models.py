"""Immutable shadow model registry and transaction-serialized checkpoint pointers."""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import JSONB, UUID

revision = '0030'
down_revision = '0029'
branch_labels = None
depends_on = None


def upgrade():
    op.create_table('intelligence_model_versions',
        sa.Column('id', UUID(as_uuid=True), primary_key=True),
        sa.Column('workspace_id', UUID(as_uuid=True), sa.ForeignKey('workspaces.id', ondelete='CASCADE'), nullable=False),
        sa.Column('previous_id', UUID(as_uuid=True), sa.ForeignKey('intelligence_model_versions.id', ondelete='SET NULL')),
        sa.Column('sequence', sa.Integer(), nullable=False), sa.Column('model_type', sa.String(60), nullable=False),
        sa.Column('state', sa.String(24), nullable=False), sa.Column('feature_version', sa.String(60), nullable=False),
        sa.Column('settings_revision', sa.Integer(), nullable=False), sa.Column('consent_epoch', sa.DateTime(timezone=True), nullable=False),
        sa.Column('dataset_hash', sa.String(64), nullable=False), sa.Column('example_count', sa.Integer(), nullable=False),
        sa.Column('artifact_key', sa.String(500), nullable=False), sa.Column('artifact_checksum', sa.String(64), nullable=False),
        sa.Column('metrics', JSONB(), nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.UniqueConstraint('workspace_id', 'sequence', name='uq_intelligence_model_sequence'))
    op.create_index('ix_intelligence_model_versions_workspace_id', 'intelligence_model_versions', ['workspace_id'])
    op.create_table('intelligence_learning_checkpoints',
        sa.Column('workspace_id', UUID(as_uuid=True), sa.ForeignKey('workspaces.id', ondelete='CASCADE'), primary_key=True),
        sa.Column('model_version_id', UUID(as_uuid=True), sa.ForeignKey('intelligence_model_versions.id', ondelete='SET NULL')),
        sa.Column('paused', sa.Boolean(), nullable=False),
        sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False))


def downgrade():
    op.drop_table('intelligence_learning_checkpoints')
    op.drop_table('intelligence_model_versions')
