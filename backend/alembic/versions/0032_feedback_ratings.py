"""Optional version-bound star ratings and single preferred image per shoot."""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import UUID

revision = '0032'
down_revision = '0031'
branch_labels = None
depends_on = None


def upgrade():
    op.create_table('intelligence_feedback_ratings',
        sa.Column('id', UUID(as_uuid=True), primary_key=True),
        sa.Column('workspace_id', UUID(as_uuid=True), sa.ForeignKey('workspaces.id', ondelete='CASCADE'), nullable=False),
        sa.Column('shoot_id', UUID(as_uuid=True), sa.ForeignKey('shoots.id', ondelete='CASCADE'), nullable=False),
        sa.Column('output_id', UUID(as_uuid=True), sa.ForeignKey('outputs.id', ondelete='CASCADE'), nullable=False),
        sa.Column('image_version', sa.String(64), nullable=False), sa.Column('stars', sa.Integer()),
        sa.Column('preferred', sa.Boolean(), nullable=False), sa.Column('revision', sa.Integer(), nullable=False),
        sa.CheckConstraint('stars IS NULL OR stars BETWEEN 1 AND 5', name='ck_intelligence_rating_stars'),
        sa.UniqueConstraint('output_id', 'image_version', name='uq_intelligence_rating_version'))
    op.create_index('ix_intelligence_feedback_ratings_workspace_id', 'intelligence_feedback_ratings', ['workspace_id'])
    op.create_index('uq_intelligence_preferred_shoot', 'intelligence_feedback_ratings', ['workspace_id', 'shoot_id'],
                    unique=True, postgresql_where=sa.text('preferred'))


def downgrade():
    op.drop_table('intelligence_feedback_ratings')
