# Online learning

See [continuous learning](DRAPECAM_CONTINUOUS_LEARNING.md) for architecture, consent and commands.
The executable implementation is `intelligence/online.py`, `learning_models.py`, event processing and
`workers/intelligence.py`. The only newly trained task is workspace **output acceptance from QA features**.

```mermaid
sequenceDiagram
  participant C as Customer
  participant API as Existing feedback API
  participant DB as PostgreSQL and outbox
  participant W as Intelligence worker
  participant S as Existing object storage
  C->>API: Authorized structured label
  API->>DB: Save feedback and versioned event in transaction
  W->>DB: Claim event; recheck capture/current consent and settings
  W->>DB: Serialize workspace update without blocking FK locks
  W->>S: Verify/load previous immutable JSON checkpoint
  W->>W: Test then train new labels; replay corrections
  W->>S: Conditional create of new checksummed JSON artifact
  W->>DB: Register SHADOW version; update checkpoint pointer
```

No missing feedback or regeneration-only signal becomes negative. Duplicate feedback revisions/data
do not update parameters twice. Corrected/withdrawn labels stop stale serving and cause replay. Current
consent epochs and capture-time authorization prevent retrospective enrollment. Updates are per workspace;
one customer's labels never update a global numerical model. Concurrent workers serialize on PostgreSQL
row locks. Feature and algorithm versions, dataset hashes, example counts and prequential metrics persist.

Evidence from synthetic authorized examples: 0.5 → 0.5674611156530828 → 0.4912180239591605.
Reload preserves the checkpoint and rollback restores 0.5674611156530828. Duplicate and master-OFF checks
leave the version unchanged. See `evidence/drapecam-ai/incremental-cycle.json` and
`tests/test_online_intelligence.py`. These numbers prove numerical learning behavior, not fashion quality.

Terminal `generation_completed` events capture the actual bounded QA feature vector and feature version.
The event worker invokes the consent-checked shadow predictor and stores the versioned prediction with
the operational snapshot. Prediction failures cannot interrupt generation or event processing. This path
continues with master learning OFF when the separate shadow switch and current consent permit inference;
it never changes customer ranking or updates model parameters. The HTTP learning/rollback integration
test also verifies this recorded prediction after rollback with master learning OFF.

Models remain uncalibrated SHADOW candidates. Prequential metrics are not a held-out production approval.
Fashion compatibility, prompt strategy, repair success, failure prediction, new global models, calibrated
drift alarms and online customer recommendation replacement remain unavailable or incomplete. The existing
batch preference evaluator remains separate and must satisfy its minimum-data/held-out rules.
