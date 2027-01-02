# Administration and security audit

What the application had before this work, what was wrong with it, and what each requirement looks like now.
Audited: the merge of `feat/testing` and the local work on `feat/frontui`, January 2027. Status words: **Fully
implemented**, **Partially implemented**, **Missing**, **Requires improvement**, **Requires verification**.

## Before: requirements

| Requirement | Status before | What existed |
|---|---|---|
| Registration, password login, password reset | Requires improvement | bcrypt hashes and per-email limits; simultaneous signups could fail with a 500 |
| One account per email | Partially implemented | emails were lowercased by the code, the database did not enforce it |
| Google login | Partially implemented | OAuth code flow on the server; no way to link an existing password account |
| Roles | Partially implemented | `users.site_role` = `user` or `admin` |
| Super admin, permissions | Missing | every administrator could do everything |
| Administrator management, invitations | Missing | one server script created administrators |
| User management | Missing | no list, search, metrics or export |
| Suspending, blocking, restricting | Missing | no account status at all |
| Email blacklist | Missing | |
| Two-factor authentication | Missing | |
| Sessions, revocation, refresh | Missing | a stateless token valid for 24 hours |
| Login history, security events | Missing | |
| Audit log | Requires improvement | a table that could be edited, without reason or request id, and not written everywhere |
| Row level security | Partially implemented | on for newer tables |
| Security headers | Missing | |

## Before: vulnerabilities and bypasses

| # | Finding | Risk | Now |
|---|---|---|---|
| 1 | A token stayed valid for 24 hours whatever happened; logout only forgot it in the browser | High | Sessions are rows, checked on every request |
| 2 | `SITE_ADMIN_USER_IDS` in the environment opened the admin panel without a database role | High | No longer grants access |
| 3 | One stolen administrator password was enough for everything | High | Mandatory 2FA, separate permissions, fresh code for sensitive changes |
| 4 | The default `JWT_SECRET` was accepted in production | High | A production start with a default or short secret fails |
| 5 | Administrators could not be limited or removed without server access | High | Super admins manage them in the panel |
| 6 | The audit log could be changed or emptied with the application's own connection | Medium | A trigger refuses UPDATE, DELETE and TRUNCATE |
| 7 | Password hashing blocked the whole API process for about 200 ms per attempt | Medium | Runs in a thread ([measurements](DRAPECAM_ADMIN_TEST_REPORT.md#speed)) |
| 8 | An unknown email was answered faster than a wrong password | Medium | Same work and same answer |
| 9 | `X-Request-ID` was copied into logs unchecked | Low | Only short, plain ids are accepted |
| 10 | A 403 on one admin request removed the administrator's cookie | Low | Only a 401 does |
| 11 | Limits were only counted per email | Medium | Also per address, once `TRUSTED_PROXY_HOPS` is set |
| 12 | The garment review edited rows of the audit log | Low | A review is a row of its own |

Duplicates found: administrator checks existed twice (role and environment list); each admin page fetched and handled
errors in its own way. Both are now one place (`app/core/security.py`, `src/lib/admin-client.ts`).

## Now: requirements

| Requirement | Status |
|---|---|
| Profiles, duplicate prevention, login tracking, UTC storage and local display | Fully implemented |
| Linking Google to a password account | Fully implemented; **requires verification** with real Google credentials |
| Roles, registry, overrides, immediate enforcement, last super admin protected | Fully implemented |
| Administrator management and invitations | Fully implemented |
| User management, metrics, filters, export | Fully implemented |
| Statuses, feature restrictions, expiry, refunds for refused jobs | Fully implemented |
| Blacklist with history and expiry | Fully implemented |
| 2FA, recovery codes, step-up | Fully implemented |
| Sessions, refresh rotation, reuse detection, cleanup | Fully implemented |
| Security events and review | Partially implemented, see below |
| Append-only audit log, filters, export | Fully implemented |
| Security mail | Fully implemented; **requires verification** with a real mail server |
| Security headers | Partially implemented: no script policy (nonces would make every page dynamic) |

## Known gaps

- **Email addresses are not verified at signup.** `email_verified_at` is set by Google and by a password reset.
- **Customer access tokens are in the browser's `localStorage`**, as before. They last 15 minutes; the refresh token is
  in an HttpOnly cookie. Administrator tokens never reach page scripts.
- **The live-progress connection carries its access token in the address**, because EventSource cannot send headers.
- **Signed image links keep working for up to 15 minutes** after an account is blocked.
- **Credit abuse is only noticed through request limits.** Probing for other customers' ids (404s) is not recorded.
- **Editing controls stay visible on older admin pages for people who may only view.** A notice says so and the API
  refuses the change.
