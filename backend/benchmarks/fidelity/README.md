# Garment Fidelity Benchmark V1

This is an offline, consented, human-labelled benchmark for the **current** ShowPic colour/palette QA. It does not change production decisions. Keep real images, manifests, consent records, and reports in a private directory outside Git. The repository contains no customer benchmark pairs or claimed accuracy numbers.

## 1. Collect and label

Start with 200–500 real source/generated pairs. Use the exact first source image supplied to ShowPic and the generated image that was judged. Include normal production samples (`representative`) and a separately reported rare-failure set (`challenge`). Include correct garments across pose, model, lighting, scene, and camera changes, plus each named fidelity failure, occlusion, and multiple errors. Keep the sampling method and time window in a private dataset note.

One JSON object per line in `pairs.jsonl`:

```json
{"benchmark_version":"garment-fidelity-benchmark-v1","pair_id":"qa_00124","garment_id":"garment_004","split":null,"source":{"path":"images/source.png","sha256":"<64 lowercase hex characters>"},"generated":{"path":"images/output.png","sha256":"<64 lowercase hex characters>"},"category":"jacket","preset_kind":"studio","sampling_group":"representative","consent":{"status":"approved","scope":"garment_fidelity_benchmark","record_id":"consent-record-004"},"adjudication":{"status":"final","reviewer_ids":["reviewer-a","reviewer-b"]},"acceptable":false,"severity":"major","labels":{"colour":"pass","category":"pass","logo":"fail","print":"pass","text":"not_applicable","components":"fail","texture":"pass","silhouette":"pass"},"failure_types":["LOGO_CHANGED","POCKET_MISSING"]}
```

The placeholder hash strings above must be replaced with actual SHA-256 hashes before validation. Paths are relative to the manifest and must remain within its directory. `pair_id` and `garment_id` should be opaque identifiers, not names, emails, or customer IDs. `record_id` points to separately secured consent evidence; do not put personal details in the manifest. Obtain explicit permission for this benchmark's image use and retention. The validator requires approved consent and a final human decision.

For each label use `pass`, `fail`, `not_visible`, `uncertain`, or `not_applicable`. Use `not_visible` for hidden or heavily occluded details; do not call a hidden logo missing. `acceptable` answers whether the *physical product remains faithfully represented*. Ignore aesthetic preference, pose appeal, and background unless they obscure the product. `severity` is `none`, `minor`, `major`, or `critical`. A pair marked acceptable cannot have a major/critical failure type. Two independent reviewers are recommended for major/critical and disputed cases; adjudicate disagreements before marking `final`. The schema allows one final reviewer for routine cases and stores only pseudonymous reviewer IDs.

The supported failure taxonomy is defined in `app/ai/fidelity/benchmark.py`. It includes colour, logo, print, text, pockets, collar, sleeves, closures, texture, silhouette, category, occlusion, and partial garment loss. Record `failure_types` only when supported by visible evidence. To see the formal schema:

```bash
python scripts/evaluate_fidelity.py schema
```

## 2. Validate and split

Run from `backend/` in an environment with `requirements.txt` installed:

```bash
python scripts/evaluate_fidelity.py split --manifest /private/dataset/pairs.jsonl --output /private/dataset/pairs-split.jsonl --salt showpic-v1
python scripts/evaluate_fidelity.py validate --manifest /private/dataset/pairs-split.jsonl
```

The split is a stable SHA-256 assignment of `garment_id` to development (60%), validation (20%), or test (20%). Those are target probabilities, so a small dataset may have different realized proportions. The validator rejects garment identities crossing splits, the same source hash assigned to multiple garment IDs, duplicate generated images, bad hashes, unreadable images, unconsented examples, and unfinished labels. Keep a fixed salt and freeze the final test manifest before tuning. If related garments or near duplicates need to remain together, assign them the same `garment_id` before splitting. The command refuses to overwrite an existing split manifest.

## 3. Establish the current-QA baseline

```bash
python scripts/evaluate_fidelity.py evaluate --manifest /private/dataset/pairs-split.jsonl --split validation --output-dir /private/reports/current-qa-validation-v1
```

This writes `baseline.json` with per-pair predictions and `baseline.md` with a **representative-sample primary result** and category/failure slices. Challenge pairs are shown separately so deliberate oversampling does not distort the headline rate. It runs the repository's current `qa.score` on the original source and generated images, using upload-equivalent source re-encoding, source colour extraction, and current generated-clothing segmentation. It reports the configured thresholds, manifest hash, code and cloth-model hashes, package versions, and Git revision/dirty state where available. Use the exact same manifest and split for later component ablations. Do not tune current-QA thresholds on the held-out test.

**False accept** means current QA says PASS on an unacceptable garment. **Correct sent to review** means it says REVIEW on an acceptable garment; current QA has no garment-fidelity FAIL state, so this is a review burden rather than a hard rejection. A slice with no positive or negative denominator reports `N/A`. Latency covers `qa.score` after image loading and source feature preparation; it is not end-to-end shoot latency. The first inference may include model warmup, so record hardware and repeat with cold/warm runs when performance matters.

Do not publish performance claims from synthetic tests. Once real labelled pairs are available, produce the current-QA baseline report and stop there before testing any new ML signal.

## 4. Phase 2: rated pairs and new signals (`showpic-fidelity-benchmark-v1`)

New-signal experiments use `"benchmark_version": "showpic-fidelity-benchmark-v1"`, which adds a required `ratings`
list (one object per **blinded** rater: `rater_id`, `blinded: true`, 1–5 `overall_identity` and `realism`, optional
1–5 `colour`/`logo`/`print`/`material`/`construction`/`silhouette` (null = not visible / not applicable), and
`keep_intent` / `redo_intent`), plus optional `material` and `attributes` slice keys. Do not mix versions in one
manifest. Then:

```bash
python scripts/evaluate_fidelity.py signals --manifest /private/dataset/pairs-split.jsonl \
  --signals current_qa,texture --split validation --output-dir /private/reports/signals-baseline-v1 \
  --mlflow-experiment fidelity/current-qa-v1
```

Thresholds and logistic combinations are fit on `development` and reported on the chosen split. Model signals
(`openclip`, `siglip2`, `dinov2`, `dinov2reg`, `fashion`) need `requirements-vision.txt` and their
`VISION_*_ENABLED` flag. See `docs/phase2-visual-intelligence.md`.

For a CPU comparison of current QA, DINOv2, OpenCLIP and SigLIP2, install the optional vision requirements in the
benchmark environment, set `VISION_DEVICE=cpu`, and enable `VISION_DINOV2_ENABLED`, `VISION_OPENCLIP_ENABLED`, and
`VISION_SIGLIP_ENABLED`. Run all four signals on the same consented manifest:

```bash
python scripts/evaluate_fidelity.py signals --manifest /private/dataset/pairs-split.jsonl \
  --signals current_qa,dinov2,openclip,siglip2 --split validation \
  --output-dir /private/reports/fidelity-v2-cpu \
  --mlflow-experiment fidelity/v2-cpu
```

`signals.json` records each pair's component scores, inference latency, process RSS where observable, model metadata,
and PASS/REVIEW decisions with correctness. Experimental thresholds are fitted on the development split; an
unavailable model has a null decision. Production colour QA retains its existing threshold. Combined logistic scores
remain benchmark comparisons. MLflow availability does not affect production QA.

## 5. Phase 2B collection and blinded rating (`scripts/benchmark_v1.py`)

Instead of hand-writing `pairs.jsonl`, collect real pairs with full lineage and rate them blind:

```bash
python scripts/benchmark_v1.py inventory                                   # aggregate counts, safe to share
BENCHMARK_ID_SALT=<private> python scripts/benchmark_v1.py collect --dir /private/bench-v1
python scripts/benchmark_v1.py serve --dir /private/bench-v1               # tag garments, then rate pairs
python scripts/benchmark_v1.py status --dir /private/bench-v1              # progress + Krippendorff alpha
python scripts/benchmark_v1.py build --dir /private/bench-v1 --output /private/bench-v1/pairs.jsonl --min-raters 2
python scripts/evaluate_fidelity.py split --manifest /private/bench-v1/pairs.jsonl --output /private/bench-v1/pairs-split.jsonl --salt showpic-v1
```

Only `ml_consent` workspaces are collected; ids leave as HMAC refs. Pairs whose raters strongly disagree (overall range
>= 3, or KEEP vs REDO) stay out until decided in `adjudications.jsonl`
(`{"pair_id", "adjudicator_id", "acceptable", "severity", "failure_types"}`). See
`docs/phase2b-fidelity-benchmark.md`.
