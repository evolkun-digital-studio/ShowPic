"""Add admin managed ShowPic blog posts."""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0019"
down_revision = "0018"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "blog_posts",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("title", sa.String(240), nullable=False, server_default=""),
        sa.Column("slug", sa.String(240), nullable=False),
        sa.Column("excerpt", sa.Text(), nullable=False, server_default=""),
        sa.Column("content", sa.Text(), nullable=False, server_default=""),
        sa.Column("cover_image", sa.String(1000)),
        sa.Column("category", sa.String(120)),
        sa.Column("tags", postgresql.JSONB(), nullable=False, server_default="[]"),
        sa.Column("seo_title", sa.String(240)),
        sa.Column("seo_description", sa.String(320)),
        sa.Column("status", sa.String(20), nullable=False, server_default="draft"),
        sa.Column("published_at", sa.DateTime(timezone=True)),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("slug", name="uq_blog_posts_slug"),
        sa.CheckConstraint("status IN ('draft', 'published', 'unpublished')", name="ck_blog_posts_status"),
    )
    op.create_index("ix_blog_posts_public", "blog_posts", ["status", "published_at"])


def downgrade() -> None:
    op.drop_index("ix_blog_posts_public", table_name="blog_posts")
    op.drop_table("blog_posts")
