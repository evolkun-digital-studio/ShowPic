"""Keep deleted ShowPic blog posts recoverable from the CMS."""

from alembic import op

revision = "0020"
down_revision = "0019"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.drop_constraint("ck_blog_posts_status", "blog_posts", type_="check")
    op.create_check_constraint(
        "ck_blog_posts_status",
        "blog_posts",
        "status IN ('draft', 'published', 'unpublished', 'deleted')",
    )


def downgrade() -> None:
    op.execute("UPDATE blog_posts SET status = 'draft' WHERE status = 'deleted'")
    op.drop_constraint("ck_blog_posts_status", "blog_posts", type_="check")
    op.create_check_constraint(
        "ck_blog_posts_status",
        "blog_posts",
        "status IN ('draft', 'published', 'unpublished')",
    )
