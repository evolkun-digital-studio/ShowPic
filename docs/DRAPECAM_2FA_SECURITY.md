# Two-factor authentication

Authenticator app codes (TOTP, RFC 6238: SHA-1, 6 digits, 30 seconds, as all common apps expect) through `pyotp`.

- **Administrators: always.** Checked on every request, not only at login. It can only be switched off for the whole server, see below.
- **Customers: optional**, in Settings. A super admin can require it for everyone in Security settings.

## Switched off for local testing

`TWO_FACTOR_ENABLED=false` in `.env` turns it off for everyone: login needs only the password, and sensitive admin changes
ask for the password instead of a code. **A stolen administrator password is then enough to control everything.** The API
refuses to start like this with `ENVIRONMENT=production`. It is switched off on the local site since 2 January 2027.

To switch it on: set `TWO_FACTOR_ENABLED=true`, then `docker compose up -d --no-deps api worker beat`. Admin sessions
opened without a code end at once, and each administrator sets up the app at the next login. Existing setups still work.

## Setting it up and logging in

```mermaid
sequenceDiagram
  participant P as Person
  participant B as Browser
  participant A as API
  participant D as Database
  rect rgb(245,245,245)
  Note over P,D: Setting up
  B->>A: Password confirmed, or an enrol challenge
  A->>D: New secret, encrypted, pending
  A-->>B: QR code and key, no-store
  P->>B: Code from the app
  B->>A: Confirm
  A->>D: Active, 10 recovery codes as keyed hashes
  A-->>B: Recovery codes, once
  end
  rect rgb(245,245,245)
  Note over P,D: Logging in
  B->>A: Password
  A-->>B: Challenge
  P->>B: Code or recovery code
  B->>A: Challenge and code
  A->>D: Lock, check, remember the time step
  A-->>B: Session
  end
```

An existing authenticator keeps working until the new one has produced a correct code.

## Protection

| Against | How |
|---|---|
| Reading the database | Secrets encrypted with `TWO_FACTOR_KEYS` (Fernet); recovery codes only as keyed hashes |
| Using a code twice | The time step of the last code is stored; that step and older ones are refused |
| Guessing | 5 tries per challenge and 20 per account in 15 minutes, across challenges; then an event and a mail to the owner |
| Clock differences | One step (30 seconds) either way |
| A stolen open session | Sensitive admin actions need a code from the last 10 minutes; customers confirm password or code |
| Logs | Codes, secrets and recovery codes are never logged, mailed or put in the audit log |

## Recovery

1. **Recovery code**: works once in place of a code. The owner gets a mail.
2. **Administrator without phone and codes**: a super admin uses "Reset 2FA" after checking the person's identity another way.
3. **Customer without phone and codes**: no button yet. On the server: `python -m app.scripts.super_admin reset-2fa EMAIL`.
4. **The only super admin**: the same server command.

Every reset ends all sessions and is in the audit log.

## The key

`TWO_FACTOR_KEYS` must be set outside local and test. Keep a copy outside the server: if it is lost, everyone has to set
2FA up again. To replace it, put the new key first (`NEW,OLD`). New secrets use the first key; the old one is needed for as
long as secrets made with it exist.
