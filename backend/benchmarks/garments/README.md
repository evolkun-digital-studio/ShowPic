# Garment classification benchmark

`manifest.example.json` defines representative labels; it is a template, **not a dataset or a measured result**.
Supply licensed/consented photographs at its image paths. Include additional examples per category, unseen
household objects, hard negatives, graphics printed on clothing, shoe pairs, independent products, crops,
occlusions, transparent backgrounds, flat lays, mannequins and people wearing the target. Have a human review
the labels. Keep evaluation photographs separate from training data and split by product identity, not view.

Run from `backend` after explicitly authorizing provider spend:

```shell
python -m app.scripts.benchmark_garments benchmarks/garments/manifest.example.json --allow-paid-inference --output report.json
```

This command uses real image-input inference, never the integration-test provider. It reports hierarchical
classification accuracy, non-garment false acceptance, supported-product false rejection, unknown/failure
rate, average, p50 and p95 latency, per-category accuracy and individual decisions. Its timing scope is
classification plus secondary verification, excluding queue, upload and deterministic quality checks.
The worker's actual processing latencies are available separately via `python -m app.scripts.garment_scan_metrics`.
Do not interpret either as browser end-to-end latency. Cache hits are included in worker metrics.

The vision adapter exposes no calibrated probabilities. Thresholds of 0.90/0.70 cannot truthfully be tuned
using self-reported LLM confidence. The current policy requires two clear, consistent observations for every
accepted product. A future calibrated classifier must be evaluated on held-out labels before adding a
probability-based fast path. Two calls to the same model can share systematic errors.

Reviewed corrections can be exported for offline training/evaluation with:

```shell
python -m app.scripts.export_garment_classifications WORKSPACE_UUID NEW_OUTPUT_DIRECTORY
```

Export checks the current self-learning switch, ML consent and separate training consent. It excludes
unreviewed proposals, discarded labels, changed/missing images and other workspaces. Exported files must
follow the existing dataset retention and consent-withdrawal process. No correction changes live eligibility
and no retraining or model promotion occurs automatically. Training the hosted vision model is outside the
existing preference-ranker training pipeline; an approved classifier training and promotion process is still
required before reviewed examples can improve live predictions.
