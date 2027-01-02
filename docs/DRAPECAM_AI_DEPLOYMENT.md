# Activation runbook and production blockers

No production migration, push or deployment was performed. Keep `INTELLIGENCE_ENABLED=false` until
the optional schema and services have been reviewed in the intended environment. Existing image generation
uses its existing provider and configuration. The user explicitly requested that missing integrations stay off.

Run local checks using [the isolated runner](../deploy/local/Test-DrapecamIntelligence.ps1) and the exact
commands in [continuous learning](DRAPECAM_CONTINUOUS_LEARNING.md). It never derives a test connection
from Supabase URLs. Do not use the running application's default Alembic connection for local test resets.

Environment names added to `.env.example`: `INTELLIGENCE_ENABLED`,
`INTELLIGENCE_EMBEDDING_MODEL_DIR`, `FASHION_SOURCE_INTERVAL_HOURS`. The model directory must be
container-visible, reviewed and contain only declared/checksummed Hugging Face processor/config/tokenizer/
safetensors artifacts plus `manifest.json`. No weights or heavy neural packages were installed. The adapter
uses one lazy CPU model, a bounded artifact budget and one inference lock; GPU execution is not validated.

`intelligence-worker` consumes the new queue with concurrency 1, sync DB pool 2/overflow 0, async pool 1/
overflow 0 and an empty paid-provider key. Existing generation workers retain their queues. Beat dispatches
the transactional outbox and schedules due intelligence jobs; workers recheck feature/consent state. Include
the extra process in Supabase's connection budget before activation. Do not enlarge pools to solve lock bugs.
No session-level database locks or pooler-incompatible long-lived constructs were added.

For reviewed local application activation, use a separate local application DB (not `*_test`), explicitly set
`DOCKER_DATABASE_URL` and `DOCKER_SYNC_DATABASE_URL` to that local DB, apply migrations 0027–0034
there, set `INTELLIGENCE_ENABLED=true`, then start existing services plus `intelligence-worker`. Bootstrap
existing presets/storage using the repository's normal local setup. The tests' synthetic vision provider is
never a production fallback: a real scan needs the existing explicitly authorized vision configuration.

Before production activation:

- Review all migrations and application authorization; verify server-only RLS with the deployed backend role.
- Budget the extra DB worker connections and storage retention; verify R2 conditional writes and cleanup retries.
- Review consent wording, deletion timing, raw-data agreement, reset boundaries and operational retention.
- Supply reviewed weights/dependency locks and validate actual CPU/GPU inference, licenses and memory.
- Supply approved supporting-clothing masks before permitting reference styling; keep strict UNKNOWN gating.
- Obtain licensed current-fashion sources and independent dated observations before claiming live trends.
- Calibrate quality/failure/compatibility models with sufficient real labels and held-out evaluation.
- Finish approval/canary/deployment/rollback administration, artifact garbage collection and drift monitoring.
- Complete full backend regressions, browser/mobile review and controlled latency/cost/quality benchmarks.

No command in this document authorizes production activation. New source fixtures, generated test photographs
and synthetic labels prove software behavior only. No claim is made that customer satisfaction, garment fidelity
or fashion quality improved, or that the external image-generation provider was trained.
