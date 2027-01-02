# Registration, login and sessions

Password, Google and administrator logins all end in the same function (`app/security/login.py`).

## Registration

```mermaid
flowchart TD
  A[Email, password, brand] --> L{Limits: 5 a minute per email,\nalso per address if trusted}
  L -- over --> E429[429]
  L --> B{Blacklisted?}
  B -- yes --> G[General refusal, no reason]
  B -- no --> U{Email already used?\nunique index on lower email}
  U -- yes --> E[email_taken]
  U -- no --> N[User, workspace, 20 credits in one transaction]
  N --> S[Session]
```

Two simultaneous registrations create one account; the loser gets `email_taken`. That answer does reveal that an address
is registered, as before: the person has to be told to log in instead.

## Login

```mermaid
sequenceDiagram
  participant B as Browser
  participant A as API
  participant D as Database
  B->>A: Email and password, or Google
  A->>A: Limits, bcrypt in a thread (also for unknown emails)
  A->>D: Blacklist, status, 2FA, policy
  alt Blacklisted, suspended, blocked
    A-->>B: 403 account_unavailable
  else 2FA needed
    A-->>B: Challenge (no access)
    B->>A: Challenge and code
    A->>D: Check, use up the code
    A->>D: Session and login history
    A-->>B: Tokens
  else
    A->>D: Session and login history
    A-->>B: Tokens
  end
```

A challenge lives five minutes (15 for setting 2FA up) or five wrong codes. The person is told "unavailable" only after
proving who they are, and never that the address is blacklisted.

### Google

- The code exchange happens on the server. Identity is Google's permanent account number, not the email.
- A Google email that already has a password account is **not** linked by itself: signup does not verify addresses, so
  somebody else could have registered it first. The owner links it in Settings after confirming their password or code.
- Google logins go through the same status check, blacklist and 2FA.

## Sessions

| | Customer | Administrator |
|---|---|---|
| Access token | 15 minutes, in page storage | until the session ends, in an HttpOnly cookie, never visible to scripts |
| Refresh token | HttpOnly, SameSite=Strict cookie, only sent to `/v1/auth` | none |
| Ends after | 30 days | 8 hours, or 30 minutes without activity |
| Where managed | Settings → Where you are logged in | Your security |

The times are changed under Security settings and apply to new logins (the inactivity limit applies at once).

Refresh tokens change at every use and only a keyed hash is stored. Using one that was already replaced ends the session
and records `refresh_token_reuse`; for 30 seconds it is tolerated, because two tabs can refresh at once.

Sessions end through: logout, "Log out", "Log out everywhere else", an administrator, suspension, block, blacklist,
password reset, 2FA reset, a role change (admin sessions), or making 2FA mandatory (sessions without it). The next
request is refused.

**401** means: log in again. **403** means: you are known, but may not do this.
