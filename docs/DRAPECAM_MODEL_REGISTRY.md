# Shadow model registry and rollback

`intelligence_model_versions` records immutable workspace/sequence/model type, prior version, feature
version, settings revision, consent epoch, dataset hash, example count, artifact key/checksum, metrics,
creation time and SHADOW state. `intelligence_learning_checkpoints` stores a workspace pointer and pause
state. Artifacts use fresh private `ws/<workspace>/learning/models/<uuid>.json` keys in the existing bucket.
Conditional object creation prevents overwriting the working version. Loading validates size, checksum,
workspace, algorithm, feature schema and finite coefficient dimensions. No pickle is accepted.

Admin GET `/v1/admin/intelligence/models` lists actual versions; POST
`/v1/admin/intelligence/models/{id}/rollback` checks compatibility and moves only the matching workspace
pointer. It records an audit log and pauses further updates to prevent immediate reapplication of rolled-back
labels. Manual compatible rollback also works with master learning OFF; the separate shadow inference
switch can continue serving a consent-valid checkpoint without permitting parameter updates.
Shadow prediction still verifies current consent and that training labels were not corrected/deleted.

The admin registry UI uses these endpoints and never presents prequential metrics as production quality.
No new ACTIVE/CANARY image or recommendation model is deployed. The complete requested approval,
canary, production comparison, deployment orchestration, artifact garbage collection and resume-after-rollback
administration are not implemented. Existing `LearningRun` batch ranking records remain a separate legacy
registry; when optional intelligence is active, scheduled candidates obey its feature and human-approval gates.

Withdrawal deletes checkpoint/registry records and queues artifact deletion even if intelligence is disabled.
Tests cover concurrent updates, immutable reload, corrections, duplicates, consent epochs, OFF behavior,
rollback, actual object deletion and source-table RLS. Storage/database atomicity during ambiguous commit
failures and production retention/garbage collection still need operational hardening.
