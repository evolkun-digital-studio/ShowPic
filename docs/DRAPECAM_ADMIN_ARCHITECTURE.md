# Administration architecture

One application, one login system. The admin panel is part of the Next.js app and the existing FastAPI service.

```mermaid
flowchart LR
  B[Administrator's browser] -->|HttpOnly cookie| N[Next.js /internal/admin/*]
  C[Customer's browser] -->|Bearer token, /api/*| A[FastAPI]
  N -->|Bearer token| A
  A --> G{core/security.py\nsession, status, role, permission}
  G --> M[Modules]
  M --> D[(PostgreSQL)]
  A -->|limits that were hit| R[(Redis)]
  W[Celery worker, every minute] --> D
  W --> R
  W -->|security mail| S[SMTP]
```

## Where things are

| Part | Place |
|---|---|
| Who is asking, what may they do | `backend/app/core/security.py`: `current_user`, `allowed(...)`, `current_admin`, `permit(...)`, `ensure(...)` |
| Permission registry and evaluation | `backend/app/security/permissions.py` |
| The one login flow, challenges, 2FA, step-up | `backend/app/security/login.py`, `totp.py` |
| Sessions and refresh tokens | `backend/app/security/sessions.py` |
| Status, blacklist, who may act on whom | `backend/app/security/accounts.py` |
| Audit rows, security events, login history, mail queue | `backend/app/security/records.py` |
| Work done every minute | `backend/app/security/jobs.py` |
| Changeable policy | `backend/app/security/policy.py` |
| Admin endpoints | `backend/app/modules/admin/{auth,admins,users,security}.py` |
| Server commands | `backend/app/scripts/{create_admin,super_admin}.py` |
| Cookie handling for the browser | `apps/web/src/app/internal/admin/` |
| Access in the pages | `apps/web/src/lib/admin-access.ts`, `src/components/admin/AdminAccess.tsx` |
| Shared page parts | `apps/web/src/components/admin/kit.tsx` |

## Permission evaluation

```mermaid
flowchart TD
  A[Request] --> B{Token valid, session open?}
  B -- no --> X401[401]
  B -- yes --> C{Blacklisted, suspended or blocked?}
  C -- yes --> X401
  C -- no --> D{Administrator role?}
  D -- no --> X403[403]
  D -- yes --> E{2FA set up and used, active recently?}
  E -- no --> X401
  E -- yes --> F{Super admin?}
  F -- yes --> OK
  F -- no --> G{Protected permission?}
  G -- yes --> X403
  G -- no --> H{Personal override?}
  H -- revoked --> X403
  H -- granted --> OK
  H -- none --> I{Default of the role?}
  I -- no --> X403
  I -- yes --> OK{Sensitive: code in the last 10 minutes?}
  OK -- no --> SU[403 step_up_required]
  OK -- yes, or not needed --> RUN[Run]
```

Everything above is **one database query per request**, never cached, so a change applies to the next request. Denied
administrator requests are recorded.

## Changing an administrator's permissions

```mermaid
sequenceDiagram
  participant S as Super admin
  participant W as Admin panel
  participant A as API
  participant D as Database
  S->>W: Tick permissions, Save, reason
  W->>A: PUT /admins/{id}/permissions (allowed, expected_revision, reason)
  A->>A: admins.manage? code in the last 10 minutes?
  alt No recent code
    A-->>W: 403 step_up_required
    W->>S: Ask for a code
    W->>A: step-up, then the same request again
  end
  A->>D: Lock the administrator, compare the revision
  alt Changed by someone else
    A-->>W: 409 stale_revision
  else
    A->>D: Store differences from the default, audit row
    A-->>W: Saved
  end
  Note over D: The administrator's next request uses the new permissions
```

Only differences from the role's defaults are stored. A new action in the registry therefore reaches every administrator
with its default, without a migration.

## In the browser

- The sidebar, the overview and the page guard use `permissions` from `/v1/admin/auth/me`. They are re-read when the
  window gets focus, every minute, and after a refused request. They are for convenience: the API decides.
- `permissionFor(path)` knows every admin page. A page that is not listed is closed, and a test checks that all are listed.
- A request that needs a fresh code opens the code dialog and is then repeated by itself.
