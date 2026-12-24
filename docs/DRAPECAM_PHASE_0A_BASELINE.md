# Drapecam Phase 0A — verified baseline (2026-12-24)

Branch `p0a/baseline-stabilisation`, cut from `ref/newidea` at 1ce5b4a (reverified equal to `origin/ref/newidea`)
plus 3bda76e (the three approved audit docs). Nothing pushed. No backup branch, shared branch or migration touched.
All runs used isolated infrastructure: private Docker network `p0a-net` (databases `studio_test`,
`studio_migrate_test`, `studio_oldnum_test`) and compose project `p0a` (own volumes, no host ports,
`OPENAI_API_KEY=""` forced, so mock provider only). No paid provider call was made.

## Frontend (apps/web) — commit 3513162

| Check | Before | After |
|---|---|---|
| `npm run typecheck` | exit 2: 16 errors, all in stale `.next-dev/dev/types/validator.ts` (deleted routes) | exit 0 |
| `npm run lint` | 4 errors, 1 warning | 0 errors, 1 warning (`<img>` in welcome/page.tsx, unchanged) |
| `npm test` | no test script, no tests | 3/3 pass (`node --test`) |
| `npm run build` | exit 1 (same stale types) | exit 0, 16 routes |

- Root cause (environment): `tsconfig.json` includes `.next-dev/**` for `next dev`; the generated validator is not
  regenerated when routes are deleted while no dev server runs. Fix: `tsconfig.typecheck.json` (fresh `.next/types`
  only), used by `npm run typecheck` (after `next typegen`) and by production builds (`typescript.tsconfigPath`).
  Dev keeps `tsconfig.json`. `next-env.d.ts` is regenerated per distDir and is now untracked.
- Lint (application): `ShootFlow.tsx` ResultStep called `Date.now()` and read a ref during render → lazy state
  initialisers. `ProtectedImage.tsx` wrote a ref during render → written in an effect. No rule disabled.
- Test runner: Node 24 native type stripping, no new dependency (same approach as backup-1224).

## Backend

- `pytest` (isolated `studio_test`, full repo mounted so the style-library privacy tests run):
  **184 passed, 0 failed, 0 skipped**, 679 s. 797 warnings, mostly `@pytest.mark.asyncio` applied to sync tests in
  test_qa.py (cosmetic, not changed).
- Slowest: test_insufficient_credits_returns_402 71 s, test_keep_cleans_and_download_serves_clean_copy 58 s,
  test_full_shoot_flow 43 s.

## Migrations

- Chain is linear 0001→0016, single head. (File `0005_brand_model_house.py` holds revision 0006; cosmetic.)
- Empty database → `alembic upgrade head`: OK, reaches 0016.
- `alembic check` FAILS: ORM drift. `db/models.py` lacks every object from 0013 (model_references, scenarios,
  scenario_references) and 0014/0015 (job_outbox, generation_attempts, versioned_artifacts, upload_intents;
  outputs.trace_id/credit_state/claim_owner/claimed_at/heartbeat_at/lease_expires_at; shoots.trace_id/performance;
  garments.analysis_attempts/analysis_heartbeat_at). Schema-only features; owner P1 (models) with R1/R2.
- Old numbering (reproduced): b793750 shipped the phase-1 and garment-lifecycle migrations as revisions 0009/0010.
  A database built on that line is stamped `0010` and the merged chain reads it as `0010_output_attempts`, so
  `0009_dataset_v1` and `0010_output_attempts` never run and `upgrade head` fails at 0011 (view references missing
  dataset objects). Repair verified on `studio_oldnum_test`: `alembic stamp --purge 0008 && alembic upgrade head`
  → 0016; the 0014/0015 `_already_applied` guards skip the duplicate objects. `pg_dump -s` of repaired vs fresh:
  identical except column order in `outputs`. Detection rule: `alembic_version` in (0009, 0010) AND table
  `job_outbox` exists AND `outputs.image_sha256` missing. Take a backup before applying it to any real database;
  owner P1. The backup-1224 approach (rewriting 0009 to be idempotent, in 64aa340) is not adopted.

## Docker service health (compose project p0a)

db, redis, metadata-cleaner, mlflow, api: healthy. minio, worker, beat, web: running (no healthcheck defined).
migrate: exited 0. `GET /healthz` → `{"ok":true,"ai":"mock"}`. web `/` → 200.

## Mock-provider shoot + credit accounting (live api + celery worker)

signup → upload → worker analysis (1.6 s) → shoot of 2 → idempotent replay (same id, no second hold) →
done in 32.4 s → keep 1 → finalize. Balance 20 → 18 (hold) → 19 (one capture). Ledger: grant 20, hold −2,
capture −1, release +1 (converted), release +1 (finalised). `workspace_balances` 19 = `SUM(credit_ledger)` 19.
provider_calls: 2 × mock.

Findings, not fixed here:
- `outputs.credit_state` stays `held` after keep and after finalize (both rows): 0014 column is never written on
  HEAD — misleading data until R1.
- Failed outputs' credits stay held until finalize or the 7-day `maintenance.auto_finalize` (no per-output refund;
  bf712b4 on backup addresses this) — R1.
- `keep` accepts `needs_review` outputs: a QA-flagged image can be charged. Conflicts with "mandatory FAIL/UNKNOWN
  blocks acceptance"; to be changed with QAVerdict (Phase 0C/1).
- The mock shoot of 2 images takes 32 s end to end; not a provider-latency measurement.

## API compatibility

38 OpenAPI paths on HEAD. Versus backup-1224 routers, HEAD lacks only `GET /models/genders`, `GET /scenarios`,
`GET /scenarios/{slug}/options`, `POST /generate/photoshoot` (reverted scenario feature; not recovered).
