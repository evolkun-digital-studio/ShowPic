# Security monitoring and audit log

Events are for people to judge. **Nothing here blocks anybody by itself**, and addresses, VPNs or new devices never count
against anyone.

```mermaid
flowchart LR
  L[Login code] -->|with its transaction| E[(security_events)]
  P[Refused admin permissions] --> E
  R[Limits that were hit] --> Q[(Redis list)] -->|worker, every minute| E
  E --> C{Critical?}
  C -- yes --> M[Mail to super admins]
  E --> V[Security events page] --> S[Under review, resolved or false positive]
  S --> A[(audit_log)]
```

| Event | When | Severity |
|---|---|---|
| `failed_logins` | 5 wrong passwords for one address in 15 minutes | medium; high for administrators |
| `failed_2fa` | 5 wrong codes after a correct password | high; **critical** for administrators |
| `refresh_token_reuse` | A replaced refresh token was used again; the session ended | high |
| `privilege_escalation` | An administrator tried to change another administrator | high |
| `permission_denied` | An administrator asked for something they may not do | medium |
| `admin_login_denied` | A correct password without an administrator role at the admin login | medium |
| `blacklisted_login` | A blacklisted person logged in correctly | medium |
| `login_rate_limited`, `admin_login_rate_limited`, `2fa_rate_limited` | A login limit was hit | medium or high |
| `signup_rate_limited`, `password_reset_rate_limited`, `generation_rate_limited`, `api_rate_limited` | Another limit was hit | low; medium for many signups from one address |

Repeats within an hour raise a counter instead of making new rows. The two thresholds of 5 are in Security settings.

**Not detected:** credit abuse below the request limits, and customers trying ids that are not theirs.

Limits per address only work when `TRUSTED_PROXY_HOPS` is right; otherwise all visitors would share the proxy's address,
so they are off.

## Audit log

```mermaid
flowchart LR
  X[Administrative change] --> T[One transaction]
  T --> C[(The change)]
  T --> A[(audit_log: who, what, before, after, reason, request id)]
  A --> G{Trigger}
  G -->|INSERT| ok[Stored]
  G -->|UPDATE, DELETE, TRUNCATE| no[Refused]
  A --> V[Audit log page: filters] --> E[CSV, needs audit_logs.export and a code; itself logged]
```

Values whose name suggests a password, secret, token, code, hash or cookie are replaced by `[redacted]` before storing.
CSV exports hold at most 10,000 rows, and cells that a spreadsheet would run as a formula are neutralised.

## Mail

Security mail is queued with the change and sent by the worker, so a mail problem never undoes a security action. Each
message is sent once; failures are tried five times, minutes apart. Without SMTP nothing is queued for later, and
invitation links are shown to the super admin instead.
