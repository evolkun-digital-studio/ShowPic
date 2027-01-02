"""Explicit customer controls; reset timestamp excludes cleared history."""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import JSONB, UUID

revision = '0031'
down_revision = '0030'
branch_labels = None
depends_on = None


def upgrade():
    op.create_table('customer_style_preferences',
        sa.Column('workspace_id', UUID(as_uuid=True), sa.ForeignKey('workspaces.id', ondelete='CASCADE'), primary_key=True),
        sa.Column('enabled', sa.Boolean(), nullable=False), sa.Column('revision', sa.Integer(), nullable=False),
        sa.Column('reset_at', sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column('preferences', JSONB(), nullable=False))


def downgrade():
    op.drop_table('customer_style_preferences')
