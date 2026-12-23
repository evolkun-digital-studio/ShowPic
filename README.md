# AI Fashion Photoshoot Studio

Phase-1 web app from the system design (v1.0, with the accuracy and reliability fixes from the review).
Next.js front end, FastAPI back end, PostgreSQL + pgvector, Redis, Celery workers, S3-compatible storage.
Everything runs in Docker.

## Start the servers (frontend + backend)

Everything — the **backend** (FastAPI API, Celery worker, Celery beat) and the **frontend** (Next.js web
app) — runs with one command via Docker Compose. You only need Docker Desktop; Node and Python are **not**
required on your machine because each service runs in its own container.

```bash
cp .env.example .env          # first time only; leave OPENAI_API_KEY empty to use the free mock provider
docker compose up --build     # add -d to run detached (in the background)
```

The first run builds the images and can take a few minutes. On later runs drop `--build` for a faster start:

```bash
docker compose up             # start again
docker compose up -d          # start in the background
docker compose down           # stop everything (add -v to also wipe the database + storage)
docker compose logs -f        # follow logs (or: docker compose logs -f api web worker)
```

Compose brings up the services in order: `db` → `redis` → `minio` → `migrate` (runs migrations, seeds
presets, creates the storage bucket, then exits) → `api` → `worker` + `beat` → `web`. The web container
waits until the API is healthy, so `http://localhost:3000` is ready once startup finishes.

| What | URL / address | Login |
|---|---|---|
| **Frontend** — Web app | http://localhost:3000 | — |
| **Backend** — API docs (Swagger) | http://localhost:8000/docs | — |
| Backend — health check | http://localhost:8000/healthz | — |
| Storage console (images) | http://localhost:9001 | minioadmin / minioadmin |
| Postgres | localhost:5433 | studio / studio |
| Redis | localhost:6380 | — |

The browser only needs port **3000**: the Next.js server proxies `/api/*` to the API container, so the
frontend and backend share one origin. Ports 8000/9000/9001/5433/6380 are published for local debugging only.

Sign up, upload a Apparel photo, confirm its details, start a shoot, then keep or redo images.
New accounts get 20 credits; the Credits page has an "Add 50 test credits" button in development.

### Homepage hero images

Sign in and find your user ID in the authenticated `GET /api/v1/auth/me` response (or the `/v1/auth/me` API endpoint). Add it to `SITE_ADMIN_USER_IDS` in `.env` (comma-separated for multiple administrators) and restart the API. Visit `/admin/homepage` while signed in to upload or replace the apparel, AI model and final result photos. Only the configured account IDs can make changes; workspace admin roles do not grant site-wide access. JPEG, PNG and WebP images are supported, up to `MAX_UPLOAD_BYTES` (20 MB by default). Until you upload an image, the bundled example remains visible.

Images are stored in the configured S3-compatible bucket under `site/homepage/hero/` and served by the API, so the bucket need not be public. Configure the backend S3 endpoint, bucket and credentials for Cloudflare R2 in production. The local Compose file overrides the endpoints to use MinIO; use production deployment settings without those overrides for R2. No storage credentials are exposed to the browser.

To use real image generation, put your key in `.env` (`OPENAI_API_KEY=...`) and restart `api` and `worker`.
Model names, size and quality are set in `.env`; verify prices in `backend/app/ai/providers/openai_provider.py`.

### Model library (Scenario shoot)

The **Scenario shoot** tool (`/model-shoot/scenario-shoot`) dresses a model in the uploaded garment and stages the
photo like one of our own reference photos: same location, background, camera angle, framing, pose and light.
Genders, scenarios and refine chips all come from the tagged library, so add photos to change what users see.

**Add model images and re-index**

1. Put the photos (jpg, jpeg, png or webp) in `backend/assets/models/` (subfolders are fine), or point
   `MODEL_LIBRARY_DIR` at another folder.
2. Make sure `OPENAI_API_KEY` is set; `VISION_MODEL` (default `gpt-4.1-mini`) tags each photo.
3. Run the indexer:

   ```bash
   docker compose run --rm -v ./backend/assets:/app/assets -v ./backend/scripts:/app/scripts api \
     python scripts/index_model_library.py
   # or on the host, from backend/:  python scripts/index_model_library.py
   ```

The script is incremental: photos it has already tagged (same file hash) are kept, new or changed photos are
tagged, and photos deleted from the folder are removed. A tag that fails validation is retried once, and the
photo is skipped and logged if it still fails. The script then rebuilds the 10 scenarios (studio, plain,
outdoor-daylight, street, staircase, terrace, indoor, golden-hour, night, random). It writes a backup to
`<library>/model_library.json` and prints a table of photo counts by gender, scenario, time of day and angle.

- `--force` re-tags every photo (for example after changing `VISION_MODEL`).
- `--from-json path/to/model_library.json` restores tags from a backup without calling the vision model.
- A scenario is shown for a gender only when it has at least one photo of that gender. Scenario rules live in
  `backend/app/modules/scenarios/library.py`.

API (behind the `/api` proxy): `GET /v1/models/genders`, `GET /v1/scenarios?gender=`,
`GET /v1/scenarios/{slug}/options?gender=` and `POST /v1/generate/photoshoot` (send an `Idempotency-Key` header).
For each image, the worker picks a reference that matches the gender and scenario plus any options given. When
nothing matches, it drops options in this order: framing, then angle, then time of day. The highest
`quality_score` wins, and ties are broken at random. **Redo** picks a different photo with the same filters when
one exists. Each output's `scenario_reference` shows the photo used.

### Optional: run the frontend locally with hot reload

The `api`/`worker`/`beat` containers already mount `backend/app`, so **backend** code changes reload
automatically (uvicorn `--reload`). To iterate on the **frontend** with Next.js hot reload instead of
rebuilding the `web` image, run it on your host against the dockerized backend:

```bash
docker compose up -d                               # backend + infra (you can leave out `web`)
cd apps/web
npm install
API_INTERNAL_URL=http://localhost:8000 npm run dev # Next.js dev server on http://localhost:3000
```

`API_INTERNAL_URL` points the Next.js `/api` rewrite at the API published on your host (port 8000). On
Windows PowerShell set it first: `$env:API_INTERNAL_URL="http://localhost:8000"; npm run dev`.

## What runs where

```
apps/web            Next.js 15 (App Router, TypeScript, Tailwind, TanStack Query)
backend/app
  main.py           FastAPI app, CORS, request IDs, /healthz
  core/             config, auth (JWT), errors, Redis (rate limits, pub/sub), S3 storage
  db/               SQLAlchemy 2 models (pgvector columns), async + sync engines
  modules/          auth, Apparels+uploads, presets, brand_models, shoots, credits (ledger), admin metrics
  ai/               model router, providers (mock, OpenAI), prompts, imaging, QA scoring
  workers/          Celery app, tasks, pipeline (claims, checkpoints, sweeper)
  scripts/seed.py   starter presets (upsert, safe on every deploy)
backend/alembic     migrations (pgvector extension + HNSW indexes)
backend/tests       integration tests against real Postgres, Redis and S3
```

Docker services: `db` (pgvector/pg16), `redis`, `minio` (S3-compatible storage, `pgsty/minio` community build),
`migrate` (Alembic + seed + bucket/CORS setup, then exits), `api`, `worker` (threads pool, all queues), `beat` (scheduler), `web`.

## How a shoot works

1. **Upload**: the browser gets pre-signed URLs and uploads straight to storage. The API then checks owner, size and type.
2. **Analyse** (worker): re-encodes the image, checks resolution/blur/exposure, reads dominant colours,
   stores a 64-dim colour signature in pgvector. Blurry or tiny photos are rejected with a reason.
3. **Confirm**: the brand corrects colour names, pattern and "must keep exactly" details. These go into every prompt.
4. **Create shoot** (`Idempotency-Key` header required): shoot, output rows and the credit hold are written in one transaction.
5. **Generate** (worker): atomic claim (`UPDATE ... WHERE status='queued'`), then one image at a time with a
   heartbeat. Each image is QA-scored (colour ΔE + signature similarity) and retried once with a new seed if it fails.
   Results: `ready`, `needs_review` (borderline: shown as "check closely") or `failed`.
6. **Review**: Keep converts one held credit into a charge. Redo is free up to 2 times per image and records a reason.
7. **Finish**: unkept credits go back. Shoots nobody finishes are auto-finalised after 7 days.

Live status: server-sent events at `/v1/shoots/{id}/events` (15 s keep-alives), with 3 s polling as fallback.

## Credits (insert-only ledger)

| Event | Ledger rows | Balance effect |
|---|---|---|
| Start shoot of N images | `hold -N` | −N |
| Keep an image | `capture -1` + `release +1` | 0 (the hold becomes a charge) |
| Finish / fail / timeout | `release +remaining` | +unkept |

Every write takes a per-workspace advisory lock, so concurrent requests cannot overdraw (covered by a test).
`workspace_balances` is updated in the same transaction; the ledger stays the source of truth.

## Tests

Tests need Postgres (with pgvector), Redis and S3. With the Compose stack running:

```bash
docker compose exec db createdb -U studio studio_test
cd backend
python -m venv .venv && . .venv/bin/activate && pip install -r requirements-dev.txt
pip install --no-deps -r requirements-nodeps.txt   # invisible-watermark (its metadata would pull in torch)
S3_ENDPOINT_INTERNAL=http://localhost:9000 S3_ENDPOINT_PUBLIC=http://localhost:9000 \
S3_ACCESS_KEY=minioadmin S3_SECRET_KEY=minioadmin pytest
```

### Running tests safely

The test session **drops and recreates the `public` schema** of the database it runs against. `tests/conftest.py`
refuses to start (exit code 2, "Refusing to run tests against a non-test database: ...") unless both `DATABASE_URL`
and `SYNC_DATABASE_URL` name a database whose name ends in `_test`. Inside the Compose network the services' own
environment points at the dev database `studio`, so never run plain `docker compose exec api pytest`. Override every
connection instead (Redis databases 5/6 and the `studio-test` bucket keep test data away from the dev stack too):

```bash
docker compose up -d db redis minio
docker compose exec db createdb -U studio studio_test      # once
docker compose run --rm --no-deps --user root -v ./backend:/app \
  -e DATABASE_URL=postgresql+asyncpg://studio:studio@db:5432/studio_test \
  -e SYNC_DATABASE_URL=postgresql+psycopg://studio:studio@db:5432/studio_test \
  -e REDIS_URL=redis://redis:6379/5 -e BROKER_URL=redis://redis:6379/6 \
  -e S3_ENDPOINT_INTERNAL=http://minio:9000 -e S3_ENDPOINT_PUBLIC=http://minio:9000 \
  -e S3_BUCKET=studio-test -e S3_ACCESS_KEY=minioadmin -e S3_SECRET_KEY=minioadmin \
  -e OPENAI_API_KEY= -e ENVIRONMENT=test \
  api sh -c "pip install -q -r requirements-dev.txt && pytest -p no:cacheprovider"
```

`--user root` is only so pip can add the dev requirements to the image's virtualenv inside this throwaway container;
`-v ./backend:/app` runs the tests and migrations from your working copy.

`tests/test_style_library_private.py` checks that the style-library reference photos are not published by the web
app, so it needs `apps/web` as well. Under the command above only `backend` is mounted, and those three tests
**skip** (the reason names the folder they looked in). Run them from a full checkout - the host virtualenv above, or
by mounting the repository root (`-v .:/repo -w /repo/backend`) - before trusting that the library is still private.

Covered: ledger maths, insufficient credits, concurrent holds, full shoot flow (upload → analyse → confirm → shoot →
keep → redo → finish), idempotent replays, workspace isolation, rejected inputs, QA catching a colour error,
and the sweeper refunding a crashed shoot.

## Protected previews (screenshots of unkept images)

Browsers cannot block screenshots, so an image that has not been kept (paid for) never reaches the browser at full
quality. After QA the worker stores two renditions next to the raw file (`backend/app/ai/protection.py`):

- **Preview** (`outputs.preview_key`, `ws/{ws}/previews/...jpg`): at most `PREVIEW_MAX_SIDE` px, JPEG q80, a visible
  SHOWPIC watermark (3 x 4 diagonal grid, white 28 % over a soft dark shadow, `WATERMARK_TEXT`; or the logo from
  `backend/app/assets/showpic-logo.png` when that file exists, see `backend/app/assets/README.md`) plus a
  "SHOWPIC · PREVIEW" badge, and an invisible forensic watermark (invisible-watermark `dwtDct`, 32 bytes = output id +
  workspace owner id).
- **Display copy** (`outputs.display_key`): clean, at most 1600 px, shown once the image is kept. Full resolution is
  only available through the metadata-cleaned download.

`image_url` in every API response is the preview (unkept) or the display copy (kept). Raw files under
`ws/*/outputs/` are never signed and the `/v1/files` proxy refuses them. The web app draws generated images with
`ProtectedImage`: no `<img>` to save or drag, no long-press save, previews blurred while the tab is in the background
or a screenshot shortcut is pressed, hidden when printing.

| Setting | Default | |
|---|---|---|
| `PREVIEW_MAX_SIDE` | `1024` | long side of previews (px) |
| `PREVIEW_WATERMARK` | `true` | visible watermark on previews |
| `WATERMARK_TEXT` | `SHOWPIC` | tiled watermark text (when there is no logo file) |
| `FORENSIC_WATERMARK` | `true` | invisible id in previews |

A finished image always has an `image_url`: if its preview is missing, the API builds it on the spot. Previews carry
`PREVIEW_VERSION` (`backend/app/ai/protection.py`); when you change the look, raise it and older previews are rebuilt
in the background the next time they are requested. To rebuild everything now (the `worker` service runs the
maintenance queue):

```bash
docker compose exec worker celery -A app.workers.celery_app call maintenance.build_previews --kwargs '{"force": true}'
```

**Tracing a leak**: `POST /v1/admin/trace-image` (owner/admin, multipart `file`) returns the output, workspace, shoot
and creation time behind a capture. Owners search their own workspace; site admins (`SITE_ADMIN_USER_IDS`) search all.
Crop the capture to the image first. Screenshots at any zoom, JPEG re-saves and moderate downscaling are traced;
heavy cropping, rotation, strong resizing, filters or heavy compression can destroy the mark, so "not found" proves
nothing.

**Phase 2**: real screenshot blocking needs the native mobile app (Android `FLAG_SECURE`, iOS screen-capture
detection). The web cannot intercept hardware-button screenshots; there we rely on the watermark.

## Useful commands

```bash
docker compose logs -f worker                     # watch the pipeline
docker compose exec db psql -U studio studio      # SQL shell
docker compose run --rm migrate alembic revision --autogenerate -m "add x"   # new migration
curl -H "Authorization: Bearer $TOKEN" localhost:8000/v1/admin/metrics       # cost per kept image, keep rate, redo reasons
```

## Not built yet (next steps from the design doc)

- **Stripe** checkout, portal and verified webhooks (the ledger already has a `purchase` type).
- **Supabase Auth**: swap `core/security.py` to verify Supabase JWTs via JWKS; move the web token to httpOnly cookies.
- **Row-level security** policies: only effective if the API sets per-request JWT claims; see the design review.
- **Better accuracy models**: segmentation (replace `imaging.Apparel_mask`), learned embeddings for print/logo/face
  checks, virtual try-on provider for logo- and print-heavy Apparels, colour correction inside the Apparel mask.
- **Exports** (Shopify sizes, zips), preview images, Batch API route, mobile app (phase 2).
- **Production storage**: set `S3_ENDPOINT_*`, keys and bucket to Cloudflare R2; images are already served by pre-signed URL.

Before going live, change `JWT_SECRET`, set `ENVIRONMENT=production` (disables the test-credit endpoint) and set
`DB_STATEMENT_CACHE_SIZE=0` if you connect through Supabase's transaction pooler.

## Storage image note

MinIO Inc. removed `minio/minio` and `minio/mc` from Docker Hub in October 2025. This project uses
`pgsty/minio`, a community build of the same server, and creates the bucket with its own Python script
(`backend/app/scripts/setup_storage.py`), so `mc` is not needed. Any S3-compatible server works: change the
`minio` service image and the `S3_*` settings.
# ShowPic

### Homepage photography

Homepage image slots are configured in `apps/web/src/config/homepage-images.ts`. Each slot has its own ID, source, alt text, fallback, aspect ratio, fit and position. Sources may be local paths, public HTTP(S) URLs, or object keys. The default keys follow `homepage/<slot-id>.webp`; the bundled illustrative AI-generated photographs are used until each replacement photograph is available. When a primary image fails to load, the local fallback is shown.

For public R2 assets, set `NEXT_PUBLIC_ASSET_BASE_URL` to the public asset domain or path (without credentials) and upload the configured object keys. For Docker Compose, set it in the root `.env` and rebuild the web service with `docker compose up -d --build --no-deps web`. For a local Next.js build, set it in `apps/web/.env.local` before building. Next.js embeds public environment variables at build time, so changing the base URL requires a rebuild. This public homepage asset configuration is independent of the backend's existing private S3-compatible storage and signed URLs for user uploads and generated outputs.
