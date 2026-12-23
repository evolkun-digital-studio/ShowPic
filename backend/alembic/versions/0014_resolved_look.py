"""dataset views: resolved_look + look_source (the look actually used per image, generation_meta.resolved_look)

Revision ID: 0014
Revises: 0013
Create Date: 2026-12-22 23:00:00.000000

The pipeline records the look each image was generated with (after vary_model and 'any' handling) in
outputs.generation_meta.resolved_look. Both dataset views gain two columns, appended at the end so CREATE OR REPLACE
keeps every existing column as it is:

  resolved_look  generation_meta.resolved_look when present, else the shoot's look (shoots.look)
  look_source    'image' when resolved_look came from the image, 'shoot' when it fell back to the shoot's look

Attempt records: the current attempt takes the output's values; an attempt replaced by a redo always falls back to
the shoot's look (its own resolved look was not stored). Older rows have no resolved_look and stay 'shoot'.
"""

import importlib.util
from pathlib import Path

from alembic import op

revision = "0014"
down_revision = "0013"
branch_labels = None
depends_on = None


def _previous():
    """The 0013 view definitions (migrations are immutable once released)."""
    path = Path(__file__).with_name("0013_workspace_ml_consent.py")
    spec = importlib.util.spec_from_file_location("m0013", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _append(sql: str, anchor: str, extra: str) -> str:
    if sql.count(anchor) != 1:
        raise RuntimeError(f"view anchor not found exactly once: {anchor!r}")
    return sql.replace(anchor, anchor.replace("\nFROM", extra + "\nFROM"))


def record_view_sql() -> str:
    return _append(
        _previous().record_view_sql(),
        "    o.signature                                     AS signature\nFROM outputs o",
        ",\n\n"
        "    COALESCE(o.generation_meta -> 'resolved_look', s.look) AS resolved_look,\n"
        "    CASE WHEN o.generation_meta ? 'resolved_look' THEN 'image' ELSE 'shoot' END AS look_source",
    )


def attempt_view_sql() -> str:
    return _append(
        _previous().attempt_view_sql(),
        "    a.image_phash               AS image_phash\nFROM output_attempts a",
        ",\n\n"
        "    CASE WHEN a.outcome = 'current' THEN r.resolved_look ELSE r.look END AS resolved_look,\n"
        "    CASE WHEN a.outcome = 'current' THEN r.look_source ELSE 'shoot' END AS look_source",
    )


def upgrade() -> None:
    op.execute(record_view_sql())
    op.execute(attempt_view_sql())


def downgrade() -> None:
    # columns cannot be removed with CREATE OR REPLACE: drop both views (dependent first) and restore the 0013 ones
    prev = _previous()
    op.execute("DROP VIEW v_generation_attempt_v1")
    op.execute("DROP VIEW v_generation_record_v1")
    op.execute(prev.record_view_sql())
    op.execute(prev.attempt_view_sql())
