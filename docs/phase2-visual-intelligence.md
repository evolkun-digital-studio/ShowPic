# ShowPic Phase 2: visual intelligence (status 2026-12-23)

**Scope this round:** Phase 2A (benchmark foundation, shared model layer, artifact contracts, MLflow conventions) and
Phase 2G (EXCLUSIVE V1 finishing). **Stopped before 2B** under stop condition "benchmark data is insufficient"
(brief section 27). No model has been selected, and no model score affects production. Every Phase 2 flag is off by default.

## 1. Baseline (verified before any change)

| Area | Found in repo | Notes |
|---|---|---|
| Outbox, attempt lineage, leases, credits, worker pools, SSE, upload intents | present (`0009_phase1_reliability`, `0010_garment_analysis_lifecycle`) | see `docs/phase1-reliability.md` |
| Versioned artifacts | `versioned_artifacts`, garment entities only, kinds `garment_analysis`, `ab_signature` | extended here |
| Current QA | `qa.score`: colour (Lab, L down-weighted) 0.6 + a\*b\* palette 0.4, `colour-palette-v1` | PASS/REVIEW only, never fails |
| Segmentation | rembg `u2net_cloth_seg` (upper/lower/full) on generated images; border-colour baseline on product photos | 256-px masks |
| pgvector | `Vector(64)` colour signatures on garments/outputs; HNSW near-dup check in dataset export | no semantic embeddings |
| Post-processing | protected previews (visible + DCT forensic watermark), display copies, metadata cleaner | no grading |
| Benchmark | `garment-fidelity-benchmark-v1` schema + `scripts/evaluate_fidelity.py` (current-QA baseline) | **no labelled data anywhere** |
| MLflow | `services/mlflow`, `app.ml.tracking.start_run` (dataset-export runs only) | extended for benchmark runs |

**Data available:** before the stack was recreated today, the dev DB held 7 garments and 9 outputs. There are no human
fidelity labels. The brief targets about 400 rated pairs, so OpenCLIP, SigLIP2, DINOv2, fashion, SAM and retrieval
results cannot be produced honestly yet.

## 2. What was built

### Shared vision model layer: `app/vision/`
- `base.py`: `ModelSpec` (family, exact id, requested revision, preprocessing version, dims, precision, flag,
  capabilities, licence), `VisionModel` protocol (`embed_image`, `embed_text`, `extract_features`, `segment`),
  `Registry` (flag-gated, lazy, one load per process under a lock, `try_get` never raises, `status()` with load
  time and peak RSS). `artifact_version(meta, feature)` hashes model id, **resolved** revision, preprocessing, dims,
  precision and feature type. An unresolved revision (`main`, None) raises `UnpinnedModel`: it can be explored but
  never cached.
- `catalog.py`: the candidates (one per family): `openclip-b32` (ViT-B-32 / laion2b_s34b_b79k, 512-d),
  `siglip2-b16` (google/siglip2-base-patch16-224, 768-d), `dinov2-small` and `dinov2-reg-small` (384-d, global CLS +
  patch tokens), **one** fashion model `fashion-siglip` (Marqo/marqo-fashionSigLIP via open_clip, no new dependency),
  and registered-but-unimplemented `sam2-tiny` and `gdino-tiny` (Phase 2C; `get()` raises `CapabilityMissing`).
  Licences are marked "(verify)". They must be checked against the model cards before anything ships.
- `adapters.py`: open_clip, HF SigLIP2 and HF DINOv2 loaders. HF revisions are resolved from
  `config._commit_hash`, open_clip hub snapshots from the snapshot directory. **Not exercised against real weights
  yet**: the tests use fakes behind the real registry. Dependencies are in `requirements-vision.txt`, which is not in
  the default image, so API and generation workers never import torch.

### Artifact contracts: `app/workers/artifacts.py`
- `find_entity` / `put_entity` for `garment`, `generation_attempt`, `output`. Workspace is required, and every
  identity column must match: a different revision, preprocessing or mask version is a cache miss, never a reuse.
- `ml_identity(meta, feature, mask_version)` returns the identity columns. `put_vector` / `load_vector` store
  float32 `.npy` in object storage at `ws/{ws}/ml/{entity}/{id}/{kind}/...` with a sha256 checked on read. There
  are no fixed-width DB columns. No migration was needed: `algorithm_version` holds `<key>:<feature>:<12-hex hash>`
  (60 chars or fewer) and the full model metadata goes in the payload.
- Phase 1 `find`/`put` are unchanged in behaviour (now thin wrappers).

### Benchmark V1: `showpic-fidelity-benchmark-v1`
- `app/ai/fidelity/benchmark.py`: a new version alongside the old one. Each pair needs at least one **blinded**
  rating: 1–5 for colour, logo, print, material, construction, silhouette (each optional when not visible),
  `overall_identity`, `realism`, plus `keep_intent` / `redo_intent` (mutually exclusive). Pairs also carry
  `material` and `attributes` slice keys. The loader rejects duplicate raters and manifests that mix versions. The
  existing protections stay: consent, garment/source split leakage, duplicate outputs, hash checks.
- `app/ai/fidelity/metrics.py` (numpy only): Spearman, Kendall tau-b, AUROC/AUPRC for **unacceptable** detection,
  ECE, an operating point (severe false accepts / false rejects), threshold selection on development, a
  garment-cluster bootstrap CI, a **paired** cluster-bootstrap AUROC delta with a `credible` flag, an L2 logistic
  combiner fit on development only, and a rater-agreement ceiling.
- `app/ai/fidelity/signals.py`: garment-crop preparation (mask bbox, non-garment pixels set to neutral grey, never
  the whole photoshoot), `current_qa`, `texture` (uniform LBP chi-square), embedding cosine signals (`openclip`,
  `siglip2`, `fashion`), and DINOv2 global plus **alignment-free** patch correspondence (`gen_to_src`, `src_to_gen`,
  mutual-NN ratio; `local` = the minimum of the two directions). The five combinations from brief section 10 are
  each a fitted logistic model, never hand-set weights.
- `scripts/evaluate_fidelity.py signals --manifest … --signals current_qa,texture,openclip,siglip2,dinov2,fashion
  --split validation --output-dir … [--mlflow-experiment fidelity/dinov2-v1]`: thresholds and combiners are fit on
  `development` and reported on the chosen split (the code refuses to evaluate on the split it fit on). It reports
  per-signal latency p50/p95, peak RSS, loaded model metadata, errors per signal, and predictions.
- `app.ml.tracking.start_benchmark_run`: MLflow tags for benchmark version, manifest sha256, split, git sha and
  hardware. Only metrics and metadata are logged, never images or pair ids.

### Shadow fidelity and finishing hooks: `app/workers/visual.py`
- Enqueued through the **outbox in the same transaction** that commits the selected candidate, and only when
  `FIDELITY_V2_ENABLED` / `AESTHETIC_FINISHING_ENABLED` is set. With both off, the pipeline behaves exactly as before (one settings check).
- `visual.fidelity_shadow` (queue `analysis-vision-qa`): component scores for every enabled signal are stored as a
  `fidelity_scores` artifact on the **generation attempt**. Embeddings are stored on the garment (source, reused
  across attempts) and on the attempt (generated). It never writes output status or QA fields. A failing model
  produces a `partial` result. Unpinned models still score but persist no vectors.
- `visual.finish_output` (queue `postprocess-exports`): see EXCLUSIVE below.

### EXCLUSIVE V1: `app/ai/aesthetic/exclusive.py`
A deterministic pipeline (no regeneration). Adaptive exposure (capped at 0.85–1.20), white-balance refinement measured
on neutral **scene** pixels only (capped at ±5%, half strength), filmic luma curve (S-curve, shadow lift, highlight
shoulder, 2.2% black fade) applied as a luma delta so hue is preserved, restrained saturation (0.90, skin 0.97), subtle
warm/cool split tone, vignette, optional bloom (off), luminance-only sharpening, and fine grain seeded from the input
hash.
**Garment-aware:** the scene gets the creative grade. The garment gets exposure plus half the tone curve only (no WB,
saturation or split tone), blended through a feathered cloth mask. A **colour guard** measures the mean Lab of each
dominant raw garment colour (share of 10% or more) before and after, using the QA's lighting-tolerant distance. If the
worst cluster exceeds `AESTHETIC_MAX_GARMENT_DELTA_E` (3.0), the garment layer is bisected back towards the raw pixels.
With no reliable mask it runs `safe_global` (the constrained grade everywhere).
**Versioning:** the raw candidate is never touched. The derived PNG and a 1080×1350 Instagram JPEG (crop keeps the
garment in frame) go to `ws/{ws}/finished/...`. The artifact identity is input sha + `exclusive-v1` + params hash +
`aesthetic-engine-v1` + `cloth-seg-v1`. Output is byte-identical on re-run.

### Flags (all default `false`)
`VISION_OPENCLIP_ENABLED`, `VISION_SIGLIP_ENABLED`, `VISION_DINOV2_ENABLED`, `VISION_FASHION_ENABLED`,
`VISION_SAM_ENABLED`, `VISION_GROUNDING_DINO_ENABLED`, `FIDELITY_V2_ENABLED`, `RETRIEVAL_EXPERIMENT_ENABLED`
(reserved; nothing reads it, and retrieval may not touch paid generation), `AESTHETIC_FINISHING_ENABLED`, plus
`VISION_DEVICE`, `VISION_MODEL_DIR`, `AESTHETIC_MAX_GARMENT_DELTA_E`.

## 3. Results

### Fidelity models (OpenCLIP, SigLIP2, DINOv2, fashion, SAM, Grounding DINO, combinations, retrieval)
**Not run: there are no labelled pairs.** No correlation, AUROC, latency, VRAM or MLflow numbers exist for them, and
none are claimed. Model revisions are recorded automatically on first load. The catalog requests `main` and stores
the resolved commit.

### EXCLUSIVE V1 (measured)
`scripts/measure_exclusive.py` on the 11 real photographs in `app/ai/style_library/images` (people wearing clothes;
studio, street, golden hour, flash, film). These are **not** ShowPic generations: the dev outputs were not available.
CPU: Intel i7-9750H, Docker VM, with the full test suite running at the same time, so timings are pessimistic.

| | Result |
|---|---|
| Images / garment-aware / safe_global | 11 / 10 / 1 (no cloth mask on one back view) |
| Within garment limit (weighted ΔE ≤ 3.0) | 11 / 11 |
| Max garment hue shift | 0.04° protected; 1.3° unprotected |
| Garment weighted ΔE, median | 2.99 protected vs 3.27 unprotected; worst unprotected 5.40 (red studio) |
| Guard engaged (garment grade < 100%) | 5 / 11 |
| Finish time p50 / max | 4.7 s / 9.2 s warm (39.8 s cold first image) |
| Cloth segmentation p50 | 23 s on this contended CPU (the same model production QA already runs) |

What this shows: on real photos the colour budget goes on **lightness** (exposure and tone), not hue. The grade
never produced cream→yellow or blue→teal style hue drift, even unprotected. The guard is what holds the garment
within 3.0 on contrast-heavy images. Human aesthetic evaluation has **not** been done: the contact sheets
(raw / unprotected / EXCLUSIVE) are for that. Finishing is too slow for anything synchronous. It runs off the critical
path, and the obvious speed-ups are guard bisection at reduced resolution and grading at export size.

## 4. Tests
`backend/tests/test_phase2_vision.py`: 49 tests. 42 DB-free tests: registry (flag-off, single load across 8 threads,
failure isolation, capability errors, catalog flags/keys, embedding dims), artifact identity (determinism,
sensitivity to revision/preprocessing/model/dims/precision/feature, unpinned refusal, 60-char fit, vector tamper
detection), metrics on known values, alignment-free correspondence, texture, crop neutralisation, signal failure
isolation, rated-benchmark validation (blinding, intents, duplicate raters, mixed versions, split leakage),
end-to-end `evaluate_signals` with a fake model, EXCLUSIVE determinism, input immutability, cream/blue/red/black
protection, guard, protected-vs-unprotected, safe mode, Instagram crop. 7 DB tests: workspace-isolated vector
artifacts, production path unchanged with flags off, finishing artifact plus raw preservation, finishing failure
isolation, shadow scores and vectors on attempt and garment with source-embedding reuse, model failure → partial,
unpinned → no vectors.

## 5. What ships / stays experimental / deferred
- **Can ship (off by default):** registry, artifact contracts, benchmark V1 schema and evaluator, metrics, flags.
- **Experimental:** EXCLUSIVE V1 (needs human visual evaluation on real ShowPic outputs and a latency pass before
  `AESTHETIC_FINISHING_ENABLED` is turned on; it is not yet exposed in the API/UI), shadow fidelity (only once
  pinned models exist).
- **Deferred until data exists (stop condition):** 2B embedding benchmark, 2C SAM/Grounding DINO adapters and
  segmentation benchmark, 2D Fidelity QA V2, 2E retrieval, 2F generation A/B.

## 6. Next step (Person 1 first)
1. Collect and blind-rate the V1 set: about 100 garments × 4 candidates, covering the category, colour, pattern,
   logo, print and material mix in brief section 9. Use 2 raters on at least the challenge and severe cases.
   Generated images must come from the attempt lineage (`generation_attempts.candidate_key`) so each source/generated
   pair is exact.
2. Run `split`, then `evaluate` (current-QA baseline), then `signals --signals current_qa,texture`, and log to
   MLflow `fidelity/current-qa-v1`.
3. Build a vision image with `requirements-vision.txt`, then run `signals` for `openclip`, `siglip2`, `dinov2`,
   `dinov2reg` and `fashion`, one MLflow experiment each. Only a signal with a **credible paired AUROC delta** over
   `qa_score` moves to 2C/2D.
