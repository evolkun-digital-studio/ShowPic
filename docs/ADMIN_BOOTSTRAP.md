# Drapecam administrator bootstrap

## Current local application — 2026-12-30

**Login: [http://localhost:3000/admin/login](http://localhost:3000/admin/login)**

**Studio login: [http://localhost:3000/login](http://localhost:3000/login)**. The same existing account now owns an
`Evolkun` brand workspace. The configured 20 starting credits were granted once through the existing credit
ledger. Repeated workspace setup grants nothing extra. Normal studio login and admin login both returned HTTP
200, with the original password and site-admin role preserved. The account must sign in rather than register
again; duplicate-email protection remains enforced. [Workspace verification](evidence/workspace-bootstrap-2026-12-30/verification.json).

The normal application now connects to **Supabase**. Its existing Supabase account has the highest application
role, `admin`. Following explicit approval, the Supabase password was synchronized with the saved
`ADMIN_INITIAL_PASSWORD` using the existing bcrypt mechanism. No plaintext password or authentication token was
printed or saved in the report. The earlier local database account and its data remain intact.

**Backend password login, web session login and the authenticated dashboard all returned HTTP 200.** Use the
password currently saved in that file. Exactly one matching account exists. Profile, memberships, workspace,
credits and generation history were not migrated or merged between databases. The app now reads the Supabase
dataset. [Current Supabase connection and sign-in verification](evidence/supabase-connect-2026-12-30/verification.json).
The [earlier local password-reset check](evidence/admin-bootstrap-2026-12-30/password-reset.json) is retained as history.

The separate preview at port 3001 is stopped. Use the main app at port 3000. The historical validation below
describes the original Supabase bootstrap, before connecting the main app.

## Original Supabase validation — 2026-12-29 — PASS

Validated on 2026-12-29 against the configured Supabase PostgreSQL session pooler on **port 5432**.

**Historical preview URL (currently stopped): http://localhost:3001/admin/login**

This was a local Supabase-backed preview in `drapecam-admin-api` and `drapecam-admin-web`.
The existing app at port 3000 still uses its original local database. No production deployment or main-stack
database configuration was changed. The preview is published on loopback only.

## Account and architecture

| Request | Result |
|---|---|
| Name | `Evolkun Admin` stored on the new application User |
| Email | Requested email stored once, normalized to lowercase |
| Super Admin | **`site_role="admin"`**, the existing highest application administrator role |
| Active | Login succeeds; the existing schema has no separate active/status flag |
| Email verified | **Unsupported; no verification flag stored**, as approved during implementation |
| Change password on first login | **Unsupported; no such field or flow exists**, as approved during implementation |
| Password | Read from `ADMIN_INITIAL_PASSWORD` in gitignored `.env.supabase.local`; stored using existing bcrypt hashing |

The audit preceded edits: `User.site_role` is constrained to `user` or `admin` by migration 0018. Workspace
membership is a separate `Member` row with `owner`/`admin`/`member` roles. Site administrators use the dedicated
`/v1/admin/auth/login` endpoint and `kind=admin` JWTs; backend `current_admin` reloads the User and checks its current
site role on every protected request. A workspace owner token does not grant site administration, and an admin
JWT does not authorize customer workspace routes.

The account did not previously exist. It was created as an admin-only User, following the existing admin creation
mechanism, with no customer workspace or signup credits. There is no new RBAC system, database migration,
PostgreSQL role, GRANT, or Supabase Auth account. PostgreSQL role metadata remained unchanged.

## Validation results

| Check | Result |
|---|---|
| Bootstrap and existing admin authentication regressions | **12 passed, 0 failed, 0 skipped** |
| Admin login with the configured initial password | **PASS** |
| JWT authentication, expiry/kind claims and database role resolution | **PASS** |
| Tampered JWT rejection | **PASS — HTTP 401** |
| Valid customer JWT and validly signed admin-kind JWT for a normal User | **PASS — HTTP 403** |
| Backend enforcement on every existing non-login admin operation | **PASS — all 26 operations use the database admin guard; normal-user requests denied** |
| Anonymous/normal-user dashboard access | **PASS — redirect to admin login, HTTP 307** |
| Admin dashboard, HTTP-only SameSite=Strict session cookie, backend proxy | **PASS — authenticated HTTP 200** |
| Repeated bootstrap | **PASS — one account; identical stored account/password fingerprint** |
| Existing users, workspaces, memberships, credits and generation history | **PASS — full-row fingerprints unchanged in all 25 public tables excluding only the requested new User** |
| API service restart | **PASS — fresh login and dashboard access succeed; account and password fingerprint unchanged** |
| Credentials and token logging | No plaintext passwords, password hashes, signing keys or authentication tokens were printed or saved in reports |

The normal-user authorization regression exercises every registered admin method, including mutations, without
executing those mutations. Live Supabase checks exercise supported read operations and JWT authorization; existing
content and library images were not edited to test permissions. Database snapshots include a separate PostgreSQL
role fingerprint in addition to the 25 public-table fingerprints.

Evidence: [test report](evidence/admin-bootstrap-2026-12-29/tests.xml),
[first creation](evidence/admin-bootstrap-2026-12-29/first.json),
[repeat](evidence/admin-bootstrap-2026-12-29/repeat.json),
[post-restart HTTP checks](evidence/admin-bootstrap-2026-12-29/after-restart-http.json),
[post-restart data checks](evidence/admin-bootstrap-2026-12-29/after-restart-data.json), and
[backend operation inventory](evidence/admin-bootstrap-2026-12-29/admin-operations.json).
Snapshots contain counts and fingerprints, not user rows or credentials.

## Available administration features

| Capability | Existing support / verification |
|---|---|
| Model/style library management | Site-admin Style Library and schema endpoints return HTTP 200 |
| Blog/content management | Admin blogs endpoint and dashboard proxy return HTTP 200 |
| Homepage imagery management | Admin hero endpoint returns HTTP 200 |
| Dataset administration | Admin export listing returns HTTP 200; export jobs were not run |
| User management, workspace management, global credit management | No corresponding global site-admin interface exists |
| Global generation history, generation monitoring and usage analytics | No corresponding global site-admin interface exists; workspace metrics remain workspace-scoped |
| System configuration | No general configuration interface exists; existing content controls are available |

No additional management features or cross-workspace overrides were introduced.

## Repeat the bootstrap

From the repository root in PowerShell:

```powershell
docker run --rm -e PYTHONPATH=/app `
  -v "${PWD}/.env.supabase.local:/run/secrets/supabase.env:ro" `
  -v "${PWD}/backend/app:/app/app:ro" `
  -v "${PWD}/deploy/supabase:/admin:ro" `
  fashion-studio-worker python /admin/bootstrap_admin.py `
  --env-file /run/secrets/supabase.env `
  --email info.evolkun@gmail.com --name 'Evolkun Admin' --promote-existing
```

The wrapper reads only the secret file's `ADMIN_INITIAL_PASSWORD`; no password is passed as an argument. It derives
both SQLAlchemy URLs from the canonical `DATABASE_URL`, requires a Supabase pooler host on port 5432, requires TLS,
and bounds its connection pool. The separate `SESSION_URL` entry failed authentication during the audit, so it is
not used and was not edited.

Creation, promotion and reruns execute in one transaction with an email-scoped advisory transaction lock.
Concurrent bootstraps cannot create two accounts; ambiguous pre-existing case variants are refused. Existing
names, passwords, memberships, workspaces and credits are preserved. This Supabase wrapper never requests a
password reset. The generic `app.scripts.create_admin` entry point keeps the explicit operator-only
`ADMIN_RESET_EXISTING_PASSWORD=1` option, tested separately; it was **not used** for this account.

## Local preview

The API uses the existing authentication and authorization modules, a private generated signing key retained
inside its container across restarts, and the mock AI provider. No workers, generation calls, paid AI requests,
Supabase database reset or production deployment were used to create or validate this account. Regression fixtures
ran only against a newly created disposable local test database.

The existing frontend dependency volume contains Next.js 15.5.29 while the checkout pins 16.5.3 and uses `proxy.ts`.
The preview copies the frontend into its own container and runs `npm ci` from the existing lockfile there, providing
Next.js 16.5.3. Repository frontend files, dependency volumes, package manifests and lockfiles were not changed.
Next.js documents the [16.x proxy convention](https://nextjs.org/docs/app/api-reference/file-conventions/proxy)
and the [15.x middleware convention](https://nextjs.org/docs/15/app/api-reference/file-conventions/middleware).

Restart the local preview API with `docker restart drapecam-admin-api`. To stop the preview later:
`docker stop drapecam-admin-api drapecam-admin-web`. Removing these preview containers does not delete the
Supabase account. The existing Redis/MinIO test services on Docker network `fsreh` must be available for the preview.

## Files changed for this task

- `backend/app/scripts/create_admin.py`: safe promotion, existing-password preservation, name support, serialized idempotence.
- `backend/tests/test_admin_bootstrap.py`: identity, concurrency, rollback, password and backend authorization regressions.
- `deploy/supabase/bootstrap_admin.py`: credential-safe, port-5432 Supabase bootstrap wrapper.
- `deploy/supabase/validate_admin.py`: data fingerprints, login/JWT/dashboard and preservation checks.
- `deploy/supabase/admin_preview_api.py`: isolated local API using the existing authentication system.
- `deploy/supabase/admin_preview_web.mjs`: isolated copy of the existing frontend for Supabase-backed login validation.
- `docs/ADMIN_BOOTSTRAP.md` and `docs/evidence/admin-bootstrap-2026-12-29/`: report and credential-free evidence.

Existing unrelated changes, including frontend configuration and model library data/images, were preserved.
Environment files remain gitignored and were not committed. No commit or production deployment was performed.
