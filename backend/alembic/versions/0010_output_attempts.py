"""output_attempts (every stored image of an output, also those replaced by a redo) + v_generation_attempt_v1 view

Revision ID: 0010
Revises: 0009
Create Date: 2026-12-22 18:00:00.000000

The attempt view is built on v_generation_record_v1 rather than on the tables, so it inherits that view's row
filters, privacy gates, workspace pseudonymisation and JSON scrubbing by construction: an attempt is exported only
when its output would be. Attempts with no stored image are left out. See SHOWPIC_DATASET_V1.md.
"""

import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import JSONB, UUID

from alembic import op

revision = "0010"
down_revision = "0009"
branch_labels = None
depends_on = None

VIEW = "v_generation_attempt_v1"

VIEW_SQL = f"""
CREATE VIEW {VIEW} AS
SELECT
    a.id                        AS attempt_id,
    a.attempt_no                AS attempt_no,
    a.outcome                   AS outcome,
    r.output_id                 AS output_id,
    r.shoot_id                  AS shoot_id,
    r.garment_id                AS garment_id,
    r.brand_model_id            AS brand_model_id,
    r.preset_id                 AS preset_id,
    r.workspace_hash            AS workspace_hash,
    a.created_at                AS created_at,
    r.position                  AS position,
    r.tool                      AS tool,
    r.tool_params               AS tool_params,
    r.root_shoot_id             AS root_shoot_id,
    r.root_garment_id           AS root_garment_id,

    r.garment_category          AS garment_category,
    r.garment_attributes        AS garment_attributes,
    r.garment_confirmed         AS garment_confirmed,
    r.garment_input_quality     AS garment_input_quality,

    r.model_attributes          AS model_attributes,
    r.model_is_house            AS model_is_house,
    r.model_ref_mode            AS model_ref_mode,
    r.model_consent_confirmed   AS model_consent_confirmed,

    r.preset_slug               AS preset_slug,
    r.preset_kind               AS preset_kind,
    r.preset_version            AS preset_version,
    r.preset_snapshot           AS preset_snapshot,
    r.look                      AS look,
    r.reference_roles           AS reference_roles,
    r.reference_count           AS reference_count,

    r.prompt_mode               AS prompt_mode,
    a.prompt                    AS prompt_text,
    a.prompt_version            AS prompt_version,
    r.has_custom_prompt         AS has_custom_prompt,
    a.seed                      AS seed,

    a.provider                  AS provider,
    a.model                     AS model_name,

    CASE WHEN a.outcome = 'current' THEN r.output_status END AS output_status,
    a.qa_score                  AS qa_score,
    a.qa_details                AS qa_details,
    a.redo_reason               AS redo_reason,
    CASE WHEN a.outcome = 'current' THEN r.kept_at END       AS kept_at,
    CASE
        WHEN a.outcome = 'replaced_by_redo' THEN 'rejected_by_redo:' || COALESCE(a.redo_reason, 'unspecified')
        ELSE r.label
    END                         AS label,

    a.cost_usd                  AS cost_usd,
    a.timings                   AS timings,
    r.shoot_cost_usd            AS shoot_cost_usd,
    r.shoot_latency_ms_p50      AS shoot_latency_ms_p50,
    r.provider_call_count       AS provider_call_count,
    r.shoot_attempts            AS shoot_attempts,

    a.image_sha256              AS image_sha256,
    a.image_phash               AS image_phash
FROM output_attempts a
JOIN v_generation_record_v1 r ON r.output_id = a.output_id
WHERE a.image_key IS NOT NULL
"""


def upgrade() -> None:
    op.create_table(
        "output_attempts",
        sa.Column("id", UUID(as_uuid=True), primary_key=True),
        sa.Column("output_id", UUID(as_uuid=True), sa.ForeignKey("outputs.id", ondelete="CASCADE"), nullable=False),
        sa.Column("attempt_no", sa.Integer(), nullable=False),
        sa.Column("image_key", sa.String(length=500), nullable=True),
        sa.Column("image_sha256", sa.String(length=64), nullable=True),
        sa.Column("image_phash", sa.BigInteger(), nullable=True),
        sa.Column("qa_score", sa.Numeric(5, 4), nullable=True),
        sa.Column("qa_details", JSONB(), server_default="{}", nullable=False),
        sa.Column("prompt", sa.Text(), nullable=True),
        sa.Column("prompt_version", sa.String(length=50), nullable=True),
        sa.Column("seed", sa.BigInteger(), nullable=True),
        sa.Column("model", sa.String(length=100), nullable=True),
        sa.Column("provider", sa.String(length=50), nullable=True),
        sa.Column("cost_usd", sa.Numeric(10, 5), nullable=True),
        sa.Column("timings", JSONB(), server_default="{}", nullable=False),
        sa.Column("outcome", sa.String(length=20), server_default="current", nullable=False),
        sa.Column("redo_reason", sa.String(length=30), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.UniqueConstraint("output_id", "attempt_no", name="uq_output_attempts_output_no"),
        sa.CheckConstraint("outcome IN ('current', 'replaced_by_redo')", name="ck_output_attempts_outcome"),
    )
    op.create_index("ix_output_attempts_output", "output_attempts", ["output_id"])
    op.execute(VIEW_SQL)


def downgrade() -> None:
    op.execute(f"DROP VIEW IF EXISTS {VIEW}")
    op.drop_index("ix_output_attempts_output", table_name="output_attempts")
    op.drop_table("output_attempts")
