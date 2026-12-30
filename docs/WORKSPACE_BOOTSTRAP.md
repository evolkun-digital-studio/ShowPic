# Existing account workspace access — PASS

The existing administrator account had zero workspace memberships. Public signup correctly rejected its email,
and ordinary studio login could not issue a workspace token. No duplicate-email check or backend authorization
was weakened to resolve this.

An **Evolkun** workspace was attached to the existing account using the current `Workspace` and `Member` models,
with membership role `owner`. Its independent site role remains `admin`. Name, password, user ID and existing
profile fields were preserved. No additional User was created.

The configured **20 signup credits** were added once using `ledger.grant` in the same transaction as workspace
and membership creation. Repeat setup found the same workspace and granted zero additional credits. Existing
credit-ledger rows were unchanged, and the new workspace's materialized balance equals its ledger sum.

Use **http://localhost:3000/login** with the existing email/password. Do not submit the signup form again.
Administration remains available separately at http://localhost:3000/admin/login.

Validation:

- **5 tests passed, 0 failed, 0 skipped**: workspace onboarding and existing admin authentication. Tests include
  concurrent setup, repeat safety, rollback, existing profile/password preservation and studio login.
- Live normal login through `/api/v1/auth/login`: HTTP 200.
- Live identity: workspace `Evolkun`, membership `owner`.
- Live credit balance: 20; generation-history endpoint accessible.
- Live admin web login: HTTP 200; admin role retained.

Evidence: [setup](evidence/workspace-bootstrap-2026-12-30/setup.json),
[live verification](evidence/workspace-bootstrap-2026-12-30/verification.json),
[test report](evidence/workspace-bootstrap-2026-12-30/tests.xml).

`backend/app/scripts/create_workspace.py` supplies the privileged, idempotent setup helper. It locks the existing
User row to serialize concurrent calls, never registers an unknown account, and leaves commits/rollbacks atomic
in the existing session context. It adds no public endpoint or password-reset flow.
`backend/tests/test_workspace_bootstrap.py` covers its security and credit boundaries.
No paid AI calls, production deployment, Supabase reset, frontend changes or unrelated image edits were made.
