"""output metadata-free copy

Revision ID: 0005
Revises: 0004
Create Date: 2026-12-12 12:00:00.000000
"""
from alembic import op
import sqlalchemy as sa

revision = '0005'
down_revision = '0004'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column('outputs', sa.Column('clean_key', sa.String(length=500), nullable=True))
    op.add_column('outputs', sa.Column('cleaned_at', sa.DateTime(timezone=True), nullable=True))
    op.add_column('outputs', sa.Column('clean_status', sa.String(length=20), server_default='none', nullable=False))
    op.add_column('outputs', sa.Column('clean_error', sa.Text(), nullable=True))


def downgrade() -> None:
    op.drop_column('outputs', 'clean_error')
    op.drop_column('outputs', 'clean_status')
    op.drop_column('outputs', 'cleaned_at')
    op.drop_column('outputs', 'clean_key')
