"""Written feedback, structured corrections, correction outcomes, shared weaknesses and training-photo consent.

Additive: existing ratings keep their id, label and signals. The new consent sits in its own table, so code that is
deployed before this migration can still load workspaces (login, shoots); only the feedback card is unavailable.
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB, UUID

revision = "0025"
down_revision = "0024"
branch_labels = None
depends_on = None

VIEW = "v_correction_pair_v1"
# Built on v_generation_record_v1, so it inherits that view's consent and privacy gates, plus the separate consent for
# photos and written feedback. A consent given before the current ml_consent_at belongs to an earlier agreement.
# Contact details a customer may have typed are masked.
VIEW_SQL = rf"""
CREATE VIEW {VIEW} AS
SELECT
    c.id AS correction_id, r.output_id, r.shoot_id, r.garment_id, r.root_shoot_id, r.root_garment_id,
    r.workspace_hash, c.created_at, r.tool, r.preset_slug, r.prompt_mode, r.garment_category,
    f.reference_model_id AS reference_id,
    b.id AS before_attempt_id, a.id AS after_attempt_id,
    b.image_sha256 AS before_image_sha256, a.image_sha256 AS image_sha256, a.image_phash AS image_phash,
    b.prompt AS before_prompt, a.prompt AS after_prompt,
    a.provider AS provider, a.model AS model_name,
    f.signals AS signals,
    regexp_replace(regexp_replace(regexp_replace(f.comment, '\S+@\S+', '[email]', 'g'),
        '(https?://|www\.)\S+', '[link]', 'gi'), '\+?\d[\d ()-]{{7,}}\d', '[number]', 'g') AS feedback_text,
    c.issues AS issues, c.checks AS checks, c.answer AS customer_answer,
    CASE WHEN c.answer IN ('yes', 'partially') THEN 'after' END AS preferred,
    (c.answer = 'yes' AND NOT jsonb_path_exists(c.checks, '$.*.verdict ? (@ == "worse")')) IS TRUE
        AS verified_improvement,
    COALESCE('fixed:' || c.answer, 'unanswered') AS label
FROM correction_outcomes c
JOIN generation_feedback f ON f.id = c.feedback_id AND f.deleted_at IS NULL
JOIN output_attempts a ON a.id = c.after_attempt_id AND a.image_key IS NOT NULL
JOIN output_attempts b ON b.id = c.before_attempt_id AND b.image_key IS NOT NULL
JOIN v_generation_record_v1 r ON r.output_id = c.output_id
JOIN workspaces w ON w.id = c.workspace_id AND w.ml_consent
JOIN training_consents t ON t.workspace_id = c.workspace_id AND t.granted_at >= w.ml_consent_at
WHERE f.updated_at >= w.ml_consent_at
"""


def upgrade() -> None:
    fk = lambda target, rule="CASCADE": sa.ForeignKey(target, ondelete=rule)  # noqa: E731
    t = "generation_feedback"
    op.add_column(t, sa.Column("user_id", UUID(as_uuid=True), fk("users.id", "SET NULL")))
    op.add_column(t, sa.Column("shoot_id", UUID(as_uuid=True), fk("shoots.id")))
    op.add_column(t, sa.Column("attempt_id", UUID(as_uuid=True), fk("output_attempts.id", "SET NULL")))
    op.add_column(t, sa.Column("reference_model_id", sa.String(100)))
    op.add_column(t, sa.Column("comment", sa.Text()))
    op.add_column(t, sa.Column("corrections", JSONB()))
    op.add_column(t, sa.Column("corrections_status", sa.String(20), server_default="none", nullable=False))
    op.add_column(t, sa.Column("generation_config", JSONB(), server_default="{}", nullable=False))
    op.add_column(t, sa.Column("revision", sa.Integer(), server_default="1", nullable=False))
    op.add_column(t, sa.Column("undo", JSONB()))
    op.add_column(t, sa.Column("deleted_at", sa.DateTime(timezone=True)))
    op.add_column(t, sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False))
    op.execute("UPDATE generation_feedback f SET created_at = f.updated_at, shoot_id = o.shoot_id "
               "FROM outputs o WHERE o.id = f.output_id")  # fmt: skip
    op.create_check_constraint("ck_generation_feedback_comment", t, "char_length(comment) <= 1000")
    op.create_check_constraint("ck_generation_feedback_corrections", t,
                               "corrections_status IN ('none', 'pending', 'ready')")  # fmt: skip
    op.create_index("ix_generation_feedback_output", t, ["output_id", "created_at"])

    op.create_table(
        "correction_outcomes",
        sa.Column("id", UUID(as_uuid=True), primary_key=True),
        sa.Column("workspace_id", UUID(as_uuid=True), fk("workspaces.id"), nullable=False),
        sa.Column("output_id", UUID(as_uuid=True), fk("outputs.id"), nullable=False),
        sa.Column("feedback_id", UUID(as_uuid=True), fk("generation_feedback.id"), nullable=False),
        sa.Column("before_attempt_id", UUID(as_uuid=True), fk("output_attempts.id", "SET NULL")),
        sa.Column("after_attempt_id", UUID(as_uuid=True), fk("output_attempts.id"), nullable=False),
        sa.Column("issues", JSONB(), nullable=False),
        sa.Column("checks", JSONB(), nullable=False),
        sa.Column("answer", sa.String(20)),
        sa.Column("answered_at", sa.DateTime(timezone=True)),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.UniqueConstraint("after_attempt_id", name="uq_correction_outcomes_after"),
        sa.CheckConstraint("answer IN ('yes', 'partially', 'no')", name="ck_correction_outcomes_answer"),
    )
    op.create_index("ix_correction_outcomes_workspace", "correction_outcomes", ["workspace_id", "created_at"])
    op.create_table(
        "global_weaknesses",  # counts only: no workspace, user, image or text
        sa.Column("id", UUID(as_uuid=True), primary_key=True),
        sa.Column("garment_category", sa.String(50), nullable=False),
        sa.Column("category", sa.String(30), nullable=False),
        sa.Column("problem", sa.String(30), nullable=False),
        sa.Column("images", sa.Integer(), nullable=False),
        sa.Column("workspaces", sa.Integer(), nullable=False),
        sa.Column("rated_images", sa.Integer(), nullable=False),
        sa.Column("enabled", sa.Boolean(), server_default=sa.false(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.UniqueConstraint("garment_category", "category", "problem", name="uq_global_weaknesses"),
    )
    op.create_table(
        "training_consents",
        sa.Column("workspace_id", UUID(as_uuid=True), fk("workspaces.id"), primary_key=True),
        sa.Column("granted_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("policy_version", sa.String(40), nullable=False),
    )
    op.execute(VIEW_SQL)


def downgrade() -> None:
    op.execute(f"DROP VIEW IF EXISTS {VIEW}")
    for table in ("training_consents", "global_weaknesses", "correction_outcomes"):
        op.drop_table(table)
    t = "generation_feedback"
    # Without its text a comment-only row means nothing to the older code
    op.execute("DELETE FROM generation_feedback WHERE source = 'explicit' AND label IS NULL AND comment IS NOT NULL")
    op.drop_index("ix_generation_feedback_output", table_name=t)
    op.drop_constraint("ck_generation_feedback_corrections", t)
    op.drop_constraint("ck_generation_feedback_comment", t)
    for column in ("created_at", "deleted_at", "undo", "revision", "generation_config", "corrections_status",
                   "corrections", "comment", "reference_model_id", "attempt_id", "shoot_id", "user_id"):  # fmt: skip
        op.drop_column(t, column)
