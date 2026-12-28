"""Add scheduling, SEO, recovery and revision data for the ShowPic blog CMS."""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0021"
down_revision = "0020"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("blog_posts", sa.Column("author_name", sa.String(100), nullable=False, server_default="ShowPic"))
    op.add_column("blog_posts", sa.Column("scheduled_at", sa.DateTime(timezone=True)))
    op.add_column("blog_posts", sa.Column("deleted_at", sa.DateTime(timezone=True)))
    op.add_column("blog_posts", sa.Column("cover_image_alt", sa.String(300), nullable=False, server_default=""))
    op.add_column("blog_posts", sa.Column("cover_image_title", sa.String(240)))
    op.add_column("blog_posts", sa.Column("cover_image_caption", sa.Text()))
    op.add_column("blog_posts", sa.Column("cover_image_description", sa.Text()))
    op.add_column("blog_posts", sa.Column("ai_summary", sa.Text()))
    op.add_column("blog_posts", sa.Column("key_takeaways", postgresql.JSONB(), nullable=False, server_default="[]"))
    op.add_column("blog_posts", sa.Column("faq", postgresql.JSONB(), nullable=False, server_default="[]"))
    op.add_column("blog_posts", sa.Column("callouts", postgresql.JSONB(), nullable=False, server_default="[]"))
    op.add_column("blog_posts", sa.Column("focus_keyword", sa.String(120)))
    op.add_column("blog_posts", sa.Column("secondary_keywords", postgresql.JSONB(), nullable=False, server_default="[]"))
    op.add_column("blog_posts", sa.Column("canonical_url", sa.String(1000)))
    op.add_column("blog_posts", sa.Column("robots_index", sa.Boolean(), nullable=False, server_default=sa.text("true")))
    op.add_column("blog_posts", sa.Column("og_title", sa.String(240)))
    op.add_column("blog_posts", sa.Column("og_description", sa.String(320)))
    op.add_column("blog_posts", sa.Column("og_image", sa.String(1000)))
    op.add_column("blog_posts", sa.Column("twitter_card", sa.String(40)))
    op.add_column("blog_posts", sa.Column("breadcrumb_enabled", sa.Boolean(), nullable=False, server_default=sa.text("true")))
    # Existing soft-deleted rows used a temporary status value. Keep their data and return their editorial state.
    op.execute("UPDATE blog_posts SET deleted_at = COALESCE(updated_at, now()), status = 'draft' WHERE status = 'deleted'")
    op.create_index("ix_blog_posts_schedule", "blog_posts", ["scheduled_at"], postgresql_where=sa.text("scheduled_at IS NOT NULL AND deleted_at IS NULL"))
    op.create_table(
        "blog_post_revisions",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("blog_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("author_name", sa.String(100), nullable=False, server_default="ShowPic"),
        sa.Column("snapshot", postgresql.JSONB(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.ForeignKeyConstraint(["blog_id"], ["blog_posts.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_blog_post_revisions_blog_id", "blog_post_revisions", ["blog_id"])


def downgrade() -> None:
    op.drop_index("ix_blog_post_revisions_blog_id", table_name="blog_post_revisions")
    op.drop_table("blog_post_revisions")
    op.drop_index("ix_blog_posts_schedule", table_name="blog_posts")
    for column in ("breadcrumb_enabled", "twitter_card", "og_image", "og_description", "og_title", "robots_index", "canonical_url", "secondary_keywords", "focus_keyword", "callouts", "faq", "key_takeaways", "ai_summary", "cover_image_description", "cover_image_caption", "cover_image_title", "cover_image_alt", "deleted_at", "scheduled_at", "author_name"):
        op.drop_column("blog_posts", column)
