# Deploying administration and security

**State on 2 January 2027:** Supabase is at 0038 (the blog updates were applied on their own). 0039 and the new code are
not deployed. Order matters: back up, settings, migrate,
deploy, super admin. Old code runs on the new schema; new code does not run on the old one.

## What people will notice

- **Everyone logs in once more.** Old tokens have no session behind them.
- **Administrators set up an authenticator app at their next login.** Ask them to have one ready.
- **`SITE_ADMIN_USER_IDS` no longer opens the admin panel.** Anyone who relied on it needs the role in the database:
  `create_admin` with `ADMIN_PROMOTE_EXISTING=1`, or an invitation.
- Existing administrators stay administrators with the default permissions. They cannot adjust credits or export lists,
  or manage administrators, until a super admin allows it.

## 1. Settings

| Variable | Needed | Value |
|---|---|---|
| `JWT_SECRET` | yes, 32 bytes or more | `python -c "import secrets; print(secrets.token_urlsafe(48))"` |
| `TWO_FACTOR_KEYS` | yes outside local/test | `python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"`. Keep a copy elsewhere |
| `ENVIRONMENT` | yes | `production`. The API then refuses to start with unsafe values of the two above |
| `TWO_FACTOR_ENABLED` | yes | `true`, or leave it out. Currently `false` on the local site; production refuses that |
| `WEB_BASE_URL` | yes | The public `https://` address. Cookies are only marked Secure with https |
| `TRUSTED_PROXY_HOPS` | recommended | Number of own proxies in front of the API: 1 for the web app alone, 2 with a load balancer before it. 0 switches limits per address off |
| `SMTP_*` | recommended | Without it there is no security mail, and invitation links are shown instead of sent |
| `GOOGLE_CLIENT_ID`, `GOOGLE_CLIENT_SECRET` | optional | |
| `ACCESS_TOKEN_MINUTES` | optional | 15 |

API and worker need the same values. New Python packages: `pyotp`, `segno`, `cryptography`; rebuild the backend image.
The worker and beat must run: they send mail, record hit limits and clean up.

## 2. Back up and check

```bash
pg_dump "$DIRECT_DATABASE_URL" --format=custom --file=before-0039.dump
```

```sql
SELECT version_num FROM alembic_version;   -- Supabase: 0038 since 2 January 2027
SELECT lower(trim(email)), count(*) FROM users GROUP BY 1 HAVING count(*) > 1;   -- must return nothing
```

On the last read-only check Supabase had no such duplicates. A database that
already has the authentication-page or subscription tables is fine: 0035 and 0036 notice them and move on.

## 3. Migrate

```bash
docker compose build migrate api worker beat web
docker compose run --rm --no-deps migrate alembic upgrade head   # on Supabase only 0039 is left
docker compose run --rm --no-deps migrate alembic current        # 0039 (head)
```

On Supabase use the session connection (port 5432), see [SUPABASE.md](SUPABASE.md). Migration 0039 takes a short lock on
`users`. Try the whole sequence on a copy or a separate Supabase project first.

## 4. Deploy

```bash
docker compose up -d --no-deps api worker beat web
```

## 5. The first super admin

Only on the server. Nobody is promoted automatically.

```bash
docker compose exec api python -m app.scripts.super_admin list
docker compose exec api python -m app.scripts.super_admin promote person@example.com
```

It asks for the address again and writes to the audit log. Needs an existing account
([create_admin](../README.md#admin-cms-homepage-images-and-blog)). **Have two super admins**, so one lost phone is no emergency.

That person opens `/admin/login`, enters the password, scans the QR code, enters a code and stores the recovery codes.

## 6. Invite administrators

Administrators → Invite administrator. The link works once, for 48 hours. They choose a password (or confirm the one
they have), log in and set up the authenticator. Then adjust their permissions.

## 7. Check

- [ ] `/healthz` answers and the API log has no `unsafe configuration`
- [ ] A customer can log in, reload the next day, and make an image
- [ ] An administrator login asks for a code; the super admin sees Administrators and Security settings, others do not
- [ ] Removing a permission closes that page for the other person within a minute, and the API refuses at once
- [ ] Suspending a test account logs it out; reactivating lets it back in
- [ ] The audit log shows these steps
- [ ] With SMTP: the test account received the mail
- [ ] With a proxy: Sessions shows real addresses, not the proxy's

## Going back

1. Deploy the previous version. **It works on the new schema**, so leave the database as it is. Two things to know:
   it does not recognise `super_admin` (set those accounts to `admin` first) and **it does not enforce suspensions,
   blocks, the blacklist or 2FA**.
2. Only if the tables have to go: `alembic downgrade 0038`. This deletes sessions, 2FA setups, restrictions, the blacklist and
   events for good. Accounts, credits, images and the audit log stay.
3. Restoring the dump loses everything since the backup. Last resort.
