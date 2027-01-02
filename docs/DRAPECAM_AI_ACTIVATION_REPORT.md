# Drapecam local AI Intelligence activation — 2 January 2027

Dashboard: http://localhost:3000/admin/intelligence

## Root cause and fixes

- `INTELLIGENCE_ENABLED` was absent from `.env`; the backend defaulted to false and deliberately returned `{"status":"disabled","metrics":null}`. The frontend displayed that actual response.
- The configured development Supabase database recorded Alembic `0028`, but all optional tables from `0027`–`0028` were absent. A normal upgrade rolled back when `0033` tried to enable RLS on the missing tables.
- Used a guarded, transactional repair to create only the completely absent `0027` and `0028` table groups, preserving the migration ledger and existing business data. Then applied `0029`–`0034` successfully.
- Enabled local intelligence, started its dedicated queue consumer, and recreated API, worker and Beat with matching settings. Redis, database and worker queues respond.
- The web dependency volume contained Next.js 15.5.29 despite the lockfile requiring 16.5.3. Installed the existing lockfile and restarted the web server. Normal type checking and lint now pass.
- Added real overview counters/timestamps, component/service health, master learning control, pending/failed events, bounded retry/processing/embedding/training actions and training history. Optional section failures leave the other sections accessible.
- Reused the existing generation hooks, feedback service, incremental SGD, checkpoints, crawler and styling pipeline. Added fit/aesthetic/season rules, prevention of supporting layers covering the product, and opt-in historical acceptance from distinct explicit ratings.

No Supabase reset, account replacement, credit changes or paid generation was performed. Test schemas were recreated only in dedicated local `*_test` databases, guarded by the existing test runner.

## Configuration and services

- Persistent environment key changed: `INTELLIGENCE_ENABLED=true` in local `.env`; explicitly propagated in Compose to backend services. Training, source approval, workspace consent and deployment permissions remain separate database controls.
- Migrations: repaired missing schema for `0027`–`0028`; applied `0029`, `0030`, `0031`, `0032`, `0033`, `0034` to the confirmed development project.
- Services recreated: `api`, `worker`, `beat`; `intelligence-worker` created and started. `web` restarted after dependency refresh. Postgres and Redis were not reset.
- Next.js automatically changed `apps/web/tsconfig.json` JSX mode to `react-jsx` when loading the required version.

## Working endpoints

All `/v1/admin/*` endpoints require the existing administrator authentication.

- `GET /v1/admin/intelligence`
- `GET/PATCH /v1/admin/intelligence/settings`
- `GET/PATCH /v1/admin/settings/self-learning`
- `GET /v1/admin/intelligence/health`
- `GET /v1/admin/intelligence/jobs`
- `POST /v1/admin/intelligence/actions` (`process_pending`, `retry_failed`, `generate_embeddings`, `train_evaluate`; gated by current controls and availability)
- `GET /v1/admin/intelligence/training-history`
- Existing source registration, enablement, import and crawl endpoints under `/v1/admin/intelligence/sources`
- Existing `/trends`, `/trends/recalculate`, `/models`, `/models/{id}/rollback`, `/crawl-runs`, `/quality-analytics` under the same prefix
- Browser proxy: `/internal/admin/backend/intelligence`; liveness: `GET /healthz`

## Verification

- Broad backend regression: **187 passed**, zero failures (`backend/drapecam-activation-regression.xml`).
- Final styling, preferences and operations tests: **13 passed**, zero failures (`backend/drapecam-activation-styling.xml`).
- Schema repair and operations regression: **5 passed**, zero failures (`backend/drapecam-activation-operations.xml`).
- Dedicated incremental/checkpoint cycle: **1 passed**, zero failures (`backend/drapecam-activation-checkpoint.xml`).
- Final admin/health isolation suite: **4 passed**, zero failures, including a simulated broker outage that leaves the dashboard API available (`backend/drapecam-activation-health.xml`).
- Frontend: **78 passed**; `npm run typecheck` passed; focused ESLint passed with zero warnings after cleanup.
- Real Chromium: **9 checks passed** against isolated local Postgres/mock API, including actual admin login, cookie proxy, refresh, switches, API restart persistence and background action requests. No page errors. See `docs/evidence/drapecam-ai/activation/browser.json` and screenshots beside it.
- Two fresh Python processes loaded the isolated model checkpoint from MinIO, verified its checksum and reproduced prediction **0.4979619054277378**. The model remains `SHADOW` with two fixture examples.
- Main development `/healthz` returned **200**; anonymous intelligence API and proxy each returned **401**.
- Development database: **248** output records (**113** successful, **135** failed), **15** feedback records, **239** processed learning events, **0** pending/error events, **0** eligible events, **0** shadow model checkpoints.
- Development pgvector: **0.8.2**. API and generation worker retain their existing small pools; generation worker sync pool is 1 with zero overflow. Intelligence worker sync pool is 2 with zero overflow.

| Feature | Status | Runtime evidence |
| --- | --- | --- |
| AI Intelligence dashboard | Activated; browser verified in isolation | Nine Chromium checks; actual development analytics available |
| Backend API | Active | Health 200; registered admin routes; real Supabase queries |
| Admin authorization | Verified | Main anonymous requests 401; isolated admin login passed |
| Learning ON/OFF | Verified | Real UI saves, reload and isolated API restart persistence |
| Learning event collection | Active | 239 processed development events; no pending/error records |
| Written feedback | Verified | Persistence, ownership, revisions and correction regression tests |
| Incremental learning | Verified in isolation; disabled in development controls | Actual SGD updates, duplicate/off/concurrency tests |
| Model checkpoint persistence | Verified in isolation | Checksum-validated object storage reload from two fresh processes |
| Fashion crawler | Connector verified; scheduled crawling disabled | Public Met probe returned two historical records; no approved development sources |
| Fashion trend analysis | Verified in isolation; insufficient development data | Permission/import/deduplication/trend tests; zero live observations |
| Intelligent outfit styling | Verified rule fallback and mock pipeline | Fit, aesthetic, season, history, product visibility and reference locks tested |
| DINOv2 | Not installed/configured | No torch/transformers or reviewed model directory |
| SigLIP2 | Not installed/configured | Same dependency/artifact limitation |
| OpenCLIP | Not installed/configured | Same dependency/artifact limitation |
| FashionCLIP | Not installed/configured | Same dependency/artifact limitation |
| pgvector | Active | Development extension 0.8.2; isolated embedding persistence/retrieval tests |
| Quality evaluation | Deterministic checks verified | QA/colour/reference regression tests; unknown checks remain unknown |
| Celery workers | Active | realtime, batch, exports, maintenance and intelligence queues respond |
| Redis | Active | Runtime ping and actual event consumption |
| Supabase | Active development project | Schema 0034, analytics and event writes verified |
| Existing image generation | Mock workflow verified | Credits, refunds, uploads and locked-reference regression tests pass |

## Remaining limits

- No large optional visual weights were downloaded. Neural embedding inference is unavailable until reviewed local artifacts and optional dependencies are installed.
- No current-trend claim is made from Met historical records. Live crawling needs an administrator-approved source; current trend analysis needs sufficient authorized observations.
- Development has no eligible training events. Existing labels were not retrospectively enrolled. Incremental learning and training toggles remain opt-in; automatic deployment remains unavailable.
- Extended quality automation and automatic repair remain explicitly unavailable. The existing mandatory quality/preservation checks remain enforced.
- Real garment vision and image generation providers were not invoked. Garment scanner health reports provider configuration, not a successful paid inference check.
- The existing user browser session could not be accessed through available tools. Authenticated browser checks used a separate real test admin login against isolated local services; the user's signed-in development session itself remains unverified.

## Files changed in this activation

- `.env` (local ignored configuration; no secret values reported)
- `docker-compose.yml`
- `apps/web/src/app/admin/(protected)/intelligence/page.tsx`
- `apps/web/src/app/admin/(protected)/layout.tsx`
- `apps/web/src/app/admin/login/page.tsx`
- `apps/web/src/lib/intelligence.ts`
- `apps/web/tsconfig.json` (Next.js automatic JSX update)
- `backend/app/intelligence/router.py`
- `backend/app/intelligence/operations.py`
- `backend/app/intelligence/styling.py`
- `backend/app/scripts/repair_intelligence_schema.py`
- `backend/tests/test_intelligence_operations.py`
- `backend/tests/test_intelligence_migrations.py`
- `backend/tests/test_intelligence_styling.py`
- `backend/tests/test_style_preferences.py`
- This report, activation test XML/JSONL evidence and browser screenshots/JSON. Existing unrelated working-tree changes were preserved.
