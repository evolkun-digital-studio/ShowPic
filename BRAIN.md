# ShowPic — Project Brain

The one-page mental model of this codebase: what the product does, how the pieces fit, and where time and money go.
Read this first; read `README.md` for setup commands and the design PDF for the original rationale.

---

## 1. What ShowPic does

ShowPic is an **AI fashion photoshoot studio**. A brand uploads one photo of a garment (a packshot or flat photo), picks
a model look and a scene, and gets back realistic **on-model photos** of that exact garment — without a real shoot.

The promise the whole system is built around: **the garment must stay the garment.** Colour, print, logos and
construction are preserved, and every generated image is automatically checked for colour accuracy before the user
sees it.

Business model: **credits**. 1 credit ≈ 1 image (some tools cost 2). Credits are *held* when a shoot starts and only
*charged* when the user **keeps** an image; unkept images are refunded. Unkept images are only ever shown as
watermarked low-res previews, so nobody can screenshot a free usable photo.

### Main user flow — `/shoot` (the primary product)

```
 Step 0 Upload        Step 1 Model          Step 2 Scene                 Step 3 Photos
 ┌────────────┐      ┌──────────────┐      ┌──────────────────────┐     ┌──────────────────────┐
 │ garment    │ ───► │ gender       │ ───► │ situation (preset +  │ ──► │ shoot runs, images   │
 │ photo +    │      │ skin tone    │      │ library style photo) │     │ appear as they finish│
 │ category   │      │              │      │ light, camera, count │     │ open → /looks/{id}   │
 └────────────┘      └──────────────┘      └──────────────────────┘     └──────────────────────┘
   upload + AI analysis runs in the background while the user is on step 1
```

Then on `/looks/{shootId}` the user can keep (pay), download, redo, or save looks.

### Other surfaces

| Route | What it is |
|---|---|
| `/` | Home (signed-in dashboard of tools) |
| `/welcome` | Public marketing landing page |
| `/shoot` | **Main flow** — guided 4-step photoshoot (`app/shoot/ShootFlow.tsx`) |
| `/looks`, `/looks/[id]` | Results: saved looks, one shoot's images, keep / download / redo |
| `/model-shoot`, `/model-shoot/[tool]` | "More tools": pose, angle, scene, model changer, colour, background removal, enhance, flat-lay, dress try-on |
| `/dashboard`, `/shoots/[id]` | Shoot history list and older shoot detail page |
| `/credits` | Balance, ledger, dev "add test credits" |
| `/settings` | Account |
| `/admin/homepage` | Site admins replace homepage images |
| `/login`, `/signup` | Auth |

Removed (Dec 2026): `/brand-models`, `/models`, `/shoots/new` (Studio canvas), `/garments`, `/apparel`. Their **backend
APIs still exist** (`/v1/brand-models`, `/v1/Apparels`) because `/shoot` and the tools use them.

---

## 2. System architecture

```mermaid
flowchart LR
    B[Browser<br/>Next.js client] -->|"/api/* (same origin)"| W[Next.js server<br/>:3000<br/>rewrite proxy]
    W -->|HTTP| A[FastAPI API<br/>:8000]
    A <-->|SQL async| P[(Postgres 16<br/>+ pgvector)]
    A <-->|rate limits, pub/sub| R[(Redis)]
    A -->|enqueue task| Q[[Redis broker<br/>Celery queues]]
    Q --> K[Celery worker<br/>threads x8]
    BT[Celery beat<br/>scheduler] --> Q
    K <-->|SQL sync| P
    K -->|events| R
    K <-->|bytes| S[(S3 / MinIO<br/>R2 in prod)]
    A <-->|bytes| S
    K -->|images.edit, moderation| O[OpenAI<br/>image model]
    A -->|clean metadata on download| M[metadata-cleaner<br/>ExifTool service]
```

| Service (docker-compose) | Tech | Job |
|---|---|---|
| `web` | Next.js 16 (App Router, React 19, TS, Tailwind, TanStack Query) | UI; proxies `/api/*` → API so only port 3000 is public |
| `api` | FastAPI, SQLAlchemy 2 (async), JWT auth | HTTP API, validation, credits, file proxy, SSE |
| `worker` | Celery, thread pool (`-c 8`), queues `realtime,batch,exports,maintenance` | Garment analysis, image generation, QA, previews |
| `beat` | Celery beat | Sweeps stuck shoots (5 min), auto-finalises (hourly), cleans uploads (daily) |
| `db` | Postgres 16 + pgvector | All state; colour signatures as vectors |
| `redis` | Redis 7 | Celery broker (db 1), rate limits, shoot event pub/sub (db 0) |
| `minio` | S3-compatible storage | Uploads, generated images, previews |
| `metadata-cleaner` | Python + ExifTool | Strips metadata from kept images before download, adds IPTC "AI generated" |
| `migrate` | one-shot | `alembic upgrade head` + seed presets + create bucket, then exits |

### Code map

```
apps/web/src
  app/                 routes (see table above)
  app/shoot/           ShootFlow.tsx = the main product
  components/          StudioShell (sidebar/header), ProtectedImage, OutputCard, ui
  config/              shoot-flow.ts (genders, tones, SITUATIONS → preset + style id), studio.ts (tools)
  lib/api.ts           typed client for every /v1 endpoint, uploadFiles, tokenStore
  lib/studio-api.ts    adapter used by /shoot & /looks: maps the UI model ↔ backend; mock mode when not signed in
  lib/preview-shield.ts  blur on tab-hide / screenshot shortcut

backend/app
  main.py              FastAPI app, CORS, request ids, routers, /healthz
  core/                config (env settings), security (JWT), storage (S3), redis, errors, filetokens, cleaner client
  db/                  models.py (all tables), session.py (async engine for API, sync engine for workers)
  modules/             one folder per API area: auth, garments, presets, brand_models, shoots, credits, files, admin
  ai/
    router.py          provider routing ("final"/"preview" → provider+model), mock vs OpenAI
    providers/         base.py (GenerationRequest/Result, error types), openai_provider.py, mock.py
    prompts.py         prompt builder: garment facts, look, scene, camera/light, realism rules
    style_library/     curated editorial photos sent as a style reference with every on-model shot
    tools/             registry of tools: generation.py (try-on, dress, pose, model, angle, scene, flatlay),
                       processing.py (local: colour, background removal, enhance)
    imaging.py         decode/re-encode, quality checks, garment mask, dominant colours, Lab/ΔE, signatures
    qa.py              colour-accuracy score for a generated image
    protection.py      watermarked preview + clean display copy + invisible forensic watermark
  workers/
    celery_app.py      queues, routes, beat schedule
    tasks.py           Celery task entry points
    pipeline.py        the actual work: claim, analyse, generate_output, QA retry, finish/fail
    previews.py        builds the preview/display renditions
  scripts/             seed.py (presets), setup_storage.py
backend/alembic        migrations
services/metadata-cleaner   separate microservice (ExifTool)
```

---

## 3. Data model

```mermaid
erDiagram
    users ||--o{ members : ""
    workspaces ||--o{ members : ""
    workspaces ||--o{ garments : owns
    workspaces ||--o{ brand_models : owns
    workspaces ||--o{ shoots : owns
    workspaces ||--|| workspace_balances : ""
    workspaces ||--o{ credit_ledger : ""
    garments ||--o{ shoots : "photographed in"
    presets ||--o{ shoots : "scene snapshot"
    brand_models ||--o{ shoots : "optional face"
    shoots ||--o{ outputs : "N images"
    shoots ||--o{ provider_calls : "cost log"
```

| Table | Holds |
|---|---|
| `users`, `workspaces`, `members` | Accounts. Everything is scoped to a **workspace**, not a user |
| `garments` (model `Apparel`) | Uploaded garment: source/clean keys, status (`uploaded→analysing→ready/rejected`), `input_quality`, `Apparel_json` (category, dominant colours), colour `signature` (pgvector) |
| `presets` | Scene recipes (studio, street, flat-lay …) seeded by `scripts/seed.py`; copied into `shoots.preset_snapshot` so later edits don't change old shoots |
| `brand_models` | Optional consistent AI face from reference photos |
| `shoots` | One job: tool, params, look, preset snapshot, status, credits held, idempotency key, heartbeat |
| `outputs` | One image: status (`pending→generating→ready/needs_review/failed`), `image_key` (raw, never served), `preview_key`, `display_key`, QA score/details, prompt, seed, cost, kept flag, redo count |
| `credit_ledger` | **Insert-only** credit events (`hold`, `capture`, `release`, `grant`, `purchase`) — the source of truth |
| `workspace_balances` | Cached balance, updated in the same transaction as the ledger |
| `provider_calls` | Every AI call: provider, model, tokens, cost, latency, error — powers the daily spend cap and `/v1/admin/metrics` |
| `audit_log` | Sensitive actions |

---

## 4. The `/shoot` request lifecycle (end to end)

```mermaid
sequenceDiagram
    participant U as Browser (ShootFlow)
    participant API as FastAPI
    participant S3 as Storage
    participant Wk as Celery worker
    participant AI as OpenAI

    Note over U: Step 0 – user drops a photo
    U->>API: POST /v1/uploads/sign
    API-->>U: signed PUT url (file token)
    U->>API: PUT /v1/files/{token} (bytes, via proxy)
    API->>S3: store raw upload
    U->>API: POST /v1/Apparels {source_keys, category}
    API->>Wk: Apparels.analyse
    Note over U: moves to Step 1 immediately (skeleton)
    loop every 1.2 s
        U->>API: GET /v1/Apparels/{id}
    end
    Wk->>S3: read raw → re-encode PNG → write -clean.png
    Wk->>AI: moderation (if not mock)
    Wk->>Wk: quality (size, blur, exposure), dominant colours, signature
    Wk-->>API: garment ready / rejected

    Note over U: Step 2 → "Generate"
    U->>API: GET /v1/presets (to resolve preset slug → id)
    U->>API: POST /v1/shoots (Idempotency-Key)
    API->>API: rate limit, validate, one transaction:<br/>shoot + N outputs + credit hold
    API->>Wk: shoots.run (queue = realtime)
    loop every 1.5 s until done
        U->>API: GET /v1/shoots/{id}  (+ GET /v1/Apparels/{id})
    end
    par up to SHOOT_PARALLEL_IMAGES (4) images at once
        Wk->>Wk: claim output, pick style-library photo, build prompt
        Wk->>AI: images.edit(garment + style ref [+ model refs], prompt, 1024x1536, quality=high)
        AI-->>Wk: image
        Wk->>Wk: QA colour score; if < 0.80 retry once with new seed (keep best)
        Wk->>Wk: build watermarked preview + display copy
        Wk->>S3: raw, preview, display
        Wk-->>API: output ready / needs_review / failed (+ Redis event)
    end
    Wk-->>API: shoot done
```

### Generation details (`workers/pipeline.py::generate_output`)

1. **Claim** — `UPDATE outputs SET status='generating', claim_owner=…, lease_expires_at=…` (atomic, under global and
   per-workspace capacity locks). A keeper thread renews the lease while the worker lives; see
   `docs/phase1-reliability.md`.
2. **Spend cap** — refuses if today's `provider_calls` cost ≥ `DAILY_AI_SPEND_CAP_USD`.
3. **Inputs** — clean garment PNG, up to N brand-model reference photos, and one **style library** photo chosen
   deterministically from the shoot id + position (or the one the user picked in step 2).
4. **Prompt** — `prompts.build_prompt`: preset scene + garment facts (colours, must-keep details) + look (gender, skin
   tone, …) + camera/light + `REALISM_RULES` + `PRESERVE:` line.
5. **Provider** — `ai/router.py` returns an ordered fallback list; today it is OpenAI `images.edit`
   (`IMAGE_MODEL_FINAL`, `IMAGE_SIZE`, `IMAGE_QUALITY`), or the mock provider when no API key is set.
6. **QA** — `ai/qa.py`: segment the garment in the output, compare dominant colour (ΔE in Lab) and colour-palette
   signature (cosine) with the source. `≥ 0.80` ready, `≥ 0.65` needs_review ("check closely"), else failed. One
   retry with a new seed when below 0.80; the best attempt wins.
7. **Protection** — `ai/protection.py` builds the watermarked preview (≤1024 px, tiled SHOWPIC mark, invisible
   forensic id) while the raw candidate uploads in the background. The clean display copy (≤1600 px) is built after
   KEEP by `exports.build_display`.
8. **Save** — compare-and-set update (`WHERE status='generating' AND claim_owner=<me>`) so a late result from a
   reclaimed worker is discarded, not double-written. Every provider call has a `generation_attempts` lineage row.
   Emits an event on Redis `shoot:{id}`.

### Reliability mechanisms

| Mechanism | Where | Protects against |
|---|---|---|
| Idempotency-Key on create | `shoots/router.py` | Double-click / retry creating two shoots and two holds |
| Atomic claims (`UPDATE … WHERE status=…`) | `pipeline.claim_shoot/claim_output` | Two workers doing the same image |
| Transactional outbox (`job_outbox`) | `workers/outbox.py` | Broker down between commit and enqueue |
| One Celery task per image | `tasks.run_shoot` → `shoots.generate_output` | Retries regenerating images that already finished |
| `acks_late` + visibility timeout 1 h | `celery_app.py` | Worker crash losing a job |
| Output leases + sweeper every 5 min | `pipeline.claim_output/lease_keeper`, `maintenance.sweep` | Dead workers stranding `generating` outputs (reclaimed, not failed) |
| Per-output credit state | `outputs.credit_state` | Failed → redo → keep charging wrongly |
| Temporary vs permanent provider errors | `providers/base.py` | Retrying with backoff only when it can help |
| Daily spend cap | `pipeline._spend_today` | Runaway AI cost |
| Advisory lock per workspace on ledger writes | `credits/ledger.py` | Overdrawing credits with concurrent requests |
| Auto-finalise after 7 days | `maintenance.auto_finalize` | Credits held forever |

---

## 5. Credits (money flow)

| Event | Ledger rows | Balance |
|---|---|---|
| Start shoot of N images | `hold −N` | −N |
| Keep an image | `capture −1` + `release +1` | 0 (hold becomes charge) |
| Redo | free, up to `MAX_FREE_REDOS_PER_OUTPUT` (2); a failed (refunded) output is re-reserved: `hold −1` | 0 / −1 |
| Finish / fail / timeout | `release +remaining` | +unkept |
| Signup | `grant +20` | +20 |

Stripe (`purchase`) is designed for but not built.

---

## 6. Image protection (why unkept images look the way they do)

- Raw generated files (`ws/*/outputs/…`) are **never** sent to the browser; the `/v1/files` proxy refuses them.
- Unkept → watermarked preview. Kept → clean display copy. Full resolution only via download, after the
  metadata-cleaner strips EXIF and tags the file as AI-generated.
- `ProtectedImage` draws to canvas (no `<img>` to save), blurs on tab-hide / screenshot shortcut, hides on print.
- Leaks can be traced: `POST /v1/admin/trace-image` reads the invisible watermark back to output + workspace.

---

## 7. API surface (all under `/v1`, JWT bearer auth)

| Area | Endpoints |
|---|---|
| Auth | `POST /auth/signup`, `POST /auth/login`, `GET /auth/me` |
| Uploads & files | `POST /uploads/sign`, `GET|PUT /files/{token}` (signed, short-lived proxy to S3) |
| Garments | `POST/GET /Apparels`, `GET /Apparels/{id}`, `POST …/reanalyse`, `POST …/confirm` |
| Presets / looks | `GET /presets`, `GET /look-options` |
| Brand models | `GET/POST /brand-models` |
| Shoots | `POST/GET /shoots`, `GET /shoots/{id}`, `GET /shoots/{id}/events` (SSE), `POST …/outputs/{oid}/keep`, `POST …/redo`, `GET …/download`, `POST /shoots/{id}/download-zip`, `POST /shoots/{id}/finalize` |
| Tools | `GET /tools`, `GET/POST /tools/{tool}/jobs` |
| Credits | `GET /credits`, `POST /credits/dev-grant` (dev only) |
| Admin | homepage images, `GET /admin/metrics` (cost per kept image, keep rate), `POST /admin/trace-image` |

Swagger: http://localhost:8000/docs

---

## 8. Where the time goes in `/shoot` (baseline for speed work)

Phase 1 changes are summarised in `docs/phase1-reliability.md`. Measure with
`python -m app.scripts.benchmark_phase1` before and after any change.

| Stage | What happens | Notes from the code |
|---|---|---|
| Upload | sign → PUT bytes **through Next proxy → API → S3** (`FILES_MODE=proxy`) → create garment | Two proxy hops for the file bytes |
| Analysis | worker: decode + re-encode PNG, quality, **OpenAI moderation call**, colours, signature | UI polls `GET /Apparels/{id}` every **1.2 s** |
| Start shoot | UI calls `GET /presets` **every time**, then `POST /shoots` | Preset list could be cached or resolved server-side |
| Queue | `shoots.run` → one `shoots.generate_output` per image on `realtime-generation` (own worker pool) | Bounded by `MAX_GLOBAL_INFLIGHT_GENERATIONS` |
| Generation | OpenAI `images.edit`, `1024x1536`, `quality=high`, timeout 300 s; garment + style photo (+ model refs) | **The dominant cost.** Model, size and quality are env settings |
| QA retry | below 0.80 → a whole second generation | Can roughly **double** an image's time |
| Parallelism | generation worker slots, capped globally and per workspace | `SHOOT_PARALLEL_IMAGES` is deprecated |
| Post-process | preview + forensic watermark only; display copy after KEEP | Measured p50 383 → 258 ms (`benchmark_phase1 critical-path`) |
| Results | `/shoot` uses fetch-SSE (snapshot + patches); 10 s polling only while the stream is down; garment fetched once | Stage timings: `generation_attempts.timings`, `GET /v1/admin/metrics` |

Relevant settings (`backend/app/core/config.py`, set via `.env`): `IMAGE_MODEL_FINAL`, `IMAGE_MODEL_PREVIEW`,
`IMAGE_SIZE`, `IMAGE_QUALITY`, `SHOOT_PARALLEL_IMAGES`, `QA_PASS_THRESHOLD`, `QA_REVIEW_THRESHOLD`,
`PROVIDER_TIMEOUT_SECONDS`, `PREVIEW_MAX_SIDE`, `FORENSIC_WATERMARK`, `FILES_MODE`.

---

## 9. Conventions and gotchas

- **"Apparel" vs "garment"**: the DB table is `garments`; the model class, API path and JSON fields were renamed to
  `Apparel` (capital A, e.g. `/v1/Apparels`, `Apparel_id`). Both words refer to the same thing.
- **Mock mode**: no `OPENAI_API_KEY` → `MockProvider` on the backend. On the frontend, `studio-api.ts` runs an
  entirely local demo (ids starting `mock-`) when the user is not signed in.
- `/shoot` always sends `brand_model_id: null` (the model step picks gender + skin tone, not a saved brand model).
- Two DB engines: **async** (asyncpg) in the API, **sync** (psycopg) in workers.
- Next.js 16 has breaking changes vs. older versions — see `apps/web/AGENTS.md` before writing frontend code.
- Dev and prod Next builds use different dirs (`.next-dev` vs `.next`).
- Tests (`backend/tests`) run against real Postgres/Redis/S3, not mocks.

## 10. Not built yet

Stripe checkout, Supabase auth + httpOnly cookies, Postgres row-level security, segmentation/learned-embedding QA,
virtual try-on provider for print-heavy garments, Shopify export sizes, native mobile app (real screenshot blocking).
