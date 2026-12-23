# ShowPic Phase 2B: human fidelity benchmark (status 2026-12-23)

**Outcome: Stop Gate A.** The benchmark tool is ready and waiting for human labels. There are 0 human-rated pairs, so
no model (current QA included) has been evaluated against humans. No OpenCLIP, SigLIP2, DINOv2 or Fashion-SigLIP
performance is claimed. Nothing in production changed: every Phase 2 flag is still off.

## 1. Repository baseline
- `ref/newidea` at `736b782` (Phase 2A merge commit), clean tree, merge concluded.
- Phase 2A tests: 49/49 passed before changes. Verified: registry (`app/vision/base.py`), adapters, catalog,
  `showpic-fidelity-benchmark-v1`, `metrics.py`, `signals.py`, `start_benchmark_run`, `put_vector`/`find_entity`
  identity, `visual.fidelity_shadow`.
- **Discrepancies found:**
  - The running compose stack is an old build: the API container ships migrations only up to `0004` and the dev DB
    is at `0004`. It has no `generation_attempts` / `output_attempts` tables, so it cannot hold lineage.
  - The `showpic-api:latest` image lacks `invisible-watermark` (tests install it explicitly).
  - The OpenCLIP adapter loaded `main` for hub models even though a snapshot was pinned. This is fixed: it now loads
    the pinned snapshot, and if it can't, it marks the revision unknown so the result is never cached.

## 2. Benchmark inventory
`python scripts/benchmark_v1.py inventory` against the dev DB returns `usable: false`, with
`generation_attempts` and `output_attempts` missing. A manual count found 2 workspaces, 1 garment (category `top`,
status `rejected`), 0 shoots, 0 outputs and 0 generation attempts. Object storage holds 1 upload. The 7 garments and
9 outputs seen on 2026-12-22 were lost when the stack was recreated on 2026-12-23. **Usable source/generated pairs: 0.**
The inventory command reports aggregates only and can be pointed at any environment (e.g. production read replica) via
`SYNC_DATABASE_URL`.

## 3. Benchmark composition
None yet: nothing to compose. When there is data, `collect` writes `collection.json` with category, outcome,
material and attribute counts, plus **explicit lists of missing categories, materials and attributes** from the
brief, and the share of likely-bad generations.

## 4. Annotation workflow (built)
```
inventory -> collect -> serve (tag garments, rate pairs) -> status -> build -> evaluate_fidelity.py split -> evaluate/signals
```
- **collect** (`app/ai/fidelity/collection.py`, `scripts/benchmark_v1.py collect`):
  - Eligible pairs: every succeeded generation attempt with a stored candidate, in a workspace with `ml_consent`.
    QA-retry losers (`discarded_qa`) and redo-replaced images (`redone`) are included, because that is where the bad
    generations are.
  - Stratified, deterministic selection (default ~100 garments × 4 attempts). Garments are taken round-robin over
    (category × colour tone) strata, and garments with likely-bad attempts come first. Attempts are taken round-robin
    over outcome groups (redone, discarded, needs_review, kept, delivered).
  - Exports re-encoded PNGs under opaque names. Ids are HMAC-SHA256 with a private `BENCHMARK_ID_SALT`, so no UUIDs,
    names, emails or prompts leave the database.
  - Duplicate generated images are dropped. Near-identical source uploads (pHash ≤ 4) are merged into one garment
    identity so a product cannot span splits.
- **serve** (`app/ai/fidelity/rater_app.py`): stdlib server bound to 127.0.0.1, with a token required on any other
  address. It has three modes:
  - *Rate pairs*: SOURCE GARMENT beside GENERATED RESULT. 1–5 colour, logo (N/A), print (N/A),
    material/texture, construction/detail, silhouette/fit, overall identity, photo realism; KEEP yes/no; REDO yes/no;
    optional failure reasons (wrong colour, missing logo, altered print, wrong material, missing detail, wrong
    silhouette, hallucinated detail, other).
  - *Tag garments*, once per garment: material, logo/text/print, pockets/buttons/zipper/collar/hood/unusual
    silhouette.
  - *Finish preference*: raw vs EXCLUSIVE with random left/right per rater.

  **Blinded by construction:** the browser only receives an opaque id and image URLs. QA score, model, provider,
  outcome, lineage and other raters' answers never leave the server. Each rater sees their own deterministic order.
- **build** (`app/ai/fidelity/annotation.py`): validates every row against the full schema.
  - Lineage is **required**: workspace, garment, shoot, output and attempt refs, source sha + source artifact
    versions, provider/model, prompt version, QA version and production QA score.
  - Rejects duplicate pairs, duplicate generated images, a generation attempt used twice, ratings for unknown pairs,
    and garment/source split leakage.
  - **Strong conflicts are not averaged:** an overall-identity range ≥ 3, or one rater KEEP vs another REDO, keeps the
    pair out of the manifest until `adjudications.jsonl` decides it.
  - Consensus rules are deterministic and documented in the module: acceptable = median overall ≥ 4, with ties
    counting as changed.
  - Reports Krippendorff's alpha per dimension (interval) and for KEEP/REDO (nominal).

## 5–6. Human-rated pairs / inter-rater agreement
0 rated pairs. Agreement: not computable.

## 7–14. Current QA baseline, OpenCLIP, SigLIP2, DINOv2 global/local, Fashion-SigLIP, component matrix, combinations
**Not run (Stop Gate A).** The harness is ready:
- `evaluate_fidelity.py evaluate` gives the current-QA PASS/REVIEW baseline.
- `evaluate_fidelity.py signals --signals current_qa,texture,openclip,siglip2,dinov2,dinov2reg,fashion` reports, per
  signal:
  - Spearman/Kendall vs overall identity, and a **Spearman per rated dimension** (the component matrix)
  - AUROC/AUPRC for unacceptable, AUROC for KEEP and for REDO
  - a development-fitted threshold with severe false accepts / false rejects, and a garment-cluster bootstrap CI
  - a paired AUROC delta vs current QA with a `credible` flag
  - latency, peak RSS, and loaded model revisions
- Combinations exactly as in brief step 12 (`qa+openclip`, `qa+siglip2`, `qa+dinov2`, `dinov2+siglip2`,
  `qa+dinov2+siglip2`, plus `qa+texture`) are logistic models fit on development only, with ECE reported.

Model facts verified on 2026-12-23 from the Hugging Face API (catalog now pinned to these commits):

| Model | Pinned revision | Licence | Gated | Weights |
|---|---|---|---|---|
| OpenCLIP ViT-B-32 laion2b_s34b_b79k | `1a25a446712b` | MIT | no | ~605 MB |
| google/siglip2-base-patch16-224 | `75de2d55ec2d` | Apache-2.0 | no | ~1.50 GB |
| facebook/dinov2-small | `ed25f3a31f01` | Apache-2.0 | no | ~88 MB |
| facebook/dinov2-with-registers-small | `0d9846e56b43` | Apache-2.0 | no | ~88 MB |
| Marqo/marqo-fashionSigLIP | `c56244cc94f9` | Apache-2.0, no usage restrictions on the card | no | ~813 MB |

## 15. Failure analysis
Not possible without labels. The evaluator now emits it automatically for every signal:
- the severe false accepts and false rejects at the development threshold, listed by pair
- grouped by failure type, rater reason, category, material and mask source
- automatic `segmentation_fallback` / `tiny_mask_or_crop` flags

Pose, lighting and model-limitation calls still need a person to inspect the listed pairs.

## 16. Latency / RAM / VRAM
Embedding models: not measured. Stop Gate A says stop model evaluation, and the weights (about 3 GB in total) were not
downloaded. Segmentation is measured below.

## 17. Segmentation baseline (measured)
`scripts/benchmark_segmentation.py` on the 11 real photos in `app/ai/style_library/images`. CPU: Intel i7-9750H
(Docker), warm, median of 2 runs. There is no ground-truth mask, so agreement is measured against production (native
input, 768 model) at the 256-px QA mask resolution.

| Setting | Total p50 | Inference p50 | IoU vs production p50 / min | Lost vs production p50 |
|---|---:|---:|---:|---:|
| native input (production) | 5.29 s | 5.21 s | 1.00 / 1.00 | 0 |
| 768 input | 5.57 s | 5.51 s | 0.97 / 0.03* | 2.4% |
| 512 input | 5.86 s | 5.79 s | 0.92 / 0.00* | 6.2% |
| 384 input | 5.24 s | 5.18 s | 0.92 / 0.00* | 6.7% |
| 512 / 384 **model** size | — | — | rejected: ONNX input is fixed at 768×768 | |

\*The minimum comes from one back-view photo whose production mask is already almost empty (coverage 0.0001), so it
is noise. The real losses are at 384: one image drops to IoU 0.15 (85% of the garment lost) and another to 0.43.

Session load: 3.7 s. **Conclusions:**
1. u2net_cloth_seg always runs at 768, and inference is about 98% of the time. Lowering the input resolution saves
   nothing and loses mask quality, so production should stay at native input.
2. The 23 s seen in Phase 2A was CPU contention. Warm cost is about 5.2 s on this CPU, with the session's
   `intra_op_num_threads=2`.
3. The real levers are thread count or a dynamic-shape re-export. Neither was changed here, because either would
   change masks and needs its own benchmark.
4. **SAM/SAM2 gate not triggered:** there is no evidence yet that segmentation limits fidelity. The failure analysis
   flags will show that once labels exist.

## 18. EXCLUSIVE human-review status
No human review yet, and the algorithm is unchanged. `benchmark_v1.py prefs` creates blinded raw-vs-EXCLUSIVE items
(both opaque PNGs, sides randomised per rater). `status` reports the share of votes preferring EXCLUSIVE with a Wilson
95% interval. Profiling the 4.7 s waits for that preference result, as the brief requires.

## 19–20. QA V2 candidate / rejected / deferred
- **No candidate:** nothing has been measured against humans.
- Deferred until labels exist: OpenCLIP, SigLIP2, DINOv2 (global and local), Fashion-SigLIP, and all combinations.
- Deferred by gate: SAM/SAM2 and Grounding DINO.
- Rejected: lower-resolution cloth segmentation as a latency fix (measured: no saving, mask loss).

## 21. Remaining risks
- **Consent mapping:** the collector treats workspace `ml_consent` ("use my generated images to improve ShowPic's
  models") as benchmark consent. Confirm that text covers benchmark rating and retention before collecting.
- The dev data loss is unexplained, and the live stack runs an old build. Real pairs must come from an environment
  with migrations ≥ 0014.
- Raters identify themselves by typed id (localhost trust). Run one server per rater, or with a token, if raters
  are remote.
- Garment analysis has no material/logo/print fields, so composition depends on the tagging pass.
- open_clip `local-dir:` loading of the pinned Marqo snapshot is untested until the vision environment exists.

## 22. Tests
- `tests/test_phase2b_benchmark.py`: 15 tests, all passing.
  - Unit: Krippendorff alpha known values, conflict detection, consensus/tie/majority-reason/adjudication rules,
    KEEP+REDO rejection, rater-id validation, stratified selection keeping bad generations, gap reporting.
  - Blinding: no lineage, QA, provider or outcome in what raters receive; per-rater order; other raters invisible.
  - Preference sides randomised and recorded as the variant chosen.
  - Build: conflicts excluded until adjudicated, tags, min-raters, unknown-pair ratings rejected; required lineage
    and unique attempts.
  - HTTP server: token, path traversal, submit.
  - Evaluator: KEEP/REDO, dimension matrix, failure analysis.
  - DB: inventory/candidates on real pipeline output, collect → rate → build → `load_pairs` round trip (no UUIDs or
    emails in the export), non-consented workspaces never collected.
- Phase 2A tests updated for required lineage: 49 pass. The full-suite result is recorded in the session report.

## 23. Files changed
- New: `app/ai/fidelity/collection.py`, `app/ai/fidelity/annotation.py`, `app/ai/fidelity/rater_app.py`,
  `scripts/benchmark_v1.py`, `scripts/benchmark_segmentation.py`, `tests/test_phase2b_benchmark.py`, this document.
- Changed:
  - `app/ai/fidelity/benchmark.py`: Lineage, failure reasons, `DETAIL_MISSING`/`DETAIL_ADDED`, lineage required
    for v1, unique attempts.
  - `app/ai/fidelity/metrics.py`: Krippendorff alpha.
  - `app/ai/fidelity/signals.py`: step-12 combinations.
  - `scripts/evaluate_fidelity.py`: KEEP/REDO, dimension matrix, failure analysis.
  - `app/vision/catalog.py`: pinned revisions and verified licences.
  - `app/vision/adapters.py`: pinned open_clip snapshot.
  - `requirements-vision.txt`, `ruff.toml` (E501 ignore for the inline rating page), `tests/test_phase2_vision.py`,
    `benchmarks/fidelity/README.md`.
- No migration, no production-path change.

## 24. Recommended next step (Phase 2B continued, not 2C)
1. Deploy HEAD (migrations ≥ 0015) where real shoots happen, or point `inventory` at that environment.
2. Confirm the consent mapping, then `collect` (aim for 100 garments × 4, at least 30% likely-bad).
3. Two raters tag garments, then each rates every pair blind. Adjudicate conflicts, then `build` and `split`.
4. Run the current-QA baseline, then `signals` per model in a vision image, then failure analysis. Only then choose a
   QA V2 candidate for shadow mode.

PHASE 2B BLOCKED — HUMAN BENCHMARK DATA INSUFFICIENT
