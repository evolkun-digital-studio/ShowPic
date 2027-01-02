"""Index the media used by blog articles and backfill existing links."""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import UUID

revision = "0038"
down_revision = "0037"
branch_labels = None
depends_on = None


def upgrade():
    # Older slugs with identical normalization could leave a category, tag, or author unlinked.
    op.execute("""
        WITH names AS (
            SELECT 'category' AS kind, category AS name FROM blog_posts
            UNION SELECT 'tag', jsonb_array_elements_text(tags) FROM blog_posts
            UNION SELECT 'author', author_name FROM blog_posts
        )
        INSERT INTO blog_terms (id, kind, slug, name)
        SELECT gen_random_uuid(), n.kind,
            coalesce(nullif(trim(both '-' from left(regexp_replace(lower(n.name), '[^a-z0-9]+', '-', 'g'), 80)), ''),
                     n.kind) || '-' || gen_random_uuid()::text, n.name
        FROM names n
        WHERE nullif(trim(n.name), '') IS NOT NULL
          AND NOT EXISTS (SELECT 1 FROM blog_terms t WHERE t.kind = n.kind AND t.name = n.name)
        ON CONFLICT DO NOTHING
    """)
    op.execute("""
        INSERT INTO blog_post_terms (post_id, term_id)
        SELECT p.id, t.id FROM blog_posts p JOIN blog_terms t ON
            (t.kind = 'category' AND t.name = p.category) OR
            (t.kind = 'author' AND t.name = p.author_name) OR
            (t.kind = 'tag' AND p.tags ? t.name)
        ON CONFLICT DO NOTHING
    """)
    op.create_table(
        "blog_post_media",
        sa.Column("post_id", UUID(as_uuid=True), sa.ForeignKey("blog_posts.id", ondelete="CASCADE"), primary_key=True),
        sa.Column("media_id", UUID(as_uuid=True), sa.ForeignKey("blog_media_assets.id", ondelete="RESTRICT"), primary_key=True),
    )
    op.create_index("ix_blog_post_media_media_id", "blog_post_media", ["media_id"])
    op.execute("ALTER TABLE blog_post_media ENABLE ROW LEVEL SECURITY")
    op.get_bind().exec_driver_sql("""
        WITH source_urls AS (
            SELECT id, cover_image AS url FROM blog_posts WHERE cover_image IS NOT NULL
            UNION ALL
            SELECT id, og_image FROM blog_posts WHERE og_image IS NOT NULL
            UNION ALL
            SELECT sources.id, images[1] FROM (
                SELECT id, content FROM blog_posts
                UNION ALL
                SELECT p.id, t.value->>'content' FROM blog_posts p
                CROSS JOIN LATERAL jsonb_each(coalesce(p.editorial->'translations', '{}')) t
                WHERE t.value->>'title' <> '' AND t.value->>'content' <> ''
            ) sources
            CROSS JOIN LATERAL regexp_matches(sources.content, '<img(?:[[:space:]]+[^>]*?)?[[:space:]]+src="([^"]+)"', 'gi') images
        ), media_refs AS (
            SELECT id, substring(url FROM
                '/(?:api/v1/blog|internal/admin/backend/blogs)/media/([a-f0-9-]{36})(?:[?#].*)?$') AS media_id
            FROM source_urls
        )
        INSERT INTO blog_post_media (post_id, media_id)
        SELECT r.id, a.id FROM media_refs r JOIN blog_media_assets a
            ON a.id = CASE WHEN r.media_id ~ '^[a-f0-9]{8}(-[a-f0-9]{4}){3}-[a-f0-9]{12}$'
                           THEN r.media_id::uuid END
        ON CONFLICT DO NOTHING
    """)


def downgrade():
    op.drop_table("blog_post_media")
