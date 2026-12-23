"""brand model house flag + system workspace

Revision ID: 0006
Revises: 0005
Create Date: 2026-12-11 09:00:00.000000
"""
from alembic import op
import sqlalchemy as sa

revision = '0006'
down_revision = '0005'
branch_labels = None
depends_on = None

# Must match settings.system_workspace_id (app/core/config.py)
SYSTEM_WORKSPACE_ID = '00000000-0000-0000-0000-000000000001'


def upgrade() -> None:
    op.add_column(
        'brand_models',
        sa.Column('is_house', sa.Boolean(), server_default='false', nullable=False),
    )
    # The fixed workspace that owns curated house models. Idempotent so re-runs are safe.
    # SYSTEM_WORKSPACE_ID is a trusted constant (not user input), so a literal is safe here.
    op.execute(
        "INSERT INTO workspaces (id, name, plan, region) "
        f"VALUES ('{SYSTEM_WORKSPACE_ID}', 'System (house models)', 'system', 'us') "
        "ON CONFLICT (id) DO NOTHING"
    )


def downgrade() -> None:
    # Removes the system workspace and (via ON DELETE CASCADE) any house models it owns
    op.execute(f"DELETE FROM workspaces WHERE id = '{SYSTEM_WORKSPACE_ID}'")
    op.drop_column('brand_models', 'is_house')
