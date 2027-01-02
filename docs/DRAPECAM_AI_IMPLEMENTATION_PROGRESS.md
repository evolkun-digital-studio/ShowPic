# Drapecam AI implementation progress

## Objective and boundaries

Implement the customer's 21-phase Fashion Intelligence request in the existing application, preserving
the generation provider and reference locks. Keep production data intact. Tests and migrations run only
against an isolated local Docker database ending in `_test`, isolated Redis databases and a test bucket.
Never expose secrets, add production mocks, deploy, push, or make new paid calls outside existing approval.
The customer's explicit request to keep this file in `docs/` overrides the durability skill's default
scratch-file location. Resume by reading this file and the audit before making further changes.

Started 2027-01-01. Branch `feat/testing`; this continuation inherited uncommitted changes. API/worker currently use Supabase;
the existence of local Postgres does not make their default connections safe for destructive tests.

## Status vocabulary

Pending → In progress → Implemented → Tested → Verified. Blocked items name their missing prerequisite.
Verified means current-source executable evidence and review; no model is trained or
operational merely because a schema, adapter, source file or model name exists.

## Phase checklist

| Phase | Scope | Status | Evidence / remaining work |
|---|---|---|---|
| 0 | Repository/runtime audit and baseline | Tested | Audit complete, frontend75/typecheck and backend91 baseline pass; independent artifact review pending. |
| 1 | Generation learning infrastructure | Tested | Current65-test suite covers lifecycle/guards and reversible migrations. Broader regressions pending. Dedicated queue consumer configured; activation stays OFF. |
| 2 | Garment intelligence profile | Tested | Real upload/GET profile and extended confirmation workflow tested, including reported eight-colour palette. Frontend78/typecheck pass. No paid vision accuracy benchmark run. |
| 3 | Embedding adapters and retrieval | Tested / Blocked | Interface, local artifacts, scan queue, pgvector isolation/indexes/cache tested. Neural inference BLOCKED: no reviewed weights or torch/transformers. No semantic vectors fabricated. |
| 4 | Permitted fashion source connectors | Tested | 16 tests pass. Actual Met Open Access API probe returns two historical records. Admin source registration/disable/import/crawl wired. Retailer/social/current trend credentials remain unavailable. |
| 5 | Trend calculations | Tested / Partial | 19 tests pass: 7/30/90/180-day windows, dedup/decay/provenance, source withdrawal and insufficient evidence. Daily scheduler wired. No current live fashion observations. Regional/seasonal statistical models and history retention remain. |
| 6 | Reference-constrained stylist | Tested / Partial | Opt-in existing POST/shoots Studio White path applies a real plan. Referenced edits blocked before credits because supporting-clothing masks are absent. Customer shoot UI remains reference-only. |
| 7 | Explainable outfit ranking | Tested / Partial | Typed candidate enumeration, versioned rules/weights, missing features omitted, trend evidence bonus, plan/candidate breakdown recorded in output metadata. Learned compatibility model not validated. |
| 8 | Fashion RAG and memory | Tested / Partial | Authorized structured observations and current trend evidence can influence eligible plans; fixtures excluded and fallback preserved. Neural/generation-outcome retrieval remains blocked/incomplete. |
| 9 | Structured prompt strategy | Partial | Typed plan appended to existing versioned prompt, immutable anchor rules, explicit current colour overrides. Autonomous learned prompt selection and comprehensive contradiction parser pending. |
| 10 | Image quality intelligence | Partial | Existing PASS/FAIL/UNKNOWN checks retained; diagnostic failure mapping ignores UNKNOWN, bounded measured analytics API added. No new calibrated DINO/OCR/texture quality claims. |
| 11 | Failure taxonomy and repair | Partial / Blocked | Known measured checks map to explicit codes. Existing bounded retry/compositing preserved. Extended localized repair disabled; annotated regions, calibration and authorization unavailable. |
| 12 | Feedback intelligence | Tested / Partial | Written feedback guards, stars and preferred-image endpoint/UI wired and tested. Ratings remain version/owner/consent gated, neutral stars unlabelled. Rich fashion-text label tasks remain. |
| 13 | Memory, incremental and batch learning | Tested / Partial | Actual per-workspace output-acceptance SGD demonstrated, 23 tests pass. Checkpoints, concurrency, label replay, consent/OFF/duplicates tested. Seven-model fashion learner, drift calibration and new batch-promotion lifecycle remain. |
| 14 | Customer personalization | Tested / Partial | Colour preferences: owner opt-in/UI/API, consent, reset/delete, cold start, five-image threshold, tenant isolation, instruction override tested. Other requested preference types not implemented. |
| 15 | Model registry/MLOps | Tested / Partial | Immutable checksummed S3 JSON versions, schema/dataset metadata, shadow inference and rollback demonstrated. New production deployment lifecycle remains disabled and unimplemented. |
| 16 | Admin AI Intelligence UI | Tested / Partial | Admin namespace/proxy/navigation and eight sections wired to real endpoints. Sources, controls, imports, trends, models, quality/failures and rollback available after local activation. Frontend78/typecheck pass; full dataset/deployment UI and browser review remain. |
| 17 | Queues/resources/performance | Partial | Dedicated optional worker, small pool, lazy bounded CPU encoder, caches, outbox retries, source limits and sampled analytics. Full resource/cost/latency benchmarking pending. |
| 18 | Regression/migration validation | In progress | Frontend78/typecheck and current65-test focused suite pass. Strict QA defaults and privacy fixes tested; broad backend reruns are bounded and sequential after local memory exhaustion. No full-suite pass claimed. |
| 19 | Demonstrated learning/intelligence cycles | Tested / Partial | Actual SGD, persistence/reload, changed inference, duplicates/OFF/concurrency/rollback demonstrated with synthetic labels. Full neural fashion cycle BLOCKED by absent weights. |
| 20 | Documentation and delivery report | Implemented / Updating | All15 requested documents plus audit/progress/delivery report exist. Evidence and working-tree inventory updated at delivery. |

## Falsifiable acceptance criteria

1. A generation terminal event, delayed feedback, incremental update, persisted reload and subsequent
   prediction are connected end to end in an isolated test; duplicate feedback leaves checkpoint unchanged;
   learning OFF prevents parameter updates; rollback restores the previous prediction.
2. Local integration tests prove events and ledger actions are idempotent and learning failure cannot roll
   back successful image generation. Existing shoot and Supabase regression tests remain green.
3. Approved-source ingestion → provenance/dedup → trend calculation → constrained outfit candidates →
   retrieval/ranking → generation prompt is exercised by tests; disabled styling leaves existing prompts
   and supporting clothes unchanged. Source fixtures are never labelled live observations.
4. Models report actual loaded/inference/availability state; embeddings from different spaces cannot be
   compared. Training without sufficient verified, authorized labels returns an explicit insufficient state.
5. Admin controls persist, are enforced again inside queued jobs, and metrics come from actual stored data.
   Frontend type checking and focused tests pass. Unknown quality measurements cannot silently pass.
6. Reversible migrations upgrade/downgrade locally; defaults leave unvalidated automation OFF. No tests
   use/reset Supabase, and secrets never appear in evidence.

## Investigation packets (read-only, no overlapping implementation ownership)

- A: learning lifecycle, event/outbox/consent/registry integration. Inspect only; identify exact wiring points.
- B: visual models, quality, generation/reference locks, model dependencies and documented evidence.
- C: frontend/admin/feedback, existing AI documentation and source/crawler/styling gaps.
- Parent: database/schema/configuration, full phase requirements, runtime baseline, integration design.

Implementation ownership/dependency packets will be recorded after Phase 0 and before delegated edits.

## Evidence log (append only)

- Discovery: attached request read; phases 0–20 enumerated. `git branch --show-current` returned
  `feat/testing`; `git status --short` returned no entries. Existing migrations run through `0026`.
  This establishes navigation context, not feature completion.

## Resume point

Resume on 2027-01-02: preserve all existing uncommitted changes. Do not delegate: current session
instructions prohibit unrequested agents. Latest source/API confirmation fix is live: 16 colours instead
of5. User's screenshot had8 colours and was rejected by the old5-item confirmation schema. The local API
was restarted gracefully, generation worker left running, and served OpenAPI now confirms16.
The interrupted session's containers exited137 without a matching recorded Docker OOM event; there are
no active old orchestrators. Batch2/4 retry passed76 checks,477 warnings in367.24s (2GiB, initially1CPU,
then2CPU). Session84769 first validates the new32MiB/four-entry immutable-reference PNG cache with the
intelligence and full style-library suites on `drapecam_validation_test`, Redis5/6. If that passes it runs
batches5–15 on `drapecam_early_batches_test`, Redis9/10, then18 on `drapecam_batched_validation_test`,
Redis13/14, all sequential2GiB/2CPU. Batch3 passed76 checks; its56,225s
wall duration spans the overnight clock/suspension gap and is not a performance result.
Do not reset an active test database concurrently. Batch1 previously passed48 checks. The first launch of1–15
failed before executing tests because of unsupported Compose resource flags; the corrected test-only
overlay works. A concurrent rerun exhausted local memory in2–4/collection and was stopped; those are
not code-test passes. The current focused65-test suite passed in36.12s after concurrency was reduced.
Read JSONL/XML and this log; do not report a complete backend pass until every collected case is covered.

- Baseline frontend commands exited 0: `npm test`: `# tests 75`, `# pass 75`, `# fail 0`;
  `npm run typecheck`: route types generated, TypeScript returned no errors.
- Local `docker compose exec -T db createdb -U studio drapecam_intelligence_test` exited 0.
  Backend baseline uses explicit local URLs, Redis 9/10, isolated bucket, blank provider key.
  Evidence target `backend/drapecam-ai-baseline.xml`; running session 85279. No concurrent schema-resetting
  suite may use that database until it finishes.

- Read-only runtime aggregate query exit 0: 59 garments, 63 shoots, 215 outputs, 14 feedback records,
  15 preference runs, 0 active preference models, 1 ML-consenting workspace, schema 0026, learning ON.
  These counts do not establish verified training examples or real-world fashion improvement.
- Baseline artifacts saved with exit 0: `docs/evidence/drapecam-ai/frontend-baseline.log` and
  `docs/evidence/drapecam-ai/frontend-typecheck-baseline.log`.
- Independent Phase 0 source review confirmed core findings; runtime observations and the still-running
  backend baseline were explicitly not independently confirmed. Phase 0 is not yet marked Verified.

## Implementation packets and ownership

P1-A: `audit_learning` owns new `backend/app/intelligence/{__init__,models,events}.py`,
`backend/app/workers/intelligence.py`, migration `0027_intelligence_events.py`, and new event tests.
Seam: `capture_output(db, output_id, event_type, *, extra=None, event_key=None)` returns UUID or None;
`capture_feedback(db, feedback)` captures the current revision; `process_event(event_id)` is idempotent;
`recover_events()` retries stranded events. No new-table query unless `settings.intelligence_enabled` is True.
Snapshots, quality/failure records and existing-outbox dispatch share a savepoint; never commit the caller,
touch credits or invoke providers. A controls row has id1, revision, flags JSON, weights JSON, updated_at.

P1-B: `audit_vision` owns `backend/app/learning/{runtime,interpret,outcomes}.py` and guard/privacy tests,
including the old redo-negative expectation. Recheck master/consent before external calls AND writes;
redact PII, preserve retired coefficients, leave ambiguous redo unlabelled. Add capture_feedback via a safe
optional hook after A exists. Separate data withdrawal still erases customer training data.

P1-Root: parent owns config, db/models registration, main/routers, pipeline/tasks/outbox/Celery wiring,
test runner and audit/progress docs. Parent does not edit A/B files without coordination. A defines the
event seam before Root wires lifecycle; B may add the safe event import after A exists. Every packet
uses its own local test database, blank provider key, explicit pools and isolated Redis/bucket.

Checks: new packet regressions first fail for missing behaviour, then pass under the identical command.
Parent runs integrated event/guard/learning/outbox/credit/Supabase tests, followed by an independent
read-only review. Later source edits invalidate affected evidence. Backend baseline still describes the
pre-change state loaded by its already-running process, not verification of these new changes.

- Backend pre-change baseline completed exit 0: **`91 passed, 637 warnings in 697.23s (0:11:37)`**.
  Artifact `backend/drapecam-ai-baseline.xml`. This verifies the recorded starting baseline, not later changes.
- Root cancellation lifecycle regression RED (local drapecam_lifecycle_test): exit1, `1 failed`;
  owner POST `/v1/shoots/{id}/cancel` returned404 instead of200. Changes then added transaction-bound
  cancellation, lease fencing, exactly-once credit release, and per-output cancellation events. Identical
  test command rerun session84028. Scope: `tests/test_intelligence_lifecycle.py`; result appended next.

### Local test safety hardening

Identical RED/GREEN command:
`docker compose run --rm --no-deps -v ./backend:/repo/backend -v ./.tmp/pytest-tools:/pytest-tools -w /repo/backend -e PYTHONPATH=/pytest-tools:/repo/backend api python -m pytest --noconftest tests/test_local_db_guard.py -q -p no:cacheprovider --tb=short`.

- RED exit 1: `2 failed, 5 passed in 1.07s`; `DID NOT RAISE ... Exit` for remote Supabase-like and
  production-like hosts despite `_test` database names.
- Changed test guard and conftest to require local Docker/loopback hosts before app/fixture imports.
- GREEN exit 0: `7 passed in 0.71s`. These checks opened no DB connection. Independent review pending.

### Resumed implementation

- Initial working tree on this turn was already modified (Phase 1 work); historical "clean" statements
  above refer to the earlier recorded audit, not this turn. No existing changes were discarded.
- Docker access required sandbox approval; tests explicitly override both DB URLs, Redis, bucket and
  provider key. No production migration, deployment, push or paid provider invocation was performed.
- Found and corrected missing queue consumer: a dedicated `intelligence-worker` service consumes
  the intelligence queue with concurrency 1, pool 2, zero overflow and no paid provider key.
- Recovery now recognizes generation cancellation/rejection/regeneration event names.
- Integrated Phase 1 run exposed historical redo labels entering datasets/serving. Added filtering of
  ambiguous redo sources and withdrawn/null labels; rerun required after the running suite finishes.
- Phase 2 extends the real scanner's structured detail schema and adds a versioned profile to its
  persisted results and existing GET/SSE DTOs. Unknown facts/confidence stay null. Logo bounds are
  normalized and validated; old fields and proof policy remain compatible. Cache key is versioned.
- Current-source focused Docker run: **24 passed, 37 warnings in 34.88s**, exit 0.
  Artifact `backend/drapecam-phase1-2-focused.xml`. Includes event/cancellation/keep/download integration,
  guard tests (including historical redo), schema and real upload profile response. Vision and generation
  providers use explicit fixtures; this proves software wiring, not real visual accuracy.
- Expanded current-source run: **51 passed, 187 warnings in 46.77s**, exit 0;
  `backend/drapecam-phase1-3.xml`. Covers scanner rejection/proof regressions, tenant/category/model-space
  pgvector filtering, unknown encoder state, and 0027/0028 downgrade to0026 and upgrade without losing workspaces.
- Earlier broad run completed: **41 passed, 2 failed, 374 warnings in684.83s**, exit1;
  `backend/drapecam-phase1-integrated.xml`. Both failures are historical-redo guards loaded before their fix;
  those identical tests passed in both subsequent focused runs. Credit/outbox checks passed in that broad run.
- Phase4: **16 passed, 1 warning in6.36s**, exit0; `backend/drapecam-phase4.xml` includes reversible0029.
  Current terms/API documentation reviewed at https://metmuseum.github.io/ and
  https://www.metmuseum.org/policies/terms-and-conditions . Retired v1 search deliberately avoided;
  the connector uses the documented v1.1 paginated search. It never downloads images.
- Live free API probe exited0: two records, checkpoint offset2, historical_only=true;
  source records84227 and155897. This verifies network execution, NOT current fashion trends or training data.
  No source or observation was persisted to the application's database by the probe.
- Phase5: **19 passed, 1 warning in5.61s**, exit0; `backend/drapecam-phase5.xml`.
  Trend score is explicitly descriptive, confidence null, sample-share interval labelled as such.
  Historical/fixture/future/undated/syndicated documents cannot inflate current trends.
- User confirmed: continue using available local resources; keep missing integrations disabled.
- Independent Phase13/15/19 infrastructure is now being tested: actual per-workspace logistic SGD in
  shadow mode, explicit-feedback event→outbox→learning task, idempotent/correctable labels, test-then-train
  metrics, immutable checksummed JSON artifacts in existing object storage, serialized workspace updates,
  checkpoint reload and admin rollback. Neural inference and production model promotion remain disabled.
  No claims of validated fashion compatibility, image-model training or customer-quality improvement.
- Learning cycle: **23 passed, 17 warnings in12.25s**, exit0; `backend/drapecam-online-cycle.xml`.
  Real probabilities0.5→0.5674611156530828→0.4912180239591605; rollback restores0.5674611156530828.
  Durable JSON evidence: `docs/evidence/drapecam-ai/incremental-cycle.json`. Uses synthetic authorized
  feedback in isolated DB/storage; does not establish actual customer or fashion-quality improvement.
- Frontend installed Next guides were not bundled at the path named in AGENTS.md. Read current official
  Next16.5.3 client-component/page guides before adding UI. Typecheck exited0; 77-test run had one failure;
  the two new intelligence tests pass independently. Full concise rerun started to identify the failing case.
- Integrated styling/source/trend/learning/lifecycle/migration run: **30 passed,60 warnings in20.68s**,
  exit0; `backend/drapecam-integrated-intelligence.xml`. Prompt receives selected typed components and
  output metadata records its plan; referenced styling is rejected before credit changes.
- Personalization/learning/migration run: **32 passed,34 warnings in22.17s**, exit0;
  `backend/drapecam-personalization.xml`. Reset does not silently reconstruct cleared preferences;
  new opt-in starts a new history boundary. Learned values require five separate rated images.
- Frontend stale assertion corrected to the already truthful best-shot/correction helper copy.
  **77 passed,0 failed**, exit0; TypeScript/Next route generation exit0. Later rating UI additions require rerun.
- Full-backend attempt `backend/drapecam-all-backend.xml`: **26 passed,1 failed in52.67s**.
  `test_before_migration_0025` expected strict UNKNOWN blocking but inherited QA_ALLOW_UNVERIFIED=true
  from local .env. Tests now force false (individual override tests may still monkeypatch it).
  This was an environment-dependent assertion, not proof that full regression coverage had passed.
- Current runs: new-intelligence session78643 on drapecam_revision_test and strict full-backend
  session22581 on drapecam_intelligence_test. Do not reset either DB until its running suite exits.
  New artifacts: drapecam-final-intelligence.xml, drapecam-all-backend-strict.xml.
- Existing scheduled preference trainer now honors the new scheduled-training flag when intelligence
  is activated and keeps passing candidates in SHADOW when human approval is required. That guard
  was added after the current processes loaded source and needs a focused regression.

### Final integration and live confirmation correction

- Post-lock-fix intelligence run: **61 passed,69 warnings in46.75s**, exit0;
  `backend/drapecam-final-intelligence.xml`. Follow-up model/scheduling/source/RLS checks:
  **22 passed,17 warnings in11.88s**, exit0; `backend/drapecam-final-guards.xml`.
- Added0033 server-only RLS defaults; read-only role cannot read even the populated control row.
  Added0034 to remove operational scanner proofs from dataset views. The exporter also removes known
  private proof fields on older schemas, retaining the strict unexpected raw-key/raw-ID rejection guard.
- HNSW indexes now bind the exact encoder namespace and dimension. A dimension-only shared ANN graph
  can mix incompatible spaces internally and is not the intended design. A real local synthetic-vector
  test creates/inspects the namespace-specific graph; its first assertion was corrected for PostgreSQL casts.
- Safe validation runner passed **63 tests,68 warnings in26.52s**, then a later source pass
  **63 tests,68 warnings in28.92s**; `backend/drapecam-validation.xml` is overwritten by the latest run.
  Do not sum those overlapping results. Newer HTTP learning/confirmation changes have their own check below.
- Full backend attempt passed100 checks before dataset privacy failure; fixed as above. Remaining-file
  monolithic run later exited137 around40% with an additional unreported failure and no final XML.
  Docker OOM event query returned no matching event, so the cause of termination is not established.
  Do not claim that run passed. Reproducible bounded batch runner now emits per-test JSONL evidence and
  source fingerprints; it applies a Compose-only4GiB/2CPU test profile and never changes app resource limits.
- Synthetic workflow tests now explicitly stub only output-mask model inference in tool/state/credit/
  export helpers. QA mathematics and processing tools remain real. Dedicated mask/quality/reference
  tests keep their own setup. This avoids presenting mock-image workflow tests as segmentation benchmarks
  and reduces repeated irrelevant neural calls; production code is not mocked.
- Source independence now requires a reviewed publisher group; hostnames alone do not prove independence.
  Optional canonical product IDs deduplicate matching products across different documents/sources.
- Learning proof now submits feedback and master OFF through actual HTTP endpoints and restores the
  previous checkpoint through the admin rollback endpoint while learning remains OFF. Shadow inference
  has its own switch and current consent/label/schema checks; it does not require learning parameter updates.
- User reported live `Invalid request` on a multicolour sweater confirmation. Diagnosis:8 generated colour
  names vs backend max5. Raised scanner/confirmation limit coherently to16, retained/deduplicated colour
  names, wired both shoot flows, added readable validation feedback, capped manual must-keep/notes UI.
  Existing verified upload can be confirmed without re-upload or a new paid scan.
- Exact screenshot-palette API regression plus HTTP online cycle/privacy/reversible migrations:
  **9 passed,26 warnings in37.54s**, exit0; `backend/drapecam-confirmation-fix.xml`.
  Frontend **78 passed,0 failed**; TypeScript/Next route generation exit0.
- Running API initially still advertised5 despite mounted source16. Restarted only local `api` with
  graceful30s timeout; generation worker was not restarted. Read-only live OpenAPI probe now returns16.
  No customer confirmation, generation, credit action or production migration was executed by the agent.
- 2027-01-02 continuation: combined interrupted workflow batches2/4 now passed76 checks,477 warnings
  in367.24s, exit0 (`backend/drapecam-backend-retry-02-04.xml`). Batch3 passed76 checks,163 warnings;
  its overnight elapsed duration is not a benchmark. Local resource errors and interrupted runs are
  not counted as passes. Only one test container is now launched at a time.
- Functional mask fixture now also covers back-upload workflow, four synthetic generation-timing
  cases and the final download/export workflow. Dedicated segmentation concurrency and pixel-quality
  checks retain their actual implementations. The successful2/4 run's last download test still executed
  real local segmentation because its process imported the earlier fixture; no accuracy claim follows.
- Test traces exposed repeated lossless encoding of identical library photos. Added a single-flight,
 32MiB/four-entry encoded-byte cache keyed by current immutable photo key, plus path/size/mtime for
  bundled seed files. Metadata remains uncached; replacement keys select new bytes without restarts.
  New concurrency/freshness/resource tests and the existing cross-process update test are being run.
