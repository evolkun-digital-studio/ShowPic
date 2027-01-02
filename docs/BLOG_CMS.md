# Blog CMS

## BrandWorks comparison

The reference review covered the adjacent BrandWorks checkout's admin list, editor and content analyzer, editorial calendar, API handlers, MongoDB repositories, media library, public pages, sitemap and scheduled jobs.

| Area | BrandWorks | DrapeCam / ShowPic |
| --- | --- | --- |
| Dashboard | Search, status and article-type filters, sorting, trash, bulk actions and duplication | Server-side search, status, category and article-type filters, pagination, view counts, archive, restorable trash and bulk changes |
| Editorial workflow | Drafts, review, scheduling, revision comparison and restore | Same workflow through the existing site-admin session, with a publishing calendar and overdue indicators |
| Editing | Rich editing, focus view, recovery, preview, export, image controls and table tools | Visual and HTML editing, local recovery, server draft autosave, accessible preview, HTML export, image sizing and captions, and table insertion and editing |
| Media | Shared asset library, metadata, reuse and restore | Blog media library using existing S3-compatible storage, searchable paging, WebP optimization, alt text, captions and reversible archival |
| Discovery | Search and sharing metadata, canonical URLs, SEO/AEO/GEO scoring, custom metadata and sitemap | Search/social previews, robots controls, canonical URLs, article and breadcrumb JSON-LD, filtered XML sitemap, redirects, local editorial checks and permitted custom metadata |
| Content | Journal/news, translations, takeaways, FAQs, expert quotes, callouts and discovery fields | Journal/news with localized article URLs and alternate-language metadata, plus the editorial fields rendered on the article or used in its metadata |
| Public and settings | Article index and detail pages, sharing and related articles | Server-rendered index, article, category and tag pages, live settings, page size and visibility controls, sharing, related articles and product CTA |
| Roles and infrastructure | MongoDB, admin/editor role separation and job endpoints | Postgres, existing site-admin role, S3-compatible storage and the existing Celery Beat maintenance worker |

BrandWorks-specific differences include the standalone editor role, its exact scoring formulas and readability report, site-wide media sharing, and editor shortcuts such as slash commands, drag-to-resize and split image-and-text blocks. Review is available to existing site administrators. Translations are edited locally and do not call a translation service.

## Routes and API

The sidebar opens Blogs. Inside the section, the blog navigation links to All Blogs, Create Blog, Categories, Tags, Authors, Media Library, Blog Settings and the Publishing Calendar. Public routes are `/blog`, `/blog/{slug}`, `/blog/category/{slug}`, `/blog/tag/{slug}`, `/sitemap.xml`, and `/robots.txt`.

Admin API routes below are relative to `/v1/admin/blogs`. They require the existing site-admin session. The web application uses its same-origin admin proxy and HttpOnly cookie.

| Method and path | Use |
| --- | --- |
| GET `/` | Article summaries and dashboard totals. Query options include `q`, `status`, `sort`, `category`, `content_type`, `page` and `limit`. |
| POST `/` | Create a draft or publish with content. Omit the slug to generate it from the title. |
| GET, PUT, DELETE `/{id}` | Load, save or move an article to Deleted. Include `expected_updated_at` on updates for conflict detection. |
| PATCH `/{id}/status/{action}` | `publish`, `unpublish`, `archive`, `restore` or `delete`. |
| POST `/bulk` | Apply a status action to up to 100 IDs in a single transaction. |
| PATCH `/{id}/schedule`, `/{id}/unschedule` | Set a future timezone-aware `scheduled_at` date or clear the schedule. |
| PATCH `/{id}/restore`, `/{id}/review` | Restore a deleted or archived article and record editorial review status and notes, respectively. |
| POST `/{id}/duplicate` | Copy the content and editorial fields into a new draft with its own slug. |
| GET `/{id}/revisions`, `/{id}/revisions/{left_id}/compare/{right_id}` | List or compare stored article versions. |
| POST `/{id}/revisions/{revision_id}/restore` | Apply previous content while preserving the current publishing state. |
| GET, POST `/catalog/{kind}` | List or create a category, tag or author. |
| PUT, DELETE `/catalog/{kind}/{id}` | Update a catalog entry or delete it if unused. |
| GET, POST `/media` | Browse assets or upload an image as multipart field `file`. The list accepts `q`, `page`, `limit` and `archived`. |
| GET, PATCH `/media/{id}` | Retrieve private preview bytes or update an asset's alt text, caption and archival state. |
| GET, PUT `/configuration/settings` | Read or replace blog settings. |
| GET, POST `/configuration/redirects` | List or register a source slug for an existing article. |
| DELETE `/configuration/redirects/{slug}` | Remove a redirect. |

Public API routes below are relative to `/v1/blog`.

| Method and path | Use |
| --- | --- |
| GET `/` | Published summaries for existing API clients. |
| GET `/feed` | Paginated listing with settings and featured items. Accepts `q`, `page`, and optional `kind` and `slug`. |
| GET `/{slug}` | Published article, or its current slug for a moved URL. Accepts a supported `lang` query parameter. |
| POST `/{slug}/views` | Rate-limited view count. |
| GET `/media/{id}` | Image bytes and conditional GET for an asset referenced by live content or public blog settings. |
| GET `/sitemap` | Slugs and timestamps for indexable published articles. |

## Database and operations

- Revision `0037` adds post editorial and discovery fields, media metadata, taxonomy and its article relationships, settings and redirect tables. It backfills taxonomy and reading times from existing posts.
- Revision `0038` recovers taxonomy entries whose normalized slugs collided and adds the indexed `blog_post_media` relationship and backfills references in cover images, social images and article bodies. It preserves existing assets and articles. Older media files keep their stored format.
- Apply the migrations using the project's normal `alembic upgrade head` deployment step. Set `NEXT_PUBLIC_SITE_URL` to the production origin before building the web image, and keep Celery Beat and a worker consuming the `maintenance` queue running. Beat checks for due articles every minute. The worker locks due rows and records each publication in the audit log.
- Public article and sitemap reads reflect publishing and slug changes on the next request. Public blog images use conditional requests after a visibility check. Archived media stays available to published articles that already reference it.

## Security and data recovery

Site-admin authorization is enforced by FastAPI and by the web admin proxy. Unpublished pages are inaccessible from public article routes and drafts are previewed inside the admin editor with private image URLs. Server-side HTML allowlisting strips scripts, embedded documents, event handlers and unsafe URL schemes. Image uploads are limited by size and verified format before re-encoding. Mutations are recorded in the existing audit log. The system uses Postgres constraints and bound queries, locks slug updates, and supports revision restore and recoverable deletion.

## Verification

The browser workflow passed against the Next.js production build and again in development with inline image insertion and calendar coverage. The test stack used a disposable database with isolated Redis namespaces and a separate storage bucket. API tests exercise role checks, sanitized drafts, private and public media, review, publishing, archive, redirects, settings, sitemap eligibility and the scheduled worker. All 93 web unit tests and all three blog integration tests passed. The Next.js build, typecheck and focused ESLint checks also passed. The scheduler test invokes the real task after advancing a test article's scheduled time. Search engine crawling and indexing depend on the deployed domain and crawler decisions.


## Implementation files

| Area | Files |
| --- | --- |
| Admin navigation and routes | `apps/web/src/components/AdminSidebar.tsx`, `apps/web/src/app/admin/(protected)/blog/`, `apps/web/src/app/admin/blog/` |
| Public pages | `apps/web/src/app/blog/`, `apps/web/src/app/robots.ts`, `apps/web/src/app/sitemap.ts` |
| Web helpers and styling | `apps/web/src/lib/blog.ts`, `blog-admin.ts`, `blog-editor.ts`, `blog-server.ts` in the same library, plus `apps/web/src/app/globals.css` |
| Backend and access | `backend/app/modules/admin/blogs.py`, `blog_html.py`, `pictures.py`, `backend/app/main.py`, `apps/web/src/app/internal/admin/backend/[...path]/route.ts` |
| Persistence and scheduler | `backend/app/db/models.py`, `backend/alembic/versions/0029_blog_cms.py`, `backend/alembic/versions/0030_blog_media_links.py`, `backend/app/workers/celery_app.py`, `backend/app/workers/tasks.py` |
| Regression coverage | `backend/tests/test_blog_cms.py` |
