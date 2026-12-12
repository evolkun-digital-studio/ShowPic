# AI Fashion Photoshoot Studio

Phase-1 web app from the system design (v1.0, with the accuracy and reliability fixes from the review).
Next.js front end, FastAPI back end, PostgreSQL + pgvector, Redis, Celery workers, S3-compatible storage.
Everything runs in Docker.

## Run it

```bash
cp .env.example .env          # leave OPENAI_API_KEY empty to use the free mock provider
docker compose up --build
```

| What | URL |
|---|---|
| Web app | http://localhost:3000 |
| API docs (Swagger) | http://localhost:8000/docs |
| Storage console (images) | http://localhost:9001 (minioadmin / minioadmin) |
| Postgres | localhost:5432 (studio / studio) |

Sign up, upload a garment photo, confirm its details, start a shoot, then keep or redo images.
New accounts get 20 credits; the Credits page has an "Add 50 test credits" button in development.

To use real image generation, put your key in `.env` (`OPENAI_API_KEY=...`) and restart `api` and `worker`.
Model names, size and quality are set in `.env`; verify prices in `backend/app/ai/providers/openai_provider.py`.

## What runs where

```
apps/web            Next.js 15 (App Router, TypeScript, Tailwind, TanStack Query)
backend/app
  main.py           FastAPI app, CORS, request IDs, /healthz
  core/             config, auth (JWT), errors, Redis (rate limits, pub/sub), S3 storage
  db/               SQLAlchemy 2 models (pgvector columns), async + sync engines
  modules/          auth, garments+uploads, presets, brand_models, shoots, credits (ledger), admin metrics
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
S3_ENDPOINT_INTERNAL=http://localhost:9000 S3_ENDPOINT_PUBLIC=http://localhost:9000 \
S3_ACCESS_KEY=minioadmin S3_SECRET_KEY=minioadmin pytest
```

Covered: ledger maths, insufficient credits, concurrent holds, full shoot flow (upload → analyse → confirm → shoot →
keep → redo → finish), idempotent replays, workspace isolation, rejected inputs, QA catching a colour error,
and the sweeper refunding a crashed shoot.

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
- **Better accuracy models**: segmentation (replace `imaging.garment_mask`), learned embeddings for print/logo/face
  checks, virtual try-on provider for logo- and print-heavy garments, colour correction inside the garment mask.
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

## Starting the app on Windows

First, open Docker Desktop and wait until the Docker engine is running. Then run these commands in PowerShell:

```powershell
cd C:\evol\ShowPic

# Only needed when .env does not exist
Copy-Item .env.example .env

docker compose up --build
```

Open the services at:

- Web app: http://localhost:3000
- API documentation: http://localhost:8000/docs
- MinIO console: http://localhost:9001

Press `Ctrl+C` to stop the foreground process. To run the stack in the background instead:

```powershell
docker compose up --build -d
```

Stop the background stack with:

```powershell
docker compose down
```

## Frontend sometimes shows old code

The Docker frontend is a compiled production build. The frontend source directory is not mounted into the running
container, so editing a frontend file does not update that container automatically.

After changing frontend code, rebuild and recreate the web container:

```powershell
docker compose up -d --build --force-recreate web
```

If the old frontend still appears, force a clean frontend build:

```powershell
docker compose build --no-cache web
docker compose up -d --force-recreate web
```

Then hard-refresh the browser with `Ctrl+Shift+R`. This project does not install a service worker, so an old Docker
image or container is the most likely cause of stale frontend code.

For faster frontend development with hot reload, start only the backend services in Docker:

```powershell
docker compose up -d db redis minio migrate api worker beat
```

Then run Next.js directly:

```powershell
cd C:\evol\ShowPic\apps\web
npm install
npm run dev
```

Do not start the Docker `web` service at the same time, because both processes use port `3000`.
