# Drapecam learning validation

> 2027-01-01 addendum: fresh local evidence is recorded in
> [implementation progress](DRAPECAM_AI_IMPLEMENTATION_PROGRESS.md) and
> [incremental-cycle evidence](evidence/drapecam-ai/incremental-cycle.json). Actual SGD predictions changed
> 0.5 → 0.5674611156530828 → 0.4912180239591605; checkpoint reload preserved them and rollback restored
> 0.5674611156530828. Duplicate/OFF/concurrent-worker/label-replay/withdrawal behavior is exercised by tests.
> Inputs are explicitly synthetic and do not demonstrate real customer satisfaction or fashion quality.
> No DINOv2/SigLIP2/OpenCLIP/FashionCLIP inference has been validated. The live Met probe returned two
> historical records without images or database writes. Current final regression results appear in progress;
> historical test counts below must not be combined with newer overlapping suites.

Date: 2026-12-30. Tests used a throwaway database and the mock image provider. No paid generation was made.

| Stage | State |
|---|---|
| Implemented | Yes: switch, feedback, training, recommendation |
| Operational | Yes: the job runs every minute on the live stack |
| Collecting data | Ready, but no workspace has agreed yet, so nothing is stored |
| Trained on real data | No |
| Validated on real data | No |
| Production ready | No |

## Test results

| Check | Result |
|---|---|
| Learning runtime, admin switch, admin sign-in | 21 passed |
| Corrections with learning runtime | 13 passed |
| Locked prompts, generation, exports, shoots, admin switch, with corrections | 139 passed |
| Browser: switch by keyboard, reload, failed save, consent, rating, corrected regeneration | 13 checks passed |
| Shoots, credits, ledger, recovery, Supabase regressions, dataset consent | 47 passed |
| Frontend unit tests | 55 passed |
| Migration 0023 → 0024 → 0023 → 0024 | Passed; the saved switch was kept |
| Live migration to 0024 | Users, workspaces, shoots, images and garments: same counts before and after |

The tests cover: off by default, administrators only, stale edits, invalid values, audit in the same transaction,
unreadable settings, consent, isolation between workspaces, corrected and removed ratings, synthetic training that
changes the recommendation, no activation on too little or uninformative data, and erasure on withdrawal.

## Written feedback, 2026-12-31

| Check | Backend and provider | Result |
|---|---|---|
| Written feedback, corrections in the request, isolation, no charge on saving | Test database, mock image provider or fake OpenAI client | 37 passed |
| Existing learning, corrections and admin tests | Test database, mock | 24 passed |
| Existing suites: locked prompts, generation, flow, quality, exports, outbox, credits, ledger, Supabase, references, admin | Test database, mock | 182 passed |
| `test_previews.py` | Test database, mock | 7 passed, 2 failed; the same 2 fail without this change |
| New code on schema 0024, old code on schema 0025 | Test database | Passed |
| Browser on the running web container: 17 checks, desktop and phone | API calls sent to a mock backend | Passed |
| Live migration to 0025 | Supabase | Same row counts and rating checksum before and after |
| Saving a comment | Supabase, rolled back | Passed |
| One Hinglish comment read by `gpt-6-luna` | Real provider | Correct, $0.00012 |

**No image was regenerated with the real image provider, so whether corrections improve images is not known.**
Screenshots: `docs/evidence/written-feedback-2026-12-31/`.

## Not checked

- The complete backend suite on this version.
- Whether the correction lines improve images from the real provider.
- `npm run lint`: it cannot start, since the installed packages (15.5.29) are older than `package.json` (16.5.3).
- Any benefit for real customers.
