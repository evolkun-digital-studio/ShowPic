"""Add editorial controls, a taxonomy catalog, blog settings and slug redirects."""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import JSONB, UUID

revision = "0037"
down_revision = "0036"
branch_labels = None
depends_on = None

POST_COLUMNS = (
    sa.Column("robots_follow", sa.Boolean(), nullable=False, server_default="true"),
    sa.Column("featured", sa.Boolean(), nullable=False, server_default="false"),
    sa.Column("views", sa.BigInteger(), nullable=False, server_default="0"),
    sa.Column("reading_minutes", sa.Integer(), nullable=False, server_default="1"),
    sa.Column("related_ids", JSONB(), nullable=False, server_default="[]"),
    sa.Column("editorial", JSONB(), nullable=False, server_default="{}"),
    sa.Column("review_status", sa.String(24), nullable=False, server_default="draft"),
    sa.Column("review_note", sa.Text()),
)
MEDIA_COLUMNS = (
    sa.Column("alt_text", sa.String(300), nullable=False, server_default=""),
    sa.Column("caption", sa.String(400), nullable=False, server_default=""),
    sa.Column("archived_at", sa.DateTime(timezone=True)),
)


def upgrade():
    op.drop_constraint("ck_blog_posts_status", "blog_posts", type_="check")
    op.create_check_constraint("ck_blog_posts_status", "blog_posts",
                               "status IN ('draft', 'published', 'unpublished', 'archived', 'deleted')")
    op.execute("UPDATE blog_posts SET deleted_at = coalesce(deleted_at, updated_at), status = 'draft' WHERE status = 'deleted'")
    for table, columns in (("blog_posts", POST_COLUMNS), ("blog_media_assets", MEDIA_COLUMNS)):
        for column in columns:
            op.add_column(table, column)
    op.create_table(
        "blog_terms", sa.Column("id", UUID(as_uuid=True), primary_key=True),
        sa.Column("kind", sa.String(12), nullable=False),
        sa.Column("slug", sa.String(120), nullable=False),
        sa.Column("name", sa.String(120), nullable=False),
        sa.Column("description", sa.Text(), nullable=False, server_default=""),
        sa.Column("image", sa.String(1000)),
        sa.UniqueConstraint("kind", "slug"), sa.UniqueConstraint("kind", "name"),
        sa.CheckConstraint("kind IN ('category', 'tag', 'author')"),
    )
    op.create_table(
        "blog_settings", sa.Column("id", sa.Integer(), primary_key=True, autoincrement=False),
        sa.Column("config", JSONB(), nullable=False), sa.CheckConstraint("id = 1"),
    )
    op.create_table(
        "blog_post_terms",
        sa.Column("post_id", UUID(as_uuid=True), sa.ForeignKey("blog_posts.id", ondelete="CASCADE"), primary_key=True),
        sa.Column("term_id", UUID(as_uuid=True), sa.ForeignKey("blog_terms.id", ondelete="RESTRICT"), primary_key=True),
    )
    op.create_index("ix_blog_post_terms_term_id", "blog_post_terms", ["term_id"])
    op.create_table(
        "blog_redirects", sa.Column("slug", sa.String(240), primary_key=True),
        sa.Column("post_id", UUID(as_uuid=True), sa.ForeignKey("blog_posts.id", ondelete="CASCADE"), nullable=False),
    )
    for table in ("blog_terms", "blog_settings", "blog_redirects", "blog_post_terms"):
        op.execute(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY")
    op.create_index("ix_blog_redirects_post_id", "blog_redirects", ["post_id"])
    op.create_index("ix_blog_public_feed", "blog_posts", ["published_at", "id"],
                    postgresql_where=sa.text("status = 'published' AND deleted_at IS NULL"))
    op.create_index("ix_blog_scheduled_queue", "blog_posts", ["scheduled_at"],
                    postgresql_where=sa.text("scheduled_at IS NOT NULL AND deleted_at IS NULL"))
    op.create_index("ix_blog_tag_search", "blog_posts", ["tags"], postgresql_using="gin")
    op.execute("""
        INSERT INTO blog_terms (id, kind, slug, name)
        SELECT gen_random_uuid(), kind, slug, name FROM (
            SELECT DISTINCT ON (kind, slug) kind, slug, name FROM (
                SELECT kind, name, coalesce(nullif(left(trim(both '-' from
                    regexp_replace(lower(name), '[^a-z0-9]+', '-', 'g')), 120), ''), 'article') AS slug
                FROM (
                    SELECT 'category' AS kind, category AS name FROM blog_posts
                    UNION ALL SELECT 'tag', jsonb_array_elements_text(tags) FROM blog_posts
                    UNION ALL SELECT 'author', author_name FROM blog_posts
                ) names WHERE nullif(trim(name), '') IS NOT NULL
            ) slugs ORDER BY kind, slug, name
        ) terms
    """)
    op.execute("""
        INSERT INTO blog_post_terms (post_id, term_id)
        SELECT p.id, t.id FROM blog_posts p JOIN blog_terms t ON
            (t.kind = 'category' AND t.name = p.category) OR
            (t.kind = 'author' AND t.name = p.author_name) OR
            (t.kind = 'tag' AND p.tags ? t.name)
    """)
    op.execute(r"""
        UPDATE blog_posts SET reading_minutes = greatest(1, ceil(
            cardinality(regexp_split_to_array(trim(regexp_replace(content, '<[^>]+>', ' ', 'g')), '\s+')) / 220.0))
    """)


def downgrade():
    op.execute("UPDATE blog_posts SET status = 'unpublished' WHERE status = 'archived'")
    op.drop_constraint("ck_blog_posts_status", "blog_posts", type_="check")
    op.create_check_constraint("ck_blog_posts_status", "blog_posts",
                               "status IN ('draft', 'published', 'unpublished', 'deleted')")
    for name in ("ix_blog_tag_search", "ix_blog_scheduled_queue", "ix_blog_public_feed"):
        op.drop_index(name, table_name="blog_posts")
    for table in ("blog_redirects", "blog_settings", "blog_post_terms", "blog_terms"):
        op.drop_table(table)
    for table, columns in (("blog_posts", POST_COLUMNS), ("blog_media_assets", MEDIA_COLUMNS)):
        for column in columns:
            op.drop_column(table, column.name)
