"""Space-specific, tenant-isolated garment embeddings."""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import UUID
from pgvector.sqlalchemy import Vector

revision = '0028'
down_revision = '0027'
branch_labels = None
depends_on = None


def upgrade():
    op.create_table('garment_embeddings',
        sa.Column('id', UUID(as_uuid=True), primary_key=True),
        sa.Column('workspace_id', UUID(as_uuid=True), sa.ForeignKey('workspaces.id', ondelete='CASCADE'), nullable=False),
        sa.Column('garment_id', UUID(as_uuid=True), sa.ForeignKey('garments.id', ondelete='CASCADE'), nullable=False),
        sa.Column('space', sa.String(240), nullable=False),
        sa.Column('dimension', sa.Integer(), nullable=False),
        sa.Column('content_hash', sa.String(64), nullable=False),
        sa.Column('vector', Vector(), nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.CheckConstraint('dimension BETWEEN 1 AND 2048 AND vector_dims(vector) = dimension', name='ck_garment_embedding_dimension'),
        sa.UniqueConstraint('garment_id', 'space', 'content_hash', name='uq_garment_embedding_asset_space'))
    for name in ('workspace_id', 'garment_id'):
        op.create_index(f'ix_garment_embeddings_{name}', 'garment_embeddings', [name])
    # Never build a shared ANN graph across different model namespaces of the same dimension.
    # A reviewed encoder creates a partial HNSW index for its exact space via ensure_space_index().
    op.create_index('ix_garment_embeddings_tenant_space', 'garment_embeddings', ['workspace_id', 'space', 'dimension'])


def downgrade():
    op.drop_table('garment_embeddings')
