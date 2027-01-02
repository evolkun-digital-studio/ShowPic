# Database: accounts, administration and security

Migration `0039_admin_security`. It only adds. Requires 0035–0038, which were renumbered when two branches were combined
([deployment guide](DRAPECAM_ADMIN_DEPLOYMENT_GUIDE.md)).

```mermaid
erDiagram
  users ||--o{ user_sessions : has
  users ||--o{ login_challenges : "is logging in"
  users ||--o{ login_events : history
  users ||--o| user_two_factor : has
  users ||--o{ two_factor_recovery_codes : has
  users ||--o{ admin_permission_overrides : "differs from role"
  users ||--o{ account_restrictions : history
  users |o--o{ security_events : concerns
  users |o--o{ email_blacklist : "may concern"
  users |o--o{ admin_invitations : sent
  users ||--o{ user_identities : "Google"
  users ||--o{ members : "belongs to workspace"
  users {
    uuid id PK
    string email "unique on lower(email)"
    string site_role "user, admin, super_admin"
    string account_status "active, restricted, suspended, blocked"
    timestamptz status_expires_at
    jsonb restricted_features
    timestamptz email_verified_at
    timestamptz last_login_at
    timestamptz last_active_at
    int permissions_revision
  }
  user_sessions {
    uuid id PK
    string kind "user, admin"
    timestamptz expires_at
    timestamptz mfa_at
    timestamptz recent_auth_at
    string refresh_hash
    timestamptz revoked_at
  }
  admin_permission_overrides {
    uuid user_id PK
    string permission PK
    bool allowed
  }
  user_two_factor {
    uuid user_id PK
    string secret "encrypted"
    int last_step "replay protection"
  }
  security_events {
    string type
    string severity
    string dedup_key "unique"
    int occurrences
    string status
  }
  audit_log {
    uuid actor_id "no foreign key: outlives accounts"
    string action
    jsonb before
    jsonb after
    string reason
    string request_id
  }
```

Without lines because they belong to nobody: `security_settings` (one row) and `security_notifications` (outgoing mail).

## Rules the database enforces

- One account per email, whatever its case: unique index `uq_users_email_normalized`.
- Roles, statuses and session kinds: CHECK constraints.
- `audit_log` refuses UPDATE, DELETE and TRUNCATE. Approved removal needs `SET LOCAL app.audit_retention = 'approved'` in
  the same transaction, and then only DELETE works. Whoever owns the database can drop the trigger.
- Row level security is on for every table here, `users`, `user_identities` and `audit_log`, with no policy. Nobody gets in
  through Supabase's Data API. The application connects as the owner and is not affected.

## What the migration does to existing data

- Every account becomes `active`. Nobody's role changes and nobody becomes super admin.
- It stops before changing anything if two accounts share an address when case is ignored.
- All times are `timestamptz` (UTC); the browser shows local time.

Downgrading drops sessions, 2FA, restrictions, the blacklist and events; super admins become administrators. Accounts,
workspaces, credits and the audit log stay.

## What is removed by itself

| Data | After |
|---|---|
| Login challenges | 1 day after they end |
| Address and browser of a session | 30 days after it ended |
| Sessions | 90 days after they ended |
| Login history | 180 days |
| Sent or failed mail | 30 days (the text is emptied once sent) |
| Audit log, security events, restriction and blacklist history | kept |
