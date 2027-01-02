# Drapecam continuous learning — implemented local runtime

Updated 2027-01-01. Read [implementation progress](DRAPECAM_AI_IMPLEMENTATION_PROGRESS.md)
for current test results and incomplete phases. This is a partial implementation of the larger
Fashion Intelligence specification, not a claim of production readiness or improved fashion quality.
Existing uncommitted Phase 1 work was preserved and extended. No production migration, deployment,
push, model download, image-model training or paid provider invocation was performed.

## Architecture and consent boundaries

```mermaid
flowchart TD
  Upload[Garment upload] --> Scanner[Existing pixel scanner]
  Scanner --> Profile[Versioned garment profile]
  Profile --> ScanEvent[Optional embedding outbox job]
  ScanEvent --> Encoder[Reviewed local encoder or unavailable]
  Profile --> Shoot[Existing shoot API and provider]
  Metadata[Approved source metadata] --> Planner[Opt-in typed outfit planner]
  Trends[Evidence-backed trend snapshots] --> Planner
  Preferences[Consented workspace colour preferences] --> Planner
  Planner -->|Eligible unreferenced Studio White only| Shoot
  Shoot --> Quality[Existing measured quality checks]
  Quality --> Delivery[Protected image delivery]
  Delivery --> Feedback[Written feedback, stars, preferred image]
  Quality --> Events[Transaction-bound operational events]
  Feedback --> Events
  Events --> Outbox[Existing durable job outbox]
  Outbox --> Processor[Dedicated intelligence worker]
  Processor --> Gate[Current consent, capture epoch, master and feature switches]
  Gate --> SGD[Workspace output-acceptance SGD in shadow mode]
  SGD --> Artifacts[Immutable JSON checkpoints in existing object storage]
  Artifacts --> Inference[Checked reload and shadow inference]
  Artifacts --> Rollback[Admin rollback and workspace learning pause]
```

Operational records never imply training permission. Capture records the master settings revision,
consent epoch and whether online enrollment was authorized at that moment. Processing checks them again.
Enabling a switch later cannot enroll events captured without permission. Reconciliation restores
missing terminal telemetry without retrospectively enrolling it. Uploaded-photo embeddings additionally
require the separate training agreement. Raw prompts/comments/keys are excluded from event payloads.

`LearningSettings` remains the master switch. `IntelligenceControl` supplies separate feature flags.
With the optional runtime enabled, scheduled batch training honors its own flag and passing candidates
remain shadow models while human approval is required. No new automatic deployment path is active.

## Actual learning

The new model is **output acceptance from QA features**, using incremental logistic SGD in NumPy.
It is not a trained outfit-compatibility model, a fashion foundation model, or a fine-tuned image provider.
Feature version is `qa-preference-v1`; algorithm version is `output-acceptance-logistic-sgd-v1`.
Explicit like/dislike, eligible star-derived labels and preferred selections can supply labels.
Neutral ratings, regeneration alone and missing feedback remain unlabelled. Keep is a weaker signal.
Downloads produce operational request events and are not silently treated as verified correctness.

Each workspace has its own checkpoint pointer. `FOR NO KEY UPDATE` serializes learning/consent writers
while remaining compatible with outbox foreign-key locks. PostgreSQL transaction locks are compatible
with transaction poolers; no session advisory locks, temp tables or persistent cursors were introduced.
Concurrent workers cannot overwrite each other's versions. A bounded regression recreates the outbox
foreign-key lock and requires the worker lock to complete within two seconds.

Updates evaluate each new example before training it. Duplicate datasets create no version. Corrected
or removed labels trigger deterministic replay from current authorized labels. JSON is canonicalized,
checksummed, stored under a fresh UUID key with conditional create, and validated on load. No pickle
or executable artifact is accepted. Rollback checks tenant/schema/consent compatibility, restores the
checkpoint pointer and pauses future updates. No production ranking is replaced by these shadow models.

Consent withdrawal invalidates operational training eligibility and deletes feedback, checkpoints,
preferences, registry rows and embeddings. Artifact deletion is durably queued and works even if the
optional runtime is subsequently disabled. Failed deletion jobs retry; queue consumption must remain
available for privacy cleanup. Orphan artifacts after an uncertain storage/database commit still need
a production garbage-collection policy.

## Storage and migrations

| Migration | Added behavior |
|---|---|
| 0027 | Intelligence controls, events, snapshots, quality/failure records |
| 0028 | Space-specific pgvector garment embeddings; per-model HNSW indexes created after encoder review |
| 0029 | Approved sources, observations, crawl runs and trend snapshots |
| 0030 | Immutable shadow model versions and workspace checkpoint pointers |
| 0031 | Customer colour preference controls and reset boundary |
| 0032 | Version-bound star ratings and unique preferred image per shoot |
| 0033 | Server-only RLS defaults on optional intelligence tables |
| 0034 | Remove operational scanner proofs from dataset views; exporter keeps strict privacy guard |

All eight migrations have downgrade functions. Tests reverse to 0026, upgrade to head and check that
workspace rows survive. RLS has no public policies: use the existing trusted backend database role.
Application authorization still filters every customer operation by workspace; admin endpoints require
the distinct administrator session. The RLS test uses a transaction-local read-only role to verify denial.

## Local commands

Existing Docker services must be running. The test runner validates a `drapecam_*_test` name, creates
only that local Docker database, and explicitly overrides both DB URLs, Redis, MinIO credentials/bucket
and provider key. Its pytest fixture **resets that test database's public schema**. Never share its DB
with a running application or another schema-resetting suite.

```powershell
# Install pinned test tooling into the local Docker cache only when missing, then run new intelligence checks.
pwsh -File deploy/local/Test-DrapecamIntelligence.ps1 -BootstrapTools
# Run all backend tests in a separate isolated database.
pwsh -File deploy/local/Test-DrapecamIntelligence.ps1 -All -DatabaseName drapecam_full_validation_test
docker compose exec -T web npm test
docker compose exec -T web npm run typecheck
# Free, read-only historical metadata probe. No images or database writes.
docker compose run --rm --no-deps -v ./backend:/repo/backend -w /repo/backend -e PYTHONPATH=/repo/backend -e OPENAI_API_KEY= api python -m app.scripts.probe_fashion_source
```

The normal generation stack is still configured by `docker-compose.yml` and the existing `.env`.
Do not run migrations with its default DB URLs without first checking their target: this workspace's
normal application is configured for Supabase. The runner above is the safe local validation path.

For a separately reviewed local application activation, point both Docker DB overrides at an isolated
local application database, apply migrations there, then set `INTELLIGENCE_ENABLED=true` and start the
`intelligence-worker` alongside the existing API, worker, beat and web services. Do not reuse a test DB.
Automation flags remain off until explicitly enabled through `/admin/intelligence`.

## Limitations

Neural weights/dependencies, reference clothing masks, calibrated human quality labels, licensed current
fashion observations, multi-task fashion training, new production deployment/approval orchestration and
comprehensive GPU/latency/cost benchmarks remain unavailable or incomplete. Current source ingestion
provides historical knowledge, not current popularity. Reference styling remains blocked. The customer
shoot UI remains reference-only; automatic studio styling is currently exposed through the existing
shoot API. See the final report and phase checklist for precise evidence and remaining work.
