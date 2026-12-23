"""dataset v1: image hashes on outputs + v_generation_record_v1 view

Revision ID: 0011
Revises: 0010
Create Date: 2026-12-22 12:00:00.000000

The view is the single definition of a ShowPic Dataset v1 record (see SHOWPIC_DATASET_V1.md). It reads the salt for
workspace_hash from the session setting showpic.dataset_salt, which app.scripts.export_dataset sets from
DATASET_EXPORT_SALT; selecting from the view in a session without it fails ("unrecognized configuration parameter"),
so the view can never emit an unsalted hash or fall back to a default salt. Raw workspace ids are never selected.

Any change to the filters, the label or the privacy gate below is a new view (v_generation_record_v2) and a major
dataset version, never an edit of this one.
"""

import sqlalchemy as sa

from alembic import op

revision = "0011"
down_revision = "0010"
branch_labels = None
depends_on = None

VIEW = "v_generation_record_v1"

# current_setting() alone is not enough: once a session has set a custom setting, later transactions on the same
# (pooled) connection read it as '' instead of failing, which would hash with an empty salt. This refuses both.
SALT_FN_SQL = """
CREATE FUNCTION showpic_dataset_salt() RETURNS text LANGUAGE plpgsql STABLE AS $$
DECLARE
    s text := current_setting('showpic.dataset_salt', true);
BEGIN
    IF s IS NULL OR length(s) < 16 THEN
        RAISE EXCEPTION 'showpic.dataset_salt is not set (app.scripts.export_dataset sets it from DATASET_EXPORT_SALT)';
    END IF;
    RETURN s;
END
$$
"""

# The photoshoot an image descends from, or NULL when its lineage is not entirely ShowPic-generated and consented.
# A tool run qualifies only when its input is a ShowPic output (preset_snapshot.source_output_id, never an upload),
# that output's shoot qualifies in turn, the chain ends at a photoshoot, and every shoot on it passes the consent
# gates. Tool runs on uploaded photos or on garment photos therefore never reach the dataset views.
LINEAGE_FN_SQL = """
CREATE FUNCTION showpic_lineage_root(p_shoot uuid) RETURNS uuid LANGUAGE sql STABLE AS $$
WITH RECURSIVE chain(shoot_id, depth) AS (
    SELECT p_shoot, 0
    UNION ALL
    SELECT o.shoot_id, c.depth + 1
    FROM chain c
    JOIN shoots s ON s.id = c.shoot_id
    JOIN outputs o ON o.id = (s.preset_snapshot ->> 'source_output_id')::uuid
    WHERE s.tool <> 'photoshoot' AND c.depth < 16
),
checked AS (
    SELECT c.shoot_id, c.depth, s.tool,
           NOT (s.model_ref_mode = 'same_person' AND COALESCE(bm.consent_confirmed, false) = false)
           AND NOT (s.brand_model_id IS NOT NULL AND bm.is_house = false AND bm.consent_confirmed = false)
           AND (s.tool = 'photoshoot'
                OR (s.preset_snapshot ->> 'source_output_id' IS NOT NULL
                    AND COALESCE(s.preset_snapshot ->> 'uploaded', 'false') = 'false')) AS ok
    FROM chain c
    JOIN shoots s ON s.id = c.shoot_id
    LEFT JOIN brand_models bm ON bm.id = s.brand_model_id
)
SELECT CASE WHEN bool_and(ok) THEN (SELECT shoot_id FROM checked WHERE tool = 'photoshoot' ORDER BY depth LIMIT 1) END
FROM checked
$$
"""

# Storage keys are ws/{workspace_id}/...: they would leak the raw workspace id, so none is selected. JSONB columns
# that can hold one are scrubbed: generation_meta.references (tool source keys), generation_meta.preview.owner (the
# forensic-watermark user id), redo_reasons[].previous_key and the free-text redo note.
VIEW_SQL = f"""
CREATE VIEW {VIEW} AS
SELECT
    o.id                                            AS output_id,
    o.shoot_id                                      AS shoot_id,
    s.garment_id                                    AS garment_id,
    s.brand_model_id                                AS brand_model_id,
    s.preset_id                                     AS preset_id,
    encode(sha256(convert_to(o.workspace_id::text || showpic_dataset_salt(), 'UTF8')), 'hex')
                                                    AS workspace_hash,
    o.created_at                                    AS created_at,
    o.position                                      AS position,
    s.tool                                          AS tool,
    -- a tool run's real parameters (photoshoots: NULL; their choices are in the preset/look/prompt columns), minus
    -- the legacy params that held uploaded reference keys
    CASE WHEN s.tool <> 'photoshoot'
         THEN s.params - 'pose_reference_key' - 'model_reference_key' - 'scene_reference_key'
    END                                             AS tool_params,
    lin.root_shoot_id                               AS root_shoot_id,
    rs.garment_id                                   AS root_garment_id,

    g.category                                      AS garment_category,
    g.garment_json                                  AS garment_attributes,
    g.confirmed                                     AS garment_confirmed,
    g.input_quality                                 AS garment_input_quality,

    bm.attributes                                   AS model_attributes,
    bm.is_house                                     AS model_is_house,
    s.model_ref_mode                                AS model_ref_mode,
    bm.consent_confirmed                            AS model_consent_confirmed,

    -- tool runs point preset_id at studio-white only to satisfy the FK: no preset for them
    CASE WHEN s.tool = 'photoshoot' THEN p.slug END    AS preset_slug,
    CASE WHEN s.tool = 'photoshoot' THEN p.kind END    AS preset_kind,
    CASE WHEN s.tool = 'photoshoot' THEN p.version END AS preset_version,
    s.preset_snapshot                               AS preset_snapshot,
    s.look                                          AS look,
    ARRAY(
        SELECT DISTINCT r ->> 'role'
        FROM jsonb_array_elements(s."references") AS r
        WHERE r ->> 'role' IS NOT NULL
        ORDER BY 1
    )                                               AS reference_roles,
    jsonb_array_length(s."references")              AS reference_count,

    s.prompt_mode                                   AS prompt_mode,
    o.prompt                                        AS prompt_text,
    (s.custom_prompt IS NOT NULL)                   AS has_custom_prompt,
    o.seed                                          AS seed,

    o.provider                                      AS provider,
    o.model                                         AS model_name,
    (o.generation_meta - 'references') #- '{{preview,owner}}'
                                                    AS generation_meta,

    o.status                                        AS output_status,
    o.qa_score                                      AS qa_score,
    o.qa_details                                    AS qa_details,
    o.redo_count                                    AS redo_count,
    COALESCE(
        (
            SELECT jsonb_agg(jsonb_build_object('reason', e.r -> 'reason', 'at', e.r -> 'at') ORDER BY e.n)
            FROM jsonb_array_elements(o.redo_reasons) WITH ORDINALITY AS e(r, n)
        ),
        '[]'::jsonb
    )                                               AS redo_reasons,
    o.kept_at                                       AS kept_at,
    CASE
        WHEN o.kept_at IS NOT NULL                 THEN 'keep'
        WHEN o.redo_count > 0                      THEN 'redo'
        WHEN o.status IN ('failed', 'needs_review') THEN 'reject'
        ELSE 'unlabeled'
    END                                             AS label,

    o.cost_usd                                      AS cost_usd,
    pc.shoot_cost_usd                               AS shoot_cost_usd,
    pc.shoot_latency_ms_p50                         AS shoot_latency_ms_p50,
    pc.provider_call_count                          AS provider_call_count,
    s.attempts                                      AS shoot_attempts,

    o.image_sha256                                  AS image_sha256,
    o.image_phash                                   AS image_phash,
    o.signature                                     AS signature
FROM outputs o
JOIN shoots s ON s.id = o.shoot_id
JOIN presets p ON p.id = s.preset_id
LEFT JOIN garments g ON g.id = s.garment_id
LEFT JOIN brand_models bm ON bm.id = s.brand_model_id
LEFT JOIN LATERAL (  -- one shoot per lateral row; no GROUP BY, so a shoot without calls gets count 0, cost/p50 NULL
    SELECT
        sum(c.cost_usd)                                          AS shoot_cost_usd,
        percentile_cont(0.5) WITHIN GROUP (ORDER BY c.latency_ms) AS shoot_latency_ms_p50,
        count(*)                                                 AS provider_call_count
    FROM provider_calls c
    WHERE c.shoot_id = s.id
) pc ON true
LEFT JOIN LATERAL (
    SELECT CASE WHEN s.tool = 'photoshoot' THEN s.id ELSE showpic_lineage_root(s.id) END AS root_shoot_id
) lin ON true
LEFT JOIN shoots rs ON rs.id = lin.root_shoot_id
WHERE s.status = 'done'
  AND o.status IN ('ready', 'needs_review', 'failed')
  AND o.image_key IS NOT NULL
  -- privacy gate 1: keeping a person's identity needs a consent record
  AND NOT (s.model_ref_mode = 'same_person' AND COALESCE(bm.consent_confirmed, false) = false)
  -- privacy gate 2: a brand's own (non-house) model needs consent even in inspiration mode
  AND NOT (s.brand_model_id IS NOT NULL AND bm.is_house = false AND bm.consent_confirmed = false)
  -- privacy gate 3: tool runs may edit uploaded photos of real people with no consent record. Only tool runs whose
  -- whole input lineage is ShowPic-generated and consented are kept (the exporter still drops them by default)
  AND lin.root_shoot_id IS NOT NULL
"""


def upgrade() -> None:
    # Nullable, no backfill here: run app.scripts.backfill_image_hashes after deploying
    existing = {column["name"] for column in sa.inspect(op.get_bind()).get_columns("outputs")}
    if "image_sha256" not in existing:
        op.add_column("outputs", sa.Column("image_sha256", sa.String(length=64), nullable=True))
    if "image_phash" not in existing:
        op.add_column("outputs", sa.Column("image_phash", sa.BigInteger(), nullable=True))
    # The concurrent index block commits earlier DDL before Alembic records the revision.
    # Re-running after a later migration fails must therefore be safe.
    op.execute(SALT_FN_SQL.replace("CREATE FUNCTION", "CREATE OR REPLACE FUNCTION", 1))
    op.execute(LINEAGE_FN_SQL.replace("CREATE FUNCTION", "CREATE OR REPLACE FUNCTION", 1))
    op.execute(VIEW_SQL.replace("CREATE VIEW", "CREATE OR REPLACE VIEW", 1))
    # CONCURRENTLY so a large outputs / provider_calls table keeps taking writes while the indexes build
    with op.get_context().autocommit_block():
        op.create_index(
            "ix_outputs_image_sha256", "outputs", ["image_sha256"], postgresql_concurrently=True, if_not_exists=True
        )
        op.create_index(
            "ix_outputs_image_phash", "outputs", ["image_phash"], postgresql_concurrently=True, if_not_exists=True
        )
        op.create_index(
            "ix_provider_calls_shoot", "provider_calls", ["shoot_id"], postgresql_concurrently=True, if_not_exists=True
        )


def downgrade() -> None:
    op.execute(f"DROP VIEW IF EXISTS {VIEW}")
    op.execute("DROP FUNCTION IF EXISTS showpic_dataset_salt()")
    op.execute("DROP FUNCTION IF EXISTS showpic_lineage_root(uuid)")
    op.drop_index("ix_provider_calls_shoot", table_name="provider_calls", if_exists=True)
    op.drop_index("ix_outputs_image_phash", table_name="outputs", if_exists=True)
    op.drop_index("ix_outputs_image_sha256", table_name="outputs", if_exists=True)
    op.drop_column("outputs", "image_phash")
    op.drop_column("outputs", "image_sha256")
