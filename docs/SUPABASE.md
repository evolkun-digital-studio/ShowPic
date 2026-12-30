# Deployed database: Supabase

The deployed environment uses Supabase as a plain Postgres host: no Supabase Auth, Storage, Realtime or Data API.
The main local Docker app is now connected to Supabase. Isolated pytest databases stay on Docker Postgres.
Redis and object storage remain local.

**Local connection enabled (2026-12-30):** API, Celery worker and Beat now share the Supabase session pooler on port
5432. [Connection checks and rollback](SUPABASE_CONNECTION.md). The existing local database is preserved; its
customer rows were not migrated. Admin sign-in still uses `http://localhost:3000/admin/login`.
AI is explicitly in mock mode, and automatic migrations/seed are skipped for the existing remote database.

**Status (2026-12-29): NO-GO pending final acceptance evidence; not deployed.** See
[the integration investigation](SUPABASE_INTEGRATION_REPORT.md). A `503 PGRST002` response does **not** prove that the
Data API is disabled. The project is migrated to 0022 and seeded. It also holds test
accounts (`validate-*@example.com`) from the validation runs; remove them or recreate the project before launch.

## Which connection each process uses

Everything uses **session mode** for now. Do not put the API on port 6543 (see "Transaction mode" below).

| Process | Variable | Connection |
|---|---|---|
| API | `DATABASE_URL` (asyncpg) and `SYNC_DATABASE_URL` (psycopg) | shared pooler, session mode, port **5432** |
| Celery worker | `SYNC_DATABASE_URL` | shared pooler, session mode, port **5432** |
| Celery beat | the same variables | opens no database connection: it only publishes to Redis |
| `alembic`, seed, `pg_dump` | `SYNC_DATABASE_URL`, set for that job only | direct `db.[REF].supabase.co:5432` where the machine has IPv6 (or the IPv4 add-on), otherwise session mode |

```bash
DATABASE_URL=postgresql+asyncpg://postgres.[REF]:[PASSWORD]@[POOLER-HOST]:5432/postgres?ssl=require
SYNC_DATABASE_URL=postgresql+psycopg://postgres.[REF]:[PASSWORD]@[POOLER-HOST]:5432/postgres?sslmode=require
```

Copy the host from the project's Connect dialog and percent-encode special characters in the password. Set these in the
hosting platform's secret store. The local Compose stack reads `DOCKER_DATABASE_URL` and
`DOCKER_SYNC_DATABASE_URL` overrides, generated into gitignored `.env` by `deploy/supabase/connect_local.py` from
the canonical `DATABASE_URL` in `.env.supabase.local`. Without overrides, Compose keeps its original local URLs.
`DB_STATEMENT_CACHE_SIZE` can stay at its default in session mode.

## Connection budget

The current local app has one serving API process (async cap 1 + sync cap 1), one threaded worker process (sync
cap 1), and Beat (no database work): **3 steady-state clients**, or **9** including two overlapping generations
and three operational clients. All overflow limits are zero. The larger topology examples below are deployment
planning scenarios, not the currently enabled profile. No dashboard pool settings were changed.

Measured on the project (2026-12-29): `max_connections` 60, 3 of them reserved for superusers, so 57 usable. Supabase's
own services held 5-7. In session mode every app connection holds one Postgres connection until it closes, and the
pooler refuses clients above its **Pool Size** (it refused the 16th: the setting is 15).

| Process | Settings | Most connections |
|---|---|---|
| API, 1 container = 2 processes | `DB_POOL_SIZE=3 DB_MAX_OVERFLOW=1 DB_SYNC_POOL_SIZE=2 DB_SYNC_MAX_OVERFLOW=0` | 2 x (4 + 2) = 12 |
| Worker, 1 process | `DB_SYNC_POOL_SIZE=3 DB_SYNC_MAX_OVERFLOW=2` | 5 |
| Beat | none, it only publishes to Redis | 0 |
| **Steady state** | | **17** |
| Old and new processes together during a rolling deploy | | 34 |
| Migration job + administration | 1 + 2 | 3 |
| **Worst case** | | **37** |

**Pool Size 40 is a conditional capacity proposal, not a validated dashboard configuration.** No dashboard settings
were changed. The 37-connection scenario fits under the observed 57 usable slots only while other services, other
roles, other poolers and direct connections stay within the remaining budget. Supavisor pool size is per role and
database; it is not a project-wide connection ceiling. A second pooler or role can allocate another pool.

For the historically observed pool limit of **15**, use these explicit limits when rolling deploys must fit:

| Process | Settings per process | Maximum |
|---|---|---|
| API, one container with two processes | `DB_POOL_SIZE=1 DB_MAX_OVERFLOW=0 DB_SYNC_POOL_SIZE=1 DB_SYNC_MAX_OVERFLOW=0` | 4 |
| Worker, one process using threads | `DB_SYNC_POOL_SIZE=1 DB_SYNC_MAX_OVERFLOW=0` | 1 |
| Beat | publishes only; no task execution | 0 |
| Steady / two overlapping generations | | 5 / 10 |
| Migration + administration | 1 + 2 | 3 |
| Worst case including the overlap | | **13**, with 2 pool slots spare |

This is a capacity-safe budget for the stated topology, **not a throughput certification**. Increasing replicas,
prefork worker processes, autoscaling or the rollout surge requires recalculation. Do not leave overflow at its
development defaults. With two API processes and one worker, the current development defaults can open
`2 * ((10+10)+(10+20)) + (10+20) = 130` connections, or 263 including a full rolling overlap and 3 operational slots.
The previously suggested temporary 13-connection steady-state profile needs 29 including overlap and operations;
it does not fit a pool of 15.

- **The worker pool does not need to match its image threads.** Threads borrow a connection for short reads and writes
  only (`pipeline.release_connection`), so the pool is what bounds database concurrency. 32 preparations at once
  finished on 4 connections. Before that change each thread held one and asked for a second, and 28 of 32 failed on 10.
- **Never open a second session while holding one**, and never hold one during storage, image or provider work.
- **Idle sessions after a shutdown are normal.** The pooler keeps server connections warm for a while and reuses them:
  with 14 left over, a new client could still open all 15.
- **Keep the app near the database.** Each query costs a round trip (about 55 ms from outside `ap-south-1`).

## First deploy

1. Create the project, with "Automatically expose new tables" off. **Turn the Data API off** in the project's API
   settings before loading anything.
2. Over the migration connection (a plain `postgresql://` URL, without `+psycopg`), run the bootstrap. It installs pgvector
   in schema `extensions` and removes the Data API roles' access to `public`:
   `psql "$SESSION_URL" -f deploy/supabase/bootstrap.sql`
3. With the migration job's `SYNC_DATABASE_URL`: `alembic upgrade head && python -m app.scripts.seed`
4. `psql "$SESSION_URL" -f deploy/supabase/verify.sql`; every expected value is printed next to its check.
5. Probe from outside with the anon key. Any row of data is a failure:
   `curl -i "https://[REF].supabase.co/rest/v1/users?select=*&limit=1" -H "apikey: $ANON_KEY"`
   Repeat for `workspaces`, `garments` and `credit_ledger`.
6. Start the API, worker and beat with an empty `OPENAI_API_KEY` (mock images) and run `deploy/supabase/validate.py`.

## Data: start clean

Local data is not migrated. Its rows point at images in the local MinIO, which is not moving, so migrated garments and
outputs would have no images. The local accounts and ledger are development data. Migrations and the seed script create
everything a new environment needs; create the administrator with `app.scripts.create_admin`.

## Transaction mode (port 6543): not yet

asyncpg names the statements it prepares from a counter that restarts in every process (`__asyncpg_stmt_1__`, ...).
`DB_STATEMENT_CACHE_SIZE=0` does not stop that, because SQLAlchemy calls `prepare()` explicitly. In transaction mode
processes share Postgres connections, so one process can execute a statement another prepared under the same name: errors
and, worse, **wrong rows**. In session mode a connection has one owner, so this cannot happen. Moving to 6543 needs
`"prepared_statement_name_func": lambda: ""` in the async engine's `connect_args`, then `validate.py correct` at 640/640.

## Rollback

Point `DATABASE_URL` and `SYNC_DATABASE_URL` back at the previous Postgres. The other settings on this page also work on
a direct connection, so nothing else has to change. Data written to Supabase in the meantime is not copied back.
