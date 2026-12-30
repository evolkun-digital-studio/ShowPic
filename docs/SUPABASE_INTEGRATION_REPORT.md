# Supabase integration acceptance — 2026-12-29

**Decision: NO-GO for production.** The Data API disabled setting has not been independently established, its REST
endpoint is failing schema-cache initialization, one real garment sample still fails ML segmentation, and a pool
size of 40 has not been configured or load-certified. The development pool defaults exceed the available database
capacity. These are separate from passing application regressions.

**Final unique regression total: 365 passed, 0 failed, 0 errors, 0 skipped.** All 35 backend test modules are
accounted for. Passing regressions do not close the operational and ML acceptance gaps above.

## Scope and evidence

Base commit: `16b41fa04433690a1a3a65b50dfa5746ad89fe6d`, plus the integration changes already in the working tree and
the scoped fixes described below. Existing frontend edits, library JSON and library photographs were preserved.
No paid AI calls, production deployment or dashboard changes were made. Local mock generation, local real ONNX
inference, actual ExifTool cleaning, read-only Supabase investigations and download-time repair of existing
validation accounts' clean copies were exercised.

Evidence is saved under [evidence/supabase-2026-12-29](evidence/supabase-2026-12-29/). Scripts live in
`deploy/supabase/`; none prints passwords, connection URLs or authentication tokens. Test fixtures only reset
dedicated local databases ending in `_test`; the remote database was never reset, truncated or migrated here.
The remote schema is at revision **0022**, pgvector **0.8.2** is installed in `extensions`, and both expected
HNSW cosine indexes are present. [Final database acceptance snapshot](evidence/supabase-2026-12-29/database-acceptance.jsonl).

| Evidence | Artifact |
|---|---|
| Database, masks, cleaning failures before repair | [database.jsonl](evidence/supabase-2026-12-29/database.jsonl) |
| Independent role probes and default grants | [database-final.jsonl](evidence/supabase-2026-12-29/database-final.jsonl) |
| Post-repair state and platform client count | [database-after-downloads.jsonl](evidence/supabase-2026-12-29/database-after-downloads.jsonl) |
| Actual inference and coverage | [first probes](evidence/supabase-2026-12-29/segmentation.jsonl), [additional probes](evidence/supabase-2026-12-29/segmentation-more.jsonl) |
| Retained Supabase exports and isolation | [retained-downloads.jsonl](evidence/supabase-2026-12-29/retained-downloads.jsonl) |
| Checkout and round-trip timings | [connections.jsonl](evidence/supabase-2026-12-29/connections.jsonl) |
| Reproduced and corrected transaction/storage boundaries | [before](evidence/supabase-2026-12-29/boundaries-before.log), [after](evidence/supabase-2026-12-29/boundaries-after.log) |
| Final module accounting, commands and source binding | [regression-summary.json](evidence/supabase-2026-12-29/regression-summary.json), [commands.json](evidence/supabase-2026-12-29/commands.json), [source-manifest.json](evidence/supabase-2026-12-29/source-manifest.json) |

## 1. Garment segmentation

The log finding `mask source|fallback|23` is a historical aggregate, not proof of 23 working segmentations.
The fresh pre-repair database snapshot contains **52** finished photoshoot outputs with `mask_source=fallback`,
all `provider=mock`, `model=mock-1`, created 11:28:41–11:49:53 UTC. Their stored fallback coverage is
17.17–17.33%. Another 128 rows have no mask source/provider result; they are not counted as segmentation successes.
The older exact 23-row snapshot was not retained, so its individual membership cannot be reconstructed from an
aggregate alone.

The baked `u2net_cloth_seg.onnx` file is 176,194,565 bytes, SHA-256
`6d2cbc27bfbdc989e1fd325656d65902ecc6a3ccbe94b2d3655ec114efcb128e`. A fresh `Unet2ClothSession` loaded in 5.1–5.58 s
using `CPUExecutionProvider`. The session returned all three category masks; the installed rembg implementation's
upper/lower/full order matches the application's category indexes. No model download was needed.

| Actual inference sample | Upper-body model coverage | Returned mask source | Interpretation |
|---|---:|---|---|
| Stored mock output `e816407d-3890-4203-94a9-1ab05c33e689` | 0.001% | fallback, 17.1753% | Synthetic shirt not recognized as upper clothing |
| Existing garage back-view shirt, library image 01 | 0.0256% | fallback, 75.2417% | **Current real-image segmentation failure**; background-heavy fallback |
| Existing red-studio image 03 | 20.1800% | cloth_seg | ML mask produced |
| Existing green-studio image 15 | 8.3781% | cloth_seg | ML mask produced |
| Existing white-studio jacket image 16 | 32.5476% | cloth_seg | ML mask produced; visually checked against the jacket |

The model is loaded and capable of inference. Mock-image limitations explain the tested mock failure, but do not
explain away the real back-view failure. **Only three of these five probes produced ML masks. Neither fallback
counts as successful ML segmentation.** Saved binary masks substantiate coverage, not pixel-level accuracy: no
annotated ground truth or IoU acceptance benchmark was available. Before release, define the expected supported
views and validate back views against a labeled evaluation set; fallback must remain distinguishable in QA.

## 2. Metadata cleaner and exports

The three failed rows were earlier validation runs, not the newly exercised cleaner run:

| Output | Created UTC | Recorded failure |
|---|---|---|
| `cf0d1057-6892-4cdd-b0d8-98dac4f2d154` | 11:35:54.703889 | `cleaner unreachable: ConnectError` |
| `ef4ffa3e-8594-4071-b464-f608391b0d27` | 11:35:54.718053 | same |
| `9211c2aa-0360-4fd4-b294-cb94f52811fd` | 11:35:56.208132 | same |

All belong to `validate-*@example.com` account owners. Their last failed updates were 11:37:39–11:37:42 UTC.
This establishes their age and ownership; it does not prove an intentional outage experiment. The recorded cause
is cleaner connectivity, not ExifTool rejecting those images.

Fresh behavioral evidence:

- Cleaner service suite: **16 passed, 0 failed, 0 skipped**, with ExifTool present. These include tagged files,
  forbidden metadata removal and allowed structural/provenance metadata.
- A separate real-service API exercise passed for two newly mock-generated images: keep → clean PNG → JPEG → ZIP,
  then repeat after simulating an old failed clean state. File formats, readability, original dimensions and
  cross-workspace 404s were checked. Lifecycle-only segmentation in this exercise was explicitly fallback.
- The actual retained Supabase records were then downloaded through the current ASGI application connected to
  Supabase and the real local cleaner. **Nine retained images** returned PNG and JPEG HTTP 200, nine ZIP downloads
  succeeded, and nine foreign-workspace output downloads returned 404. Downloading repaired the three failed
  clean copies; all nine ended `clean`. Ledger row count and amount sum were unchanged. This exercised current
  backend code against real retained data, not a production deployment or browser/network ingress.

## 3. Database and API performance

The reported `shoot_create p95=4085 ms`, checkout `p99=2508 ms` and seven idle-in-transaction connections are historical
observations. The exact request/connection traces tying those three figures together were not retained. There is
no defensible paired before/after endpoint benchmark here, and no claim that the 4.085 s p95 has been eliminated.

Concrete findings:

1. `sitecustomize.py`'s historical checkout measurement wrapped SQLAlchemy `Pool.connect()`. It includes new
   connection setup and `pool_pre_ping`; it is **not pure queue contention time**. Fresh one-client, one-connection
   read-only measurements: cold checkout 1399.54 ms; 50 warm checkouts p50/p95/p99 48.00/69.37/293.87 ms; 50
   `SELECT 1` calls p50/p95/p99 98.43/346.28/353.13 ms. Network/client overhead is material even without saturation.
   These are diagnostic samples, not endpoint load certification.
2. Remote `pg_stat_statements` showed ordinary frequently executed shoot/ledger queries with small server times
   (shoot lookups mean 0.08 ms; ledger inserts mean 2.73 ms), while a large output SELECT family had mean 148.44 ms
   and max 692.48 ms over 18 calls. Cumulative normalized statistics cannot identify a particular slow request.
3. Shoot creation has sequential authentication/membership reads, idempotency lookup, spend-cap aggregation,
   garment/preset/model reads, shoot insert, credit lock/balance/ledger writes, output insertion, outbox insertion,
   commit, synchronous best-effort outbox publication and response reads. Duplicate in-flight idempotency keys
   additionally wait for the winning insert/transaction. Several dozen network round trips can dominate a request.
4. The shoot-list response calls `shoot_out()` sequentially per shoot, issuing output queries and sometimes source
   lookups per row. `generate_output()` separately reloads output position and workspace identity. These are
   consolidation/batching opportunities. `_ensure_shown()` can also hold an API read transaction while building a
   missing historical preview through another session. No broad query/credit rewrite was made without a benchmark.
5. The SSE endpoint retained its authorization read transaction until the stream ended. A regression reproduced
   that condition; it now explicitly rolls back the read transaction before returning the stream. Worker preparation
   and download connection-release changes already in the working tree were exercised. No fresh remote
   idle-in-transaction sessions were observed in the database snapshots or one-client connection probe. That
   idle snapshot **does not prove** zero idle transactions under load or uniquely identify the seven historical PIDs.

The original per-workspace advisory transaction lock and business commit boundary remain: shoot, credit hold,
outputs and durable outbox job commit together. Those lock/ledger queries are necessary integrity work; removing
them to improve latency would invalidate the credit guarantee.

## 4. Database security

**Current role-denial checks pass; overall Data API configuration remains unverified.**

Fresh independent SQL checks show `anon`, `authenticated`, `service_role` and `authenticator` have no `public`
schema USAGE and zero table privileges. Twelve direct `SET LOCAL ROLE` / table SELECT probes—three Data API roles
times users/workspaces/garments/credit_ledger—each fail with SQLSTATE **42501**. This is authorization evidence
independent of the HTTP endpoint's availability.

Two `public` helper functions still inherit PUBLIC execute permission. Both are security-invoker functions and
are inaccessible to these roles while schema USAGE remains revoked. Default privileges for objects created by
`postgres` exclude Data API table/sequence grants; `supabase_admin` retains its separate broad defaults. Preserve
the migration-owner assumption and recheck grants if ownership or schema privileges change.

The application connects as `postgres` (`rolsuper=false`, `rolbypassrls=true`). Workspace isolation therefore
depends on the application's authorization filters, not a database RLS boundary for this role. API isolation tests
and retained-record foreign-workspace probes exercise that boundary; they do not prove isolation against arbitrary
SQL issued with the application's database credentials.

All four fresh external REST probes return **503 / PGRST002**. Supabase documents this as a schema-cache query/
initialization problem, including possible stale exposed-schema configuration, not evidence of disabling the API:
[Supabase PGRST002 troubleshooting](https://supabase.com/kb/troubleshooting/postgrest-error-pgrst002-could-not-query-the-database-for-the-schema-cache-c396e9).
Two `PostgREST 17.2` authenticator sessions remain visible. No authenticated dashboard or management configuration
evidence was obtained establishing the disabled toggle. **Do not mark this security PASS.**
`validate.py` was corrected so an arbitrary HTTP error no longer passes the anonymous authorization check.

Before GO: independently read the project's authenticated Data API configuration, establish its disabled state,
and inspect PostgREST service logs/exposed schemas to resolve PGRST002. No dashboard configuration was changed here.

## 5. Connection pool budget

Fresh database settings: PostgreSQL 17.12, `max_connections=60`, three superuser-reserved slots,
`reserved_connections=0`, **57 generally usable**.
The final snapshot shows five platform client connections: two PostgREST, two pooler/authentication and one
monitoring connection. The budget below reserves eight platform slots rather than assuming that idle snapshot is
a peak. Internal background processes such as pg_net/cron must not all be counted as ordinary client slots.

The bounded session-pool probe opened 15 simultaneous clients; client 16 failed. All probe clients were closed.
This observes the current admission boundary; without authenticated pool configuration it does not independently
read the exact dashboard setting. **40 remains a proposal**, not a measured setting or completed load test.
The repeated probe classified the 16th client's error as a capacity rejection, rather than a connection timeout.

For API processes `A`, async cap `a`, API sync cap `s`, worker processes `W`, worker sync cap `w`, overlapping rollout
generations `R` and operational clients `O`:

`maximum application/operational clients = R × [A × (a + s) + W × w] + O`

Each cap includes both pool size and max overflow. Threads share their process's pool; prefork workers and extra
API/worker replicas each add pools. Beat currently publishes Redis tasks only and opens **zero** DB connections;
the workers executing its scheduled tasks are already counted in `W`. A future database-backed Beat scheduler
would require an additional budget.

The table compares the documented target deployment of **two API processes and one worker process**. The currently
running local Compose command uses Uvicorn reload with **one serving API process**, one Celery thread-pool process
and one Beat process; that local stack currently points at local PostgreSQL, not Supabase. For that one-API
topology, the development caps total **80** steady and **163** with a complete overlap plus three operational
connections. Reload supervisors/watchers do not add application DB pools. The remote acceptance snapshots were
taken after the previous rehearsal API/worker processes had stopped; their idle platform counts are not load tests.

| Configuration | API (2 processes) | Worker (1 thread-pool process) | Steady | Full rolling overlap + migration 1 + admin 2 |
|---|---:|---:|---:|---:|
| Current development defaults | 2 × ((10+10)+(10+20)) = 100 | 10+20 = 30 | **130** | **263** |
| Previous temporary recommendation | 2 × ((2+1)+(1+0)) = 8 | 3+2 = 5 | **13** | **29** |
| Proposed larger deployment profile | 2 × ((3+1)+(2+0)) = 12 | 3+2 = 5 | **17** | **37** |
| Conservative current admission budget | 2 × ((1+0)+(1+0)) = 4 | 1+0 = 1 | **5** | **13** |

Use the conservative profile until a larger pool is approved and validated. Explicitly set every overflow to zero
for that profile. It fits the observed 15-client admission boundary with two slots spare, including two overlapping
API and worker generations and three operational connections. This certifies the arithmetic for the stated
topology, not throughput; a single worker connection serializes short DB work.

For a pool of 40, the proposed application's 34 rollout clients plus three operational clients fit arithmetically.
If all operational clients go through the same session pool, demand is 37/40. If migration/administration connect
directly, session demand is 34/40 but all three still consume global database slots. Even the conservative
worst-allocation calculation `40 pool + 3 direct + 8 platform allowance = 51 < 57` depends on one active application
role/database/pooler and bounded platform use. Other poolers/roles/replicas invalidate that calculation.

Supabase specifies that pool size applies per role/database, and separate poolers and platform services add their
own connections: [connection management](https://supabase.com/docs/guides/database/connection-management).
The subscription tier and authenticated pool settings were not independently read; the safety calculation is
bound to the measured 60-slot capacity, not an assumed plan name. No dashboard settings were changed.

## 6. Regression and transaction safety

| Final unique test scope | Passed | Failed | Errors | Skipped |
|---|---:|---:|---:|---:|
| Default backend pytest, all 35 modules, including seven new boundary cases | **348** | **0** | **0** | **0** |
| Real metadata-cleaner service suite, with ExifTool | **16** | **0** | **0** | **0** |
| Real cleaner through API, storage, PNG/JPEG/ZIP and retained-state recovery | **1** | **0** | **0** | **0** |
| **Total, with duplicate reruns removed** | **365** | **0** | **0** | **0** |

The default backend results do **not** use `regression_plugin.py`. They use the repository's normal mock AI
provider and normal fixtures, including its per-test mocks. Tests were run module by module in fresh Python
processes to bound ONNX memory; this is not a single monolithic-process invocation or a production load test.
The original runner and a final runner covered complementary modules. Once every module had a passing default
result, duplicate work still running in those harnesses was stopped. The final module map identifies the accepted
artifact for each module; these stops are not counted as passes or as additional test failures.

An **additional** complete functional run using the explicit synthetic-segmentation plugin returned
**345 passed, 0 failed, 3 skipped**. Those three skips were frontend privacy checks absent from the backend-only
mount. A separate unmodified run with frontend sources mounted read-only returned **10 passed, 0 skipped** for
that entire module, closing all three skipped checks. The final backend total above uses that complete rerun.
The extra functional run, privacy rerun, focused reruns and five real-image probes are not added again to the
365-test total. ML success remains three masks produced out of five actual inference probes, as detailed above.

Two early module attempts (`test_qa_gate.py`, `test_style_library.py`) exited **137** while sharing a memory-limited
runner with other pytest processes. This indicates SIGKILL; memory pressure is consistent with the shared runner,
but a historical kernel OOM event was not retained. They never produced completed module results and were not assertion-failure
evidence. Both later completed under default pytest, **11 passed** and **50 passed** respectively. No existing
pytest assertion failures remained, and **no new regression was observed** in the completed final collection.

The new focused boundary suite currently passes seven tests against real PostgreSQL and storage:

- Read-release refuses pending ORM inserts, edits and deletes instead of silently committing them.
- The connection is returned and retained ORM snapshots do not overwrite another session's changed column when
  a different column is subsequently written.
- Custom-prompt moderation executes without a retained transaction; rejection leaves shoot, ledger and outbox
  counts unchanged.
- SSE releases its authorization transaction before streaming.
- A generation lease stolen during full-resolution upload discards the old result and deletes exactly that
  attempt's full-resolution, preview and display objects. The new owner's storage object and row ownership survive;
  no stale attempt-history row is inserted.

Before the fixes, the initial six-test boundary suite reproduced five failures: three pending-write commits, SSE
transaction retention, and three leaked objects on mid-upload lease loss. Those failures were corrected; the
additional moderation test was added afterward. Existing credit/idempotency/crash-recovery tests are included in
the broader runs. No completion claim is based solely on source inspection.

To distinguish old defects from new regressions, the `HEAD` versions of the two affected production modules
(`router.py` and `pipeline.py`) were copied into an isolated baseline container directory, retaining the same
working-tree fixtures/configuration and unrelated image library. The SSE and lease-loss tests both failed there:
**2 expected failures**, [baseline evidence](evidence/supabase-2026-12-29/baseline-bugs.log). Both pass with the final
source. Thus transaction retention in SSE and leaked losing-attempt objects were **pre-existing defects fixed
here**, not newly introduced integration regressions. The pending-write guard hardens the integration's new
`release_connection()` helper. The real back-view segmentation limitation remains in the unchanged imaging path.

The default runs span the investigation's transaction fixes; the final source also received the complete
functional pass and the final default boundary pass. The source manifest binds this report to the delivered files.
`git diff --check` and AST parsing passed. Ruff was unavailable, so no Ruff result is claimed. No migrations,
dashboard settings or production releases were applied during this work.

## Required before a production GO

1. Obtain authenticated evidence of Data API disabled state and resolve/explain the schema-cache failure.
2. Establish supported-view segmentation acceptance on labeled real garments; resolve or explicitly gate the
   back-view failure. Keep fallback results out of ML success counts.
3. Apply an approved explicit connection budget for the actual rollout topology; if adopting 40, verify the setting
   and run a bounded representative multi-process load test with platform services included.
4. Use request/connection traces under representative mock-provider staging load to establish acceptable
   create-shoot latency and transaction lifetime. The historical 4085 ms / 2508 ms / seven-session observations
   cannot be declared resolved from an idle snapshot or a one-client diagnostic probe.
