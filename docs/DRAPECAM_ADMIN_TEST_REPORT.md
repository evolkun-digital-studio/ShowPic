# Test report: administration and security

2 January 2027, on the combined branch `feat/admin-security`. Local Docker PostgreSQL, Redis and MinIO; image providers
were mocks and no paid provider was called.

| Check | Passed | Failed | Skipped |
|---|---|---|---|
| Backend, all 72 test files in separate small groups | 747 | 0 | 0 |
| Web unit tests | 109 | 0 | 0 |
| Web typecheck and production build | yes | | |
| Web lint | one older error | | |

- The backend suite ran on a frozen copy. Afterwards only one code comment in the backend changed.
- One group first ran out of memory; its three files were run again in two parts (included above).
- `test_intelligence_lifecycle.py::test_generation_keep_and_download_are_connected_to_operational_events` failed before this
  work as well, and passed in the final run. It may be unreliable; the cause was not investigated.
- The lint error is in `ImageFeedback.tsx` (writing to a ref), which this work did not touch.

## What the 63 security tests cover

| File | Covers |
|---|---|
| `test_security_accounts.py` | One account per email also when simultaneous, login history, limits, sessions, refresh reuse, password reset, 2FA, recovery codes |
| `test_security_permissions.py` | Every admin endpoint declares a permission, order of evaluation, immediate effect, last super admin, step-up, invitations |
| `test_security_users.py` | Metrics, filters, export, statuses, feature restrictions, refunds, blacklist, events, audit log, mail, retention |
| `test_security_migration.py` | Existing accounts unchanged, duplicates stop it, row level security, models equal migrations, server commands |

Existing tests were changed where the behaviour changed on purpose: administrators now log in with 2FA, tokens need a
session, the audit log cannot be edited, and two accounts can no longer share an address.

## In a real browser

Headless Chrome against a production build and a throwaway database. Administrator: 2FA setup, recovery codes, users, suspension, every admin page,
invitation, a permission removed while the page was open, step-up, permission editor, phone width. Customer: login,
renewal of an expired token, 2FA, recovery code, suspension. The QR code was decoded from a screenshot.

Found and fixed this way: the Overview page crashed; the QR code was cut off and could not be scanned.

## Speed

Same computer, local database, two alternating rounds.

| | Before | After |
|---|---|---|
| Who am I, median | 9.0–9.3 ms, 4 queries | 9.2–11.2 ms, 4 queries |
| List shoots, median | 5.7–7.9 ms, 2 queries | 6.9 ms, 2 queries |
| Admin blog list, median | 9.2–10.4 ms, 4 queries | 10.8–12.3 ms, 4 queries |
| Password login, median | 396–401 ms, 2 queries | 422 ms, 8 queries |
| **Another request while 5 people log in** | **2,114–2,133 ms** | **157–173 ms** |

On Supabase each query is a network round trip, so a login there gets slower by about six of them. Not measured there.

## Not tested

- Real Google login and real mail delivery: no credentials are configured.
- Migration 0039 on Supabase: not approved yet. Tested on PostgreSQL 16; Supabase runs 17.
- Behaviour behind a real load balancer.
- Load with many users at once.
