# Phase 1 — reliability, lineage, performance and scale guards

Scope: make the existing GPT image pipeline measurable, reliable and ready for later ML experiments. No model was
replaced and no ML model (SigLIP, DINO, SAM, …) was added. Migrations: `0014_phase1_reliability` and `0015_garment_analysis_lifecycle` (written as 0009/0010 on ref/newidea, renumbered after the feat/ui merge, whose dataset/model-library chain owns 0009–0013).

## 1. Lineage (`generation_attempts`)

Every provider/local-engine call gets a durable row **before** network I/O, finished after QA:

| Column | Meaning |
|---|---|
| `trace_id` | Same value on the shoot, its outputs and every attempt |
| `workspace_id, garment_id, shoot_id, output_id, attempt_number` | Lineage keys (`attempt_number` unique per output) |
| `worker_owner, queue, worker_type` | Lease owner (Celery task id), queue and worker host |
| `provider, provider_model, provider_request_id` | `provider_request_id` is the OpenAI response id when returned |
| `prompt_version, prompt, provider_settings` | Exact prompt and settings sent. `seed` is recorded **only** if the provider declares `supports_seed` (OpenAI does not) |
| `input_artifact_versions, style_reference` | Input hash + preprocessing/analysis/signature/mask versions; chosen style-library entry |
| `started_at, completed_at, latency_ms, cost_usd` | |
| `provider_status, error` | `started` → `succeeded` / `failed` / `abandoned` (worker lost) |
| `candidate_key, qa_result, timings` | Raw candidate object, QA report, stage timings |
| `selected, discarded` | Selected = became the output image at the time (a later redo keeps the history). Discarded = never shown |

`outputs.generation_meta.generation_attempt_id` points at the selected attempt; `redo_reasons[].previous_key` points
at a superseded candidate. Discarded candidates are deleted after `CANDIDATE_RETENTION_DAYS` (default 30) by
`maintenance.cleanup_candidates`; the lineage row stays with `candidate_key = NULL`.

## 2. Stage instrumentation

Per selected attempt (`generation_attempts.timings`) plus one structured log line per output
(`logger=performance`, `event=generation_performance`) carrying `trace_id, shoot_id, output_id, attempt_id,
garment_id, queue, worker, provider, model, attempt, success`:

`queue_wait_ms, storage_read_ms, prompt_build_ms, provider_generation_ms, image_decode_ms, segmentation_ms, qa_ms,
image_encode_ms, postprocess_ms, storage_write_ms, candidate_upload_wait_ms, provider_to_preview_ms,
first_preview_ms, shoot_total_ms`. `garment_analysis_ms` is logged by the analysis task (cache hit or miss).

- `first_preview_ms` (attempt) = queue wait + task start → preview committed. Shoot-level
  `shoots.performance.first_preview_ms` = shoot created → first preview committed.
- `provider_to_preview_ms` = provider result in hand → preview committed (the Objective 8 path).
- p50/p95/p99 per stage: `GET /v1/admin/metrics` → `stage_latency_ms`, and the benchmark script.

Telemetry is in-process timers; the only durable write is the attempt row that already exists.

## 3. Transactional outbox

Business state + credit rows + a `job_outbox` row commit in one transaction. Nothing calls Celery directly from a
request any more:

| Flow | Logical key |
|---|---|
| Create shoot / tool job | `shoots.run:{shoot}:initial` |
| Shoot fan-out (one job per image) | `shoots.generate_output:{output}:{redo_count}:shoot{attempts}` |
| Redo | `shoots.regenerate_output:{output}:{redo_count}` |
| Garment upload / re-check | `garments.analyse:{garment}:…` |
| Keep → clean copy, display copy | `exports.clean_output:{output}`, `exports.build_display:{output}` |
| Outdated preview rebuild | `maintenance.refresh_preview:{output}:{10-min bucket}` |
| Recovery re-publish (sweep) | `<prefix>:recovery:{uuid}` — a fresh key, never deduplicated against the lost job |

Publishing: the request "nudges" its own row right after commit (best effort, off the event loop, bounded broker
retry: one retry, ≤0.5 s), the `outbox-dispatcher` process polls every 0.5 s, and beat's
`maintenance.dispatch_outbox` runs every 1 s as a backstop. Rows are claimed with `FOR UPDATE SKIP LOCKED`; a failed
publish records `attempt_count`, `last_error` and backs off `available_at` exponentially (≤300 s). A crash between
publish and `published_at` can publish twice: every consumer is idempotent (atomic claims + compare-and-set).
There is no distributed transaction between Postgres and Redis.

## 4. Credits — intended semantics

One reservation belongs to one output (`outputs.credit_state`: `held` → `captured` | `released`).

| Event | Ledger | `credit_state` |
|---|---|---|
| Create shoot of N | `hold −N` | all `held` |
| Output fails | `release +1` (only if it was `held`) | `released` |
| Redo of a `released` (failed) output | new `hold −1`, same transaction as the redo; 402 if no balance | `held` |
| Redo of a `held` output | nothing (free redo, up to `MAX_FREE_REDOS_PER_OUTPUT`) | `held` |
| Keep | `capture −1` + `release +1` | `captured` (keep requires `held`) |
| Finalise / auto-finalise / all failed | `release +remaining` | `held` → `released` |

So failed → redo → success → keep charges exactly one credit, a failed output's refund is never consumed by another
output's keep, and a double failure never releases twice. Redo accepts an `Idempotency-Key` (replays return the
current output; concurrent duplicates serialise on the output row lock).

## 5. Worker leases and recovery

`claim_output` sets `status='generating', claim_owner, claimed_at, heartbeat_at, lease_expires_at` under a global
and a per-workspace advisory lock. A keeper thread renews the lease every `GENERATION_LEASE_SECONDS/3` (default 90 s
lease) while the worker process is alive, including during the provider call. Every final write is a
compare-and-set on `status='generating' AND claim_owner=<me>`; a late result from a stale owner is discarded and its
preview deleted.

`maintenance.sweep` (every 5 min):
1. expired leases → output back to `pending` + recovery job; the dead owner's in-flight attempts become
   `abandoned`, its finished-but-unselected attempts `discarded`. After `MAX_LEASE_RECLAIMS` (3) the output fails and
   its own credit is released once;
2. `pending` outputs of processing shoots untouched for `HEARTBEAT_TIMEOUT_MINUTES` → recovery job (lost message, or
   retries exhausted while capacity was full);
3. `queued` shoots older than that, or processing shoots with a stale heartbeat → recovery `shoots.run`;
4. kept outputs whose clean copy never started → recovery clean job.

## 6. Worker topology

Before: one `worker` container, `-Q realtime,batch,exports,maintenance -P threads -c 8`, and inside each shoot task a
`ThreadPoolExecutor(SHOOT_PARALLEL_IMAGES=4)` — up to 32 concurrent image pipelines in one process, competing with
exports and maintenance.

After (same codebase, Celery only):

| Service | Queue | Pool | Local default | What runs there |
|---|---|---|---|---|
| `worker-generation` | `realtime-generation` | threads | `-c 2` | `shoots.run` (fan-out only) and one task per image: provider call, minimum QA, protected preview |
| `worker-analysis` | `analysis-vision-qa` | threads | `-c 2` | garment analysis (decode, moderation, quality, colours, signature) |
| `worker-postprocess` | `postprocess-exports` | threads | `-c 2` | metadata-clean copy, display copy after KEEP, `priority=exports` jobs |
| `worker-maintenance` | `maintenance` | solo | 1 | sweep, auto-finalise, preview refresh, backfills, retention |
| `outbox-dispatcher` | — | process | 1 | outbox → Celery |

No nested pool remains: a shoot task only enqueues per-image jobs. Image parallelism = generation worker slots,
bounded globally by `MAX_GLOBAL_INFLIGHT_GENERATIONS` (counted from live leases in Postgres, so it holds across any
number of replicas) and per workspace by `MAX_WORKSPACE_INFLIGHT_GENERATIONS`. A claim refused for capacity retries
with backoff; the sweep picks it up if retries run out. ONNX sessions are capped at 2 intra-op threads.

Production recommendation (starting point, tune with the metrics below):

| Pool | Replicas × concurrency | Notes |
|---|---|---|
| generation | `ceil(target_inflight / 4)` × `-c 4`, `MAX_GLOBAL_INFLIGHT_GENERATIONS` = provider concurrency headroom (e.g. 70 % of quota) | I/O bound; size by provider quota, never by CPU |
| analysis | 1–2 × `-c 2` | CPU (decode, ONNX) + one moderation call |
| postprocess | 1–2 × `-c 2` | CPU + metadata cleaner; never shares a pool with generation |
| maintenance | 1 × solo | idempotent; one is enough |
| outbox-dispatcher | 1–2 | stateless |

`PROVIDER_TASK_RATE_LIMIT` is a Celery **per-worker** rate limit; the global bound is the lease cap above.

## 7. Reusable garment work (cache)

| Work | Before | After |
|---|---|---|
| Garment analysis (re-encode, quality, colours, RGB + a*b* signatures) | per upload | `versioned_artifacts(kind=garment_analysis)` keyed by raw-input sha256 + `ANALYSIS_VERSION` + `PREPROCESSING_VERSION` + `MASK_VERSION`; re-checking the same garment with unchanged bytes is a cache hit |
| a*b* QA signature of the garment | recomputed per output | `kind=ab_signature`, keyed by clean-PNG hash + `AB_SIGNATURE_VERSION` |
| Clean garment PNG download | per output | per worker process, validated by ETag (one HEAD per output) |
| Brand-model references: download + decode + PNG re-encode | per output | per worker process, keyed by (key, ETag, `BRAND_REF_VERSION`) |
| Tool inputs / brand refs re-encode | per output | same, `REENCODE_VERSION` |
| Style-library photos | already `@cache` per process | unchanged |

Changing a source object changes its ETag/hash → miss; bumping a version constant → miss and a new row (old rows
remain for lineage). Memory cache bound: `ARTIFACT_MEMORY_CACHE_MB` (256).

ML extension point: future artifacts are new `kind`s (`source_mask`, `siglip_embedding`, `dino_embedding`,
`logo_regions`, `detail_regions`) with their own `algorithm_version`. Payload JSON or `object_key` (e.g. `.npy`)
holds vectors of any dimension; when vector search is needed, add one pgvector table per model/dimension rather than
one shared fixed-width column.

## 8. First-preview critical path

Before (after the provider returned): decode + QA → upload candidate PNG → upload the *same* PNG again as the
output → render preview (decode #2) → render display copy (decode #3) → upload preview → upload display → DB.

After: decode + QA → candidate upload **in the background** → render + upload protected preview → wait for the
candidate (usually already done) → DB compare-and-set (the candidate key *is* `image_key`) → SSE event. The display
copy is built after KEEP by `exports.build_display`; until it exists the browser keeps showing the protected preview.
Workspace identity is read before the provider call. Protection is unchanged (`presign_get` and the file proxy now
also refuse `candidates/` keys).

Measured (`benchmark_phase1 critical-path --repeat 15`, 1024×1536, 3.5 MB PNG, MinIO, laptop Docker, under load):

| | p50 | p95 | p99 |
|---|---|---|---|
| Before | 383 ms | 615 ms | 671 ms |
| After | 258 ms | 443 ms | 458 ms |

A −33 % p50 on this path. In absolute terms it is small next to the provider (audit sample: ~32 s p50 for OpenAI),
and the QA retry below 0.80 still doubles an image's time when it triggers.

## 9. SSE-first updates

- `GET /v1/shoots/{id}/events` accepts `Authorization: Bearer` (the web client uses fetch-streaming, so the token is
  never in a URL; `?token=` remains only for old clients). Every connect/reconnect starts with a full `snapshot`
  event, so missed events are reconciled from DB state.
- Output events carry the output's display fields; the client patches its cache instead of refetching.
- A terminal shoot event, or an event for an unknown output, triggers one authoritative `GET`.
- Polling (`FALLBACK_POLL_MS`, 10 s) runs only while the stream is down; streams close once the shoot settles and
  reopen when a redo makes it busy again.
- `/shoot` (main flow) no longer polls every 1.5 s, and the garment is fetched once instead of on every refresh.

## 10. Direct object storage

`/v1/uploads/sign` records an `upload_intents` row (key, workspace, content type, declared size, expiry =
`PRESIGN_EXPIRY_SECONDS`) and is rate-limited per workspace. In `FILES_MODE=presigned` the browser PUTs straight to
storage with a URL that signs key + Content-Type; in `proxy` mode (local default) bytes go through
`/v1/files/{token}`. Every registration (`POST /v1/Apparels`, `POST /v1/brand-models`) runs
`core/uploads.verify_upload`: key under `ws/{workspace}/uploads/` (no sub-paths, no `..`), an unexpired intent of
this workspace, object exists, stored Content-Type equals the signed one, size ≤ declared and ≤ `MAX_UPLOAD_BYTES`.
Mismatches are deleted. Bucket CORS allows GET/PUT/HEAD with only the `Content-Type` header from `CORS_ORIGINS`.

Production: `FILES_MODE=presigned`, R2/S3 bucket private (no public listing or anonymous write), an
`S3_ENDPOINT_PUBLIC` hostname, short `PRESIGN_EXPIRY_SECONDS` (≤15 min), and a lifecycle rule that deletes
`ws/*/uploads/` objects never registered within a day (intent expired, `verified_at IS NULL`).

## 11. Scalability guards

| Guard | Setting / where | Default |
|---|---|---|
| Provider-wide concurrency | `MAX_GLOBAL_INFLIGHT_GENERATIONS` (claim-time, Postgres) | 8 |
| Per-workspace concurrency | `MAX_WORKSPACE_INFLIGHT_GENERATIONS` | 4 |
| Queue depth / oldest job (load shedding) | `MAX_REALTIME_QUEUE_DEPTH`, `MAX_OLDEST_JOB_SECONDS` → 503 `generation_busy` with `retry_after_seconds` | 500, 300 s |
| Daily spend | `DAILY_AI_SPEND_CAP_USD` with `DAILY_AI_SPEND_RESERVATION_USD` headroom at admission; hard stop per output | 50, 5 |
| Provider rate (per worker) | `PROVIDER_TASK_RATE_LIMIT` | 30/m |
| DB connections | `DB_POOL_SIZE` + `DB_MAX_OVERFLOW` per process (API, each worker, dispatcher) | 10 + 10 |
| Redis | broker socket timeouts 2 s / 5 s; one pub/sub connection per open SSE stream | — |

DB budget: `sum(processes × (pool + overflow))` must stay below Postgres `max_connections` minus admin headroom; with
a pooler (PgBouncer/Supavisor) set `DB_STATEMENT_CACHE_SIZE=0`. Generation threads hold a connection only for short
transactions, never across the provider call.

Autoscaling inputs (exposed now: `GET /v1/admin/metrics` → `capacity`, `stage_latency_ms`): oldest unpublished/ready
job age, ready job count, in-flight leases (`outputs.status='generating' AND lease_expires_at > now()`), p95 service
time per stage, CPU of analysis/postprocess pools, and provider quota headroom (in-flight ÷ global cap). Scale
generation replicas only while in-flight < global cap; above it, more replicas just wait.

## 12. Verification

```bash
# tests (Postgres, Redis, MinIO from the compose stack)
docker compose exec db createdb -U studio studio_test   # once
cd backend && S3_ENDPOINT_INTERNAL=http://localhost:9000 S3_ENDPOINT_PUBLIC=http://localhost:9000 \
  S3_ACCESS_KEY=minioadmin S3_SECRET_KEY=minioadmin pytest tests/test_phase1.py

# benchmarks
docker compose exec api python -m app.scripts.benchmark_phase1 critical-path --repeat 15
docker compose exec api python -m app.scripts.benchmark_phase1 run --api http://localhost:8000 --images 4 --json after.json
docker compose exec api python -m app.scripts.benchmark_phase1 compare before.json after.json
```
