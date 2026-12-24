# Handoff P2 → P1: ORM mappings needed by R1 / R2 (and later R3, R6)

From: Navneet (P2). To: RU (P1). Date: 2026-12-24. Owner of every change below: P1 (`backend/app/db/models.py`,
`backend/alembic/versions/*`). P2 does not edit these files.

## Why

Migrations 0014/0015 (already released) created the reliability schema, but `db/models.py` maps none of it.
`alembic check` on an empty DB upgraded to 0016 currently reports these objects as "to be removed".
Until they are mapped, P2 code uses raw SQL on them (`app/modules/credits/output_credits.py`, R2 outbox and
leases). After P1 maps them, P2 swaps the raw SQL to ORM attributes, with no behaviour change. The tests stay as they are.

## 1. Map exactly what the database already has (no new migration)

The mapping must match migration 0014/0015/0016, not the older ORM on `backup/ref-newidea-20261224` (it differs on
server defaults). Types, nullability and names below come from the migrations.

### outputs (add columns to `Output`)
- `trace_id` UUID NOT NULL, server_default `gen_random_uuid()` (0016). Python default may also be `uuid.uuid4`.
- `credit_state` VARCHAR(20) NOT NULL, server_default `'held'`. Values: `held | released | captured`.
- `claim_owner` UUID NULL
- `claimed_at` TIMESTAMPTZ NULL
- `heartbeat_at` TIMESTAMPTZ NULL
- `lease_expires_at` TIMESTAMPTZ NULL

### shoots (add to `Shoot`)
- `trace_id` UUID NOT NULL, server_default `gen_random_uuid()` (0016)
- `performance` JSONB NOT NULL, server_default `'{}'`

### garments (add to `Apparel`; table name is `garments`)
- `analysis_attempts` INTEGER NOT NULL, server_default `0`
- `analysis_heartbeat_at` TIMESTAMPTZ NULL
- index `ix_garments_analysing` on (`analysis_heartbeat_at`) WHERE `status = 'analysing'` (partial; declare with
  `postgresql_where`)

### job_outbox (new class `JobOutbox`, needed by R2)
- `id` UUID PK; `workspace_id` UUID NULL FK workspaces.id ON DELETE CASCADE
- `job_type` VARCHAR(100) NOT NULL; `queue` VARCHAR(50) NOT NULL
- `payload` JSONB NOT NULL server_default `'{}'`
- `logical_key` VARCHAR(300) NOT NULL, UNIQUE `uq_job_outbox_logical_key`
- `created_at`, `available_at` TIMESTAMPTZ NOT NULL server_default now()
- `published_at`, `locked_at` TIMESTAMPTZ NULL; `lock_owner` UUID NULL; `last_error` TEXT NULL
- `attempt_count` INTEGER NOT NULL server_default `0`
- index `ix_job_outbox_ready` (`published_at`, `available_at`)

### generation_attempts (new class `GenerationAttempt`, needed by R2 lineage / R3 telemetry)
Columns exactly as in 0014 lines 71–104. Constraints: UNIQUE `uq_generation_attempt_number` (`output_id`,
`attempt_number`). Indexes: `ix_generation_attempts_trace` (`trace_id`), `ix_generation_attempts_shoot_output`
(`shoot_id`, `output_id`), `ix_generation_attempts_started` (`started_at`). FKs: `workspace_id` CASCADE,
`garment_id` SET NULL, `shoot_id` CASCADE, `output_id` CASCADE.

### versioned_artifacts (R6) and upload_intents (R3)
Exactly as 0014 lines 53–69 and 127–136 (UNIQUE `uq_versioned_artifact` over 8 columns, index
`ix_artifacts_entity_kind`; `upload_intents.object_key` VARCHAR(500) PK).

### Relationships
P2 needs no ORM `relationship()` for R1/R2. FKs are enough. Please don't add back-populates on `Output` or `Shoot`,
because they change what loads lazily in hot paths.

### 0013 tables (model_references, scenarios, scenario_references)
These are not needed by P2. They belong to the reverted scenario feature. P1 decides whether to map them or exclude them from autogenerate via `include_object`,
as part of the library work. The tables stay in the database either way (preserve-until-dependency-analysis rule).

**Acceptance:** `alembic upgrade head` on an empty DB, then `alembic check` reports no operation for any
0014/0015/0016 object. The full backend suite stays green: 184 at the 0A baseline, plus the 7 new
`test_credit_state.py` tests.

## 2. Requests for a NEW migration (0017+, P1 decides)

These are optional hardening steps. Nothing in R1/R2 depends on them, and the code is correct without them.
1. `CHECK (credit_state IN ('held','released','captured'))` on outputs. Verify existing data first:
   `SELECT credit_state, count(*) FROM outputs GROUP BY 1`.
2. Partial index for the lease sweeper: `outputs (lease_expires_at) WHERE status = 'generating'`.
3. Partial index for the dispatcher: `job_outbox (available_at) WHERE published_at IS NULL`. This replaces the scan
   of `ix_job_outbox_ready`.
4. Backfill check for live databases: outputs on unfinalised shoots that are `failed` and still `held`. Before R1,
   those credits were only returned at finalise. 0014's backfill marked them `released` without a ledger row. Run
   the reconciliation query below before and after deploying R1.

```sql
-- shoots where ledger hold != credits_per_image * held outputs
SELECT s.id, s.finalized_at,
       COALESCE(-SUM(l.amount) FILTER (WHERE l.type='hold'),0) - COALESCE(SUM(l.amount) FILTER (WHERE l.type='release'),0) AS ledger_hold,
       (s.preset_snapshot->>'credits_per_image')::int * (SELECT count(*) FROM outputs o WHERE o.shoot_id=s.id AND o.credit_state='held') AS expected
FROM shoots s LEFT JOIN credit_ledger l ON l.ref_type='shoot' AND l.ref_id=s.id
GROUP BY s.id HAVING COALESCE(-SUM(l.amount) FILTER (WHERE l.type='hold'),0) - COALESCE(SUM(l.amount) FILTER (WHERE l.type='release'),0)
   <> (s.preset_snapshot->>'credits_per_image')::int * (SELECT count(*) FROM outputs o WHERE o.shoot_id=s.id AND o.credit_state='held');
```

## 3. Database safety (from the team lead)

Do not run `alembic stamp --purge` on any real database. The old-numbering repair in
`docs/DRAPECAM_PHASE_0A_BASELINE.md` was verified on a throwaway database only. P1 must check the real schema,
migration history, backups and data integrity before approving any repair.

## 4. Integration order

1. P1 maps §1 on a P1 branch and verifies the acceptance criteria above.
2. P2 rebases R1/R2 onto it and replaces raw SQL with ORM attributes in `output_credits.py`, `workers/outbox.py`
   and the lease functions in `workers/pipeline.py`. P2 reruns `test_credit_state.py`, `test_outbox_leases.py`,
   the full suite, and the e2e mock shoot.
