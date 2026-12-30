# Main application Supabase connection — PASS

Enabled on **2026-12-30** for the local application at `http://localhost:3000`.
Admin login remains **http://localhost:3000/admin/login** using the saved initial password.

| Check | Result |
|---|---|
| API database | Supabase session pooler, port 5432; async health and sync SQL queries pass |
| Worker database | Same Supabase database; SQL query passes and Celery responds to ping |
| Beat configuration | Same Supabase connection and new broker namespace |
| App health | HTTP 200 |
| Admin sign-in and dashboard | HTTP 200 through the normal web application |
| Schema | Existing revision 0022; no migration or seed executed |
| Credit integrity | Zero materialized-balance / ledger drift |
| Existing Supabase images | All 191 referenced objects available in the app's local object store |
| Local database | Retained unchanged; before/after counts, credit totals and admin fingerprint match |
| Paid AI | Explicitly disabled; application reports mock provider |

Evidence: [preflight](evidence/supabase-connect-2026-12-30/preflight.json),
[runtime checks](evidence/supabase-connect-2026-12-30/verification.json),
[storage copy](evidence/supabase-connect-2026-12-30/storage.json),
[local before](evidence/supabase-connect-2026-12-30/local-before.json),
[local after](evidence/supabase-connect-2026-12-30/local-after.json).

## Configuration

`deploy/supabase/connect_local.py` validates the canonical `DATABASE_URL` from gitignored `.env.supabase.local`,
normalizes asyncpg/psycopg driver URLs with TLS, and writes `DOCKER_*` settings to gitignored `.env`. The normal
Compose file now honors those settings. API, worker and Beat were recreated together with `--no-deps`; the
frontend, local Postgres, Redis, MinIO and their volumes were not recreated or removed.

The current profile uses one API process with one async and one sync connection, one worker process with one
sync connection, zero overflow and no Beat database work. This budgets 3 steady-state clients and 9 with a full
rolling overlap plus three operational clients, below the previously observed 15-client admission limit.
No Supabase dashboard settings were changed; throughput under high concurrency is not certified by these checks.

Redis cache/events use database **8** and the task broker uses database **9**. Both were empty before the switch.
Old local queues in databases 0/1 were preserved, not flushed or consumed against the wrong database.
The remote outbox had no unpublished jobs and no pending/generating outputs at preflight.

`DOCKER_SKIP_DB_BOOTSTRAP=1` also makes future Compose startup skip automatic migration and seed for the existing
database. `DOCKER_OPENAI_API_KEY` is explicitly empty, overriding the underlying local AI key without deleting it.
No generation or paid AI requests were made.

## Accounts and files

Supabase already held the admin account with an older password. With explicit approval, only that account's
password was synchronized from `ADMIN_INITIAL_PASSWORD`, preserving its profile and role. No duplicate account,
workspace or credit grant was created. Passwords and tokens were not printed.

Supabase's earlier validation images lived in a separate local rehearsal MinIO bucket. The 191 referenced keys
were copied into the main app's existing bucket without overwriting any existing key. No referenced objects were
missing; source objects were retained. Storage is still local MinIO, not Supabase Storage.

**Local customer database rows were not migrated.** The UI now reads Supabase's existing users and records. Local
accounts, credits and generation history remain in the local database for a separate migration or rollback.
This is a local connection change, not a production deployment or a production-readiness approval. The earlier
[integration acceptance gaps](SUPABASE_INTEGRATION_REPORT.md) remain separate.

## Reapply and roll back

To rederive the local profile after changing the Supabase connection secret, run from PowerShell:

```powershell
docker run --rm -v "${PWD}:/workspace" fashion-studio-worker `
  python /workspace/deploy/supabase/connect_local.py --workspace /workspace
docker compose up -d --no-deps --force-recreate api worker beat
```

This configuration helper does not change administrator passwords. The previous app environment is preserved in
gitignored `backups/supabase-connect-2026-12-30/.env.before`. To return the app to its previous local configuration:

```powershell
docker compose stop api worker beat
Copy-Item -LiteralPath backups/supabase-connect-2026-12-30/.env.before -Destination .env
docker compose up -d --no-deps --force-recreate api worker beat
```

Rollback restores the previous AI and queue settings too. New Supabase writes are not copied back to local
Postgres. No database or storage volume is deleted by either command sequence.
