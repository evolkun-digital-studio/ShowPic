"""Shoot Option 2: model identities, their photos, and which identity a shoot used.

Additive. The new shoots columns are nullable and unknown to the Option 1 code (app.identity.store reads them on its
own), so shoots keep working before and after this migration. The dataset views keep their columns and leave out
Option 2 images: they show a real, authorised model, and that authorisation does not cover training data.

Both new tables hold photos of people: row level security is on with no policy, so on Supabase only the server's own
connection (the owner) can read them, never the public data API.
"""

import importlib.util
from pathlib import Path

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB, UUID

revision = "0026"
down_revision = "0025"
branch_labels = None
depends_on = None

MODE = "MODEL_IDENTITY_REFERENCE"
TABLES = ("model_identities", "model_identity_assets")
SHOOT_COLUMNS = ("generation_mode", "selected_model_id", "selected_model_version", "reference_image_id",
                 "identity_pipeline_version", "identity_validation_status")  # fmt: skip


def _record_view_sql() -> str:
    """The 0012 definition (migrations are immutable once released)."""
    path = Path(__file__).with_name("0012_resolved_look.py")
    spec = importlib.util.spec_from_file_location("m0012", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module.record_view_sql()


def _without_identity_shoots(sql: str) -> str:
    anchor = "  AND s.status = 'done'"
    if sql.count(anchor) != 1:
        raise RuntimeError("dataset view anchor not found exactly once")
    return sql.replace(anchor, f"{anchor}\n  AND s.generation_mode IS DISTINCT FROM '{MODE}'  -- 0026")


def upgrade() -> None:
    uid = lambda: UUID(as_uuid=True)  # noqa: E731
    now = lambda: sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False)  # noqa: E731
    op.create_table(
        "model_identities",
        sa.Column("id", uid(), primary_key=True),
        sa.Column("name", sa.String(100), nullable=False),
        sa.Column("collection", sa.String(10), nullable=False),
        sa.Column("primary_asset_id", uid()),
        sa.Column("status", sa.String(20), server_default="needs_review", nullable=False),
        sa.Column("is_active", sa.Boolean(), server_default=sa.false(), nullable=False),
        sa.Column("authorization_status", sa.String(20), server_default="pending", nullable=False),
        sa.Column("authorization_note", sa.String(500)),
        sa.Column("authorized_at", sa.DateTime(timezone=True)),
        # the approved version customers get (0 = none yet) and the one being prepared (null = none)
        sa.Column("asset_version", sa.Integer(), server_default="0", nullable=False),
        sa.Column("draft_version", sa.Integer()),
        sa.Column("draft_status", sa.String(20)),
        sa.Column("draft_error", sa.String(500)),
        sa.Column("processing_started_at", sa.DateTime(timezone=True)),
        sa.Column("sort_order", sa.Integer(), server_default="0", nullable=False),
        sa.Column("archived_at", sa.DateTime(timezone=True)),
        now(),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.CheckConstraint("collection IN ('male', 'female')", name="ck_model_identities_collection"),
        sa.CheckConstraint("status IN ('processing', 'ready', 'needs_review', 'failed')", name="ck_model_identities_status"),
        sa.CheckConstraint("draft_status IN ('processing', 'needs_review', 'failed')", name="ck_model_identities_draft"),
        sa.CheckConstraint("authorization_status IN ('pending', 'authorized', 'revoked')",
                           name="ck_model_identities_authorization"),
        sa.CheckConstraint("asset_version >= 0", name="ck_model_identities_version"),
    )  # fmt: skip
    op.create_index("ix_model_identities_picker", "model_identities", ["collection", "sort_order", "created_at"])
    op.create_table(
        "model_identity_assets",
        sa.Column("id", uid(), primary_key=True),
        sa.Column("model_id", uid(), sa.ForeignKey("model_identities.id", ondelete="CASCADE"), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("storage_key", sa.String(500), nullable=False),
        sa.Column("asset_type", sa.String(20), nullable=False),  # original | crop | thumbnail | head
        sa.Column("viewing_angle", sa.String(30), nullable=False),  # app.identity.sheet.ROLES, or "sheet"
        sa.Column("source_asset_id", uid(), sa.ForeignKey("model_identity_assets.id", ondelete="CASCADE")),
        sa.Column("crop_box", JSONB()),  # {x, y, w, h (0..1 of the upright original), rotation}
        sa.Column("confidence", sa.Numeric(4, 3)),
        sa.Column("flags", JSONB(), server_default="[]", nullable=False),
        sa.Column("quality", JSONB(), server_default="{}", nullable=False),
        sa.Column("is_primary", sa.Boolean(), server_default=sa.false(), nullable=False),
        sa.Column("is_thumbnail", sa.Boolean(), server_default=sa.false(), nullable=False),
        sa.Column("review_decision", sa.String(20), server_default="proposed", nullable=False),
        sa.Column("validation_status", sa.String(20), server_default="pending", nullable=False),
        sa.Column("sha256", sa.String(64), nullable=False),
        sa.Column("width", sa.Integer(), nullable=False),
        sa.Column("height", sa.Integer(), nullable=False),
        now(),
        sa.CheckConstraint("asset_type IN ('original', 'crop', 'thumbnail', 'head')", name="ck_model_identity_assets_type"),
        sa.CheckConstraint("review_decision IN ('proposed', 'accepted', 'edited', 'added', 'removed')",
                           name="ck_model_identity_assets_decision"),
        sa.CheckConstraint("validation_status IN ('pending', 'valid', 'review', 'rejected')",
                           name="ck_model_identity_assets_validation"),
    )  # fmt: skip
    op.create_index("ix_model_identity_assets_model", "model_identity_assets", ["model_id", "version"])
    op.create_index("ix_model_identity_assets_source", "model_identity_assets", ["source_asset_id"])
    op.create_index("uq_model_identity_assets_primary", "model_identity_assets", ["model_id", "version"], unique=True,
                    postgresql_where=sa.text("is_primary"))  # fmt: skip
    op.create_foreign_key("fk_model_identities_primary_asset", "model_identities", "model_identity_assets",
                          ["primary_asset_id"], ["id"], ondelete="SET NULL")  # fmt: skip
    op.create_index("ix_model_identities_primary_asset", "model_identities", ["primary_asset_id"])
    for table in TABLES:
        op.execute(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY")

    op.add_column("shoots", sa.Column("generation_mode", sa.String(40)))
    # RESTRICT: a model with shoots is archived, never deleted
    op.add_column("shoots", sa.Column("selected_model_id", uid(), sa.ForeignKey("model_identities.id", ondelete="RESTRICT",
                                                                               name="fk_shoots_selected_model")))  # fmt: skip
    op.add_column("shoots", sa.Column("selected_model_version", sa.Integer()))
    op.add_column("shoots", sa.Column("reference_image_id", sa.String(100)))
    op.add_column("shoots", sa.Column("identity_pipeline_version", sa.String(40)))
    op.add_column("shoots", sa.Column("identity_validation_status", sa.String(20)))
    op.create_check_constraint(
        "ck_shoots_generation_mode", "shoots",
        f"generation_mode IS NULL OR generation_mode = 'REFERENCE_LOCKED' OR (generation_mode = '{MODE}' AND "
        "selected_model_id IS NOT NULL AND selected_model_version IS NOT NULL AND reference_image_id IS NOT NULL)",
    )  # fmt: skip
    op.create_check_constraint(
        "ck_shoots_identity_validation", "shoots",
        "identity_validation_status IN ('pending', 'verified', 'unverified', 'failed', 'not_applicable')",
    )  # fmt: skip
    op.create_index("ix_shoots_selected_model", "shoots", ["selected_model_id"],
                    postgresql_where=sa.text("selected_model_id IS NOT NULL"))  # fmt: skip
    op.execute(_without_identity_shoots(_record_view_sql()))


def downgrade() -> None:
    op.execute(_record_view_sql())
    op.drop_index("ix_shoots_selected_model", table_name="shoots")
    op.drop_constraint("ck_shoots_identity_validation", "shoots")
    op.drop_constraint("ck_shoots_generation_mode", "shoots")
    for column in reversed(SHOOT_COLUMNS):
        op.drop_column("shoots", column)
    op.drop_constraint("fk_model_identities_primary_asset", "model_identities")
    for table in reversed(TABLES):
        op.drop_table(table)
