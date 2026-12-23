"""workspace ML consent: workspaces.ml_consent (+ ml_consent_at, consent_policy_version), required by both dataset views

Revision ID: 0011
Revises: 0010
Create Date: 2026-12-22 21:00:00.000000

A workspace's generated images enter v_generation_record_v1 and v_generation_attempt_v1 only after its owner opted
in (PATCH /v1/workspace/ml-consent, Settings toggle). Default off, so every existing workspace is out until it opts in.
The views are re-created from the frozen 0009/0010 definitions with one extra join and condition each (CREATE OR
REPLACE keeps the column lists, so nothing that reads the views changes shape); the downgrade restores them verbatim.
"""

import importlib.util
from pathlib import Path

import sqlalchemy as sa

from alembic import op

revision = "0011"
down_revision = "0010"
branch_labels = None
depends_on = None


def _frozen(filename: str):
    """The view SQL of an earlier migration of this directory (migrations are immutable once released)."""
    spec = importlib.util.spec_from_file_location(filename, Path(__file__).with_name(filename))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module.VIEW_SQL


def _patch(sql: str, edits: list[tuple[str, str]]) -> str:
    sql = sql.replace("CREATE VIEW", "CREATE OR REPLACE VIEW", 1)
    for old, new in edits:
        if sql.count(old) != 1:
            raise RuntimeError(f"view anchor not found exactly once: {old!r}")
        sql = sql.replace(old, new)
    return sql


def record_view_sql() -> str:
    return _patch(
        _frozen("0009_dataset_v1.py"),
        [
            (
                "LEFT JOIN brand_models bm ON bm.id = s.brand_model_id\nLEFT JOIN LATERAL (",
                "LEFT JOIN brand_models bm ON bm.id = s.brand_model_id\n"
                "JOIN workspaces w ON w.id = o.workspace_id\nLEFT JOIN LATERAL (",
            ),
            (
                "WHERE s.status = 'done'",
                "WHERE w.ml_consent  -- the owner opted in to ML use (migration 0011)\n  AND s.status = 'done'",
            ),
        ],
    )


def attempt_view_sql() -> str:
    return _patch(
        _frozen("0010_output_attempts.py"),
        [
            (
                "JOIN v_generation_record_v1 r ON r.output_id = a.output_id\n",
                "JOIN v_generation_record_v1 r ON r.output_id = a.output_id\n"
                "JOIN outputs ao ON ao.id = a.output_id\n"
                "JOIN workspaces aw ON aw.id = ao.workspace_id\n",
            ),
            (
                "WHERE a.image_key IS NOT NULL",
                "WHERE a.image_key IS NOT NULL\n  AND aw.ml_consent  -- required here too, not only via the record",
            ),
        ],
    )


def upgrade() -> None:
    op.add_column("workspaces", sa.Column("ml_consent", sa.Boolean(), server_default=sa.text("false"), nullable=False))
    op.add_column("workspaces", sa.Column("ml_consent_at", sa.DateTime(timezone=True), nullable=True))
    op.add_column("workspaces", sa.Column("consent_policy_version", sa.String(length=40), nullable=True))
    op.execute(record_view_sql())
    op.execute(attempt_view_sql())


def downgrade() -> None:
    # the views must stop reading the columns before they can be dropped
    op.execute(_frozen("0009_dataset_v1.py").replace("CREATE VIEW", "CREATE OR REPLACE VIEW", 1))
    op.execute(_frozen("0010_output_attempts.py").replace("CREATE VIEW", "CREATE OR REPLACE VIEW", 1))
    op.drop_column("workspaces", "consent_policy_version")
    op.drop_column("workspaces", "ml_consent_at")
    op.drop_column("workspaces", "ml_consent")
