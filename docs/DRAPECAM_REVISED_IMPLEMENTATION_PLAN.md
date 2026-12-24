# DRAPECAM Revised Implementation Plan

**Basis:** evidence in `DRAPECAM_CURRENT_STATE_AUDIT.md` and `DRAPECAM_IMAGE_HALLUCINATION_AUDIT.md`  
**Planning baseline:** `ref/newidea` @ `1ce5b4a94da842e09e4a02eab92cb8cf26c9fa0a`, 2026-12-24  
**Status:** proposal only. No application change, flag activation, provider call or feature removal has been performed.  
**Revision:** 2026-12-24, product-requirement addendum (approved with mandatory amendments). Adds multi-category envelopes, controlled complementary clothing, framing/visibility intelligence, reference-relative photographic QA, canonical-vs-export separation, rights eligibility, phase acceptance criteria and the revised three-person ownership (Person 3 owns visual intelligence, garment fidelity, photographic quality, masked finishing and human benchmark evaluation).  
**Labels:** EXISTING / PROPOSED / MEASURED / UNVERIFIED as defined in `DRAPECAM_CURRENT_STATE_AUDIT.md`. Everything in this plan is PROPOSED unless labelled otherwise.

## 1. Product contract

Drapecam is a **reference-locked fashion photography system**, not a general image generator. It transfers a customer's uploaded garment onto an existing, rights-cleared library photograph and changes nothing else that the rules do not explicitly permit.

The only customer workflow to optimize is:

> Upload product -> garment analysis (while the customer browses) -> select a compatible library photograph -> masked garment transfer (+ optional rule-permitted complementary coordination) -> canonical composite -> mandatory identity, preservation and photographic QA -> review verified result -> download Instagram-ready export.

The selected library photograph is the sole authority for: model identity, face, expression, hair style and colour, skin tone, body proportions, pose, visible body regions, camera angle and perspective, background, composition, framing, lighting and photographic tone.

For the canonical lossless composite:

1. Pixels outside the approved editable garment region and its contained feather band must be byte-equal to the colour-managed library master.
2. Protected regions and occluders always override editable regions.
3. The provider produces a candidate garment edit; it never owns the final protected pixels.
4. Incompatible garment-template pairs are refused before credits or provider calls.
5. A failed or unknown mandatory gate cannot be kept, downloaded or described as accurate.
6. Aesthetic finishing cannot change protected pixels and cannot worsen calibrated garment colour.
7. Customer controls for identity, pose, camera, background, light and custom prompts are outside the product.
8. **No invention or extension.** The canvas, crop, framing, view direction and pose are copied from the master. No outpainting, zoom, camera rotation, pose change or scene reconstruction. A product that cannot be shown meaningfully within the template's visible regions is refused before generation.
9. **Coverage-only envelopes.** Each garment category has an editable envelope per template. An envelope may cover pixels with garment but never uncover what the original clothing hides (no invented arms, legs, torso or background). Coverage-reducing pairs are refused.
10. **Complementary clothing is kept by default.** A complementary slot changes only when a versioned coordination rule permits it for that (category, template, slot), within a plain, unbranded, pattern-free palette, and the change is recorded with the rule ID.
11. **Canonical verification precedes export.** Every mandatory gate runs on the lossless sRGB canonical composite at master resolution. Resizing, watermarking, compression and format conversion happen afterwards, from the verified composite, by versioned deterministic recipes checked for provenance.
12. **Identity and aesthetics are separate.** Garment identity QA (colour, silhouette, print, logo, text, texture, material, construction) and photographic aesthetic QA (tone, grain, noise, sharpness, seams, shadows, relative to the template's reference profile) are separate gate families with separate results; neither can compensate for the other.
13. **Unknown is never pass.** Any mandatory gate returning `unknown` yields `review_required` (not keepable or downloadable until a human reviewer records a pass) or `failed`.
14. **Rights are mandatory.** A template is production-eligible only with documented source, commercial licence, signed model release covering AI-assisted garment alteration, and a content hash binding them to the exact master. Ineligible templates are usable only in internal synthetic tests.
15. **Bad references are retired, not corrected.** A template whose measured profile is too noisy, heavily graded or otherwise off-aesthetic is retired or replaced. Protected pixels are never "fixed".

No plan promises perfect garment reproduction or zero hallucinations, and no plan relies on prompt engineering as a guarantee. The design makes protected pixels deterministic, refuses impossible requests, and measures remaining garment risk inside the editable envelope.

## 2. Minimum architecture

Keep the current platform shell. Add three narrow bounded subsystems; do not force a broad repository rewrite.

```mermaid
flowchart LR
    subgraph P1[Person 1 — Library, rights and preprocessing]
      M[Rights/release manifest]
      T[sRGB master + thumbnail]
      V[Visibility records]
      MK[Envelopes + target/complementary/protected/occluder masks]
      C[Compatibility + coordination rules]
      D[POC dataset assembly]
      M --> T --> V --> MK --> C
    end

    subgraph P2[Person 2 — Controlled generation]
      API[Locked request contract]
      E[Provider candidate edit]
      CP[Deterministic composite]
      OR[Retry/orchestration]
      X[Preview/export/API]
      API --> E --> CP --> OR --> X
    end
    note1[Export derivatives made only from verified canonical composite]
    X --- note1

    subgraph P3[Person 3 — Visual intelligence, fidelity and photographic quality]
      GA[Garment analysis]
      CM[ICC -> canonical sRGB]
      RP[Reference profile metrics]
      PR[Protected pixel gate]
      GQ[Garment identity gates]
      PQ[Photographic gates vs profile]
      FN[Masked finishing + re-QA]
      HB[Human benchmark evaluation]
      GA --> GQ
      CM --> PR --> GQ --> PQ --> FN
      RP --> PQ
      HB -.calibrates.-> GQ
    end

    C --> API
    GA --> C
    MK --> CP
    RP -.metric code used offline by.-> T
    CM --> API
    CP --> PR
    D --> HB
    FN --> X
```

### Stable contracts

Freeze these versioned data contracts before parallel implementation:

- `TemplateManifest`: immutable `template_id`, version, master/thumbnail hashes, dimensions, ICC status, rights/release references and `production_eligible`, mask hashes, `VisibilityRecord`, `ReferenceProfile` hash, retirement status.
- `VisibilityRecord`: human-verified visible body regions (head, neck, torso, upper arms, forearms, hands, hips, thighs, knees, calves, feet), framing class (`head_shoulders|half|three_quarter|full|lower_body`), view (`front|three_quarter|side|back`), pose class (`standing|walking|seated|lying`), current clothing per slot with sleeve length and hem length, occluders (hands, hair, bags, props), and the slots present in frame (`upper_inner|upper_outer|lower|full|footwear`).
- `MaskBundle`: exact master grid; per-category **editable envelopes** (coverage-only), `target[slot]` and `complementary[slot]` masks (disjoint), protected, face, hair, skin, hands, occluders and feather band; precedence protected > occluder > target > complementary; validation that the feather band lies inside the editable union.
- `CompatibilityDecision`: `allow|refuse`, stable reason codes (e.g. `slot_not_visible`, `would_uncover_body`, `view_mismatch_print`, `framing_too_tight`, `template_not_eligible`), envelope ID, permitted complementary slots with rule IDs.
- `CoordinationRule`: versioned (category, template, slot) -> `keep|may_change`, allowed palette, forbidden content (text, logos, patterns, accessories), justification.
- `GarmentAsset`: immutable garment ID/version, canonical sRGB hash, views, category and sub-attributes (sleeve, length, fit, hood, closure), colour references, print/logo/text presence and locations, texture statistics, customer-confirmed critical details, segmentation/crop, per-attribute source (`measured|declared|confirmed`).
- `ReferenceProfile`: per template version, measured WB/temperature/tint, exposure, contrast, highlight/shadow/black levels, fade, saturation/vibrance, dynamic range, grain/noise estimate, sharpness, all as regional statistics with metric version.
- `GenerationRequestV1`: template/garment versions, prompt version, ordered inputs, mask hash, provider/model/size/quality, idempotency/trace ID.
- `GenerationCandidate`: raw provider hash, request/provider IDs, cost/latency, candidate image and mask provenance.
- `CompositeResult`: canonical lossless sRGB composite at master dimensions, changed-pixel bounds per slot, protected hash/diff. Export derivatives are a separate `ExportRecord` (source composite hash, recipe ID/version, derivative hash, purpose `preview|display|instagram|download`).
- `QualityReportV1`: per-gate `pass|fail|unknown` in two families (`identity`, `photographic`) plus `preservation`, critical reason codes, measurements, threshold version, stage (`candidate|composite|finished`) and target (`target_garment|complementary_slot`).
- `AcceptanceDecision`: `verified|review_required|rejected`; any mandatory `unknown` -> `review_required` or `rejected`, never `verified`. Only `verified` is keepable/downloadable in locked mode.

Use synthetic fixtures and fake providers for every contract. No developer should need a paid call or another person's unfinished branch to run unit/contract tests.

## 3. Keep / improve / disable / remove / defer

| Capability | Decision | Reason / timing |
|---|---|---|
| Auth, workspace isolation, storage proxy | KEEP | Proven platform value and security boundary |
| Credits/spend records | KEEP / IMPROVE | Retain; capture only accepted policy must be explicitly decided |
| Output attempts, costs, timings, hashes | KEEP / IMPROVE | Required for POC; complete reference/mask provenance |
| Preview/display protection and clean downloads | KEEP | Preserve; validate profiles and production watermark flags |
| Garment input checks/moderation | KEEP / IMPROVE | Add colour management and compatibility; do not call it garment fidelity |
| 11-photo style library | IMPROVE | Re-license/release, re-curate tone, convert to immutable template masters with visible derivatives |
| Current prompt-only photoshoot | DISABLE behind locked flag after POC | It cannot meet preservation contract |
| Current colour/palette QA | IMPROVE | Keep as one non-critical signal; replace acceptance logic |
| rembg cloth segmentation | KEEP temporarily | Useful baseline; remove from online locked path when known masks/crops suffice |
| Browser demo | SIMPLIFY / ISOLATE | Explicit demo route/build; no silent live fallback |
| Brand models | DISABLE in customer locked flow | Fixed library person makes them unnecessary; retain data initially |
| Look/gender/skin/age/body/hair/vary/copy controls | DISABLE after POC | Contradict fixed-library workflow |
| Camera/light/custom prompt | DISABLE after POC | Contradict immutable photograph |
| Pose/model/angle/scene/colour/enhance/flat-lay/dress tools | DISABLE, verify, later remove | Off-product and high maintenance; keep background removal as internal/ancillary prep |
| Global enhancer | DISABLE in locked flow | Changes protected pixels and can erase fabric detail |
| Dataset export/consent | KEEP / DEFER | Useful for approved benchmarking, not current generation |
| MLflow | DEFER to optional benchmark profile | No data/runs; avoid default operational cost |
| pgvector colour signatures | SIMPLIFY | Retain only if queried; do not call them semantic embeddings |
| Prompt text copying hair/expression/styling/background (`43d923b`) | REMOVE from locked path | Compositor copies these pixels; the prompt invites reconstruction |
| Free-text library `framing`/`tags`/`photography` | IMPROVE | Seed for human-verified `VisibilityRecord`; written photography values become curation notes beside a measured `ReferenceProfile` |
| `grade_stats`, Lab conversion, per-reference profile cache | KEEP / IMPROVE | Basis of `ReferenceProfile`; move cache to content-hash storage shared across workers |
| Category taxonomy (`CATEGORY_REGION`) | IMPROVE | Add hoodie, footwear and sleeve/length/fit/hood attributes; map to envelopes, not to three cloth-seg regions |
| Garment-details confirm step | KEEP | Source of customer-confirmed critical details |
| u2net cloth segmentation | MOVE OFFLINE | Mask seed for human review in library preprocessing; online use only as an output-QA measurement if needed, never as a silent fallback |
| `/shoot` 1.5 s polling | IMPROVE | Use the existing SSE endpoint |
| SAM/SAM2 | DEFER | Not installed; annotation aid only if a mask-labour experiment shows manual + u2net seeding is the bottleneck |
| DINOv2/OpenCLIP/CLIP/SigLIP2/LPIPS/RAG/retrieval | DEFER | No benchmark evidence or installed active implementation; adoption requires a named measured failure (Phase 6) |
| OCR model for text verification | DEFER | Text-bearing garments are `review_required` until an experiment justifies an OCR gate |
| Mobile | DEFER | Extract only after web/API contract and POC pass |
| Scenario/reliability orphan schema | PRESERVE migrations; reconcile code first | Never edit released migrations; cleanup only later via additive migration |

## 4. Safe feature-removal plan

Removal sequence for every item: **disable -> verify production/telemetry/data dependencies -> remove dead code -> clean dependencies -> consider additive database cleanup later**.

| Feature | Reason | Files / APIs | DB / worker / tests / frontend dependencies | Customer/data impact | Risk / rollback | Owner |
|---|---|---|---|---|---|---|
| Look customization | Fixed template owns person | `ShootFlow.tsx`, `studio-api.ts`, `prompts.py`, look-options API | `shoots.look`, resolved-look dataset fields; prompt tests | Existing shoots remain readable | Medium; flag re-enables legacy UI/path | P2 |
| Camera/light/custom prompt | Master owns photography | same flow; `shoots/router.py`, `prompts.py` | snapshots/dataset fields and prompt tests | Existing metadata retained | Medium; admin legacy flag | P2 |
| Brand-model customer flow | Conflicts with fixed person | `modules/brand_models`, frontend selectors, pipeline refs | `brand_models`, refs, tests | Preserve all customer records and old shoot replay | High data sensitivity; hide only first | P2 |
| Seven off-product tools, excluding Enhance | Do not advance target | `ai/tools/*`, tool routes, `/model-shoot/*`, registry | Dress, pose, model, angle, scene, flat-lay and colour jobs; worker path; tool tests; historical outputs | Historical outputs/downloads must stay; retain background removal as an internal utility | High; registry flag and route 410/legacy read-only | P2 |
| Global enhance tool | Violates protected pixels | `tools/processing.py:Enhance`, UI | tool jobs/tests | Existing outputs unaffected | Low after hidden flag | P3 for quality decision, P2 executes registry change |
| Browser implicit mock | Wrong-image risk | `studio-api.ts`, `config/studio.ts` | session/localStorage only | Demo behavior changes | Low; explicit demo route can restore | P2 |
| Scenario/model-reference code/schema | Runtime source absent; off-product | current source absent; migration 0013 tables | released tables may contain unknown prod rows | Unknown until production count/backup | High; no schema deletion until one clean release and additive downgrade-tested migration | P1 |
| Retrieval/vision branch code | Not at HEAD/no evidence | divergent branches only | none at HEAD | none | Avoid merging; no rollback needed | P3 |
| MLflow default service | No current experiment | Compose, `ml/tracking.py`, service | no local artifacts; production unknown | None if profile-only | Low; opt-in profile restores | P2 |
| Saved-look URL storage | Stale URL design | `studio-api.ts`, looks pages | browser localStorage | Export/migrate IDs if real users rely on it | Medium; read old entries during transition | P2 |

No functionality is removed merely because it is disabled. Authentication, credits, security, storage, watermarking, customer data and released migrations are explicitly protected.

## 5. Exact file ownership

There is one primary owner per path. Reviewers may approve but do not commit edits to another owner's path without an explicit ownership-transfer note in the PR. **Default rule: any existing or new path not listed below is owned by P2 until CODEOWNERS is deliberately updated**, eliminating ambiguous shared ownership.

Responsibility split (revised by the addendum amendments):

- **Person 1 — Library, rights and preprocessing:** rights/release records and production eligibility, master colour-managed import (using P3's colour module), visibility records, per-category editable envelopes, target/complementary/protected/occluder masks, compatibility engine and coordination rule tables, offline preprocessing and caches, running P3's profile code offline to store `ReferenceProfile`, schema/migrations, benchmark *dataset assembly* (assets, rights, pairing manifests).
- **Person 2 — Controlled generation and integration:** contracts, reference-locked request, masked provider edit, deterministic compositor, applying coordination decisions, targeted repair and retries, export derivative recipes, provider integration, pipeline/worker/state integration, performance and SSE, backend APIs, web and mobile workflow, CI and operations.
- **Person 3 — Visual intelligence, fidelity and photographic quality:** garment analysis and attribute extraction, ICC/sRGB colour science, reference-profile metric definitions, exact protected-pixel verification, garment identity gates (colour, silhouette, print, logo, text, texture, material, construction), complementary-restraint gates, photographic aesthetic gates, masked corrective finishing, acceptance policy and thresholds, human benchmark evaluation (rating protocol, rater tool, agreement, calibration and held-out reporting).

### Person 1 — Library, rights and preprocessing owner

| Owned path |
|---|
| `backend/app/ai/style_library/**` (legacy assets/loader during migration) |
| `backend/app/modules/style_library/**` except endpoint integration edits proposed through contract to P2 |
| `backend/app/library/**` (new: `manifest.py`, `rights.py`, `visibility.py`, `envelopes.py`, `masks/**`, `compat.py`, `coordination.py` rule tables, `build.py` offline preprocessing) |
| `backend/benchmarks/datasets/**` (new: pair manifests, rights references; no customer/raw data committed) |
| `backend/app/scripts/export_dataset.py` and dataset build scripts |
| `backend/app/modules/datasets/**` |
| `backend/app/db/models.py` |
| `backend/alembic/**` and `backend/alembic.ini` |
| `datasets/**` manifests only |
| `backend/tests/library/**`, `backend/tests/test_style_library*.py`, `backend/tests/test_dataset*.py` |
| `docs/library.md`, `docs/rights.md` |

### Person 2 — Contracts, generation, integration and operations owner

| Owned path |
|---|
| `backend/app/contracts/**` (new) |
| `backend/app/locked/**` (`engine.py`, `prompt.py`, `composite.py`, `apply_coordination.py`, `repair.py`, `export.py`, `experiments/**`); the `quality` subpackage is prohibited |
| `backend/app/ai/providers/**`, `backend/app/ai/router.py`, `backend/app/ai/prompts.py` |
| `backend/app/workers/**` including high-conflict `pipeline.py` (wiring only: it calls P3's analysis/QA APIs) |
| `backend/app/modules/shoots/**`, `garments/router.py`, `files/**`, `auth/**`, `credits/**`, `presets/**`, `brand_models/**`, `admin/**` |
| `backend/app/core/config.py`, `storage.py`, security/session/redis/error/file-token modules |
| `backend/app/main.py` |
| `apps/web/**` and future `apps/mobile/**` |
| `docker-compose*.yml`, `backend/Dockerfile`, web Dockerfile, service deployment files |
| `.github/**`, `CODEOWNERS`, root package/config files, `.env.example`, README/BRAIN docs |
| Existing top-level `docs/DRAPECAM_*` integration documents |
| Integration/provider/pipeline/frontend tests not explicitly assigned to P1/P3 |

### Person 3 — Visual intelligence, fidelity and photographic quality owner

| Owned path |
|---|
| `backend/app/vision/**` (new: `garment_analysis.py`, `attributes.py`) — called by P2's `analyse_Apparel` wiring |
| `backend/app/quality/**` (new: `colour.py`, `reference_profile.py`, `preservation.py`, `garment_identity/**`, `complementary.py`, `photo/**`, `finish.py`, `acceptance.py`, `thresholds/**`) |
| `backend/benchmarks/evaluation/**` (new: rating protocol, blinded rater tool, agreement, calibration, held-out reports) |
| `backend/app/ai/imaging.py` |
| `backend/app/ai/qa.py` |
| `backend/app/ai/fingerprint.py` |
| `backend/app/ai/protection.py` only for image-integrity algorithms; delivery wiring remains proposed via P2 contract |
| `backend/app/ai/tools/processing.py` quality decisions; P2 owns registry/routing changes |
| `backend/app/ml/**` experiment-quality code; P2 owns service operations |
| `backend/tests/vision/**`, `backend/tests/quality/**`, `backend/tests/test_qa.py`, `test_style_match.py`, `test_Apparel_analysis.py`, image-processing fixture tests |
| `docs/quality.md`, `docs/benchmark.md` |

### Files each person must avoid

- **P1 prohibited:** `workers/**`, providers, prompts, `locked/**`, `vision/**`, `quality/**`, `benchmarks/evaluation/**`, `apps/**`, `core/config.py`. P1 imports P3's metric and colour functions; it does not edit them.
- **P2 prohibited:** editing library masters/masks/envelopes/rights manifests/coordination rules, `vision/**`, `quality/**`, QA thresholds, released migrations. P2 proposes schema needs through a contract issue to P1 and gate needs to P3.
- **P3 prohibited:** `workers/**`, providers, routers, web/mobile, migrations/models, library manifests/assets/masks/rules, `benchmarks/datasets/**`.

Cross-boundary change procedure: contract issue -> primary owner changes interface -> consumer updates in a later PR. Never put two owners' unrelated changes into one branch.

Stable interfaces between the three: P1 publishes `TemplateManifest`, `MaskBundle`, `CompatibilityDecision`, `CoordinationRule`; P3 publishes `GarmentAsset` attributes, `ReferenceProfile` metric code, `QualityReportV1`, `AcceptanceDecision`; P2 publishes `GenerationRequestV1`, `GenerationCandidate`, `CompositeResult`, `ExportRecord`. All live in P2's `contracts/**` and change only with three approvals.

## 6. Git, PR and CI rules

### Branches and PRs

- Branch names: `p1/<task-id>-<slug>`, `p2/<task-id>-<slug>`, `p3/<task-id>-<slug>` from the approved baseline.
- One task/contract slice per PR; target <=400 changed non-generated lines, <=20 files. Larger fixture/assets PRs must separate manifest/code from binaries.
- No merges from `feat/front`, `feat/andriod`, `feat/image-acc` or old feature branches. Reimplement/cherry-pick one audited change with provenance.
- Rebase/update against the baseline before review; no merge commits inside feature PRs.
- One primary-owner approval plus one affected-contract consumer approval. Contract changes require all three approvals.
- Merge order is enforced by dependencies in section 9; never parallel-edit the pipeline.

### Required CI

1. Repository hygiene: tracked/untracked generated outputs, secrets patterns, private-master hashes absent from web/deploy output.
2. Python format/lint/type/import checks in the pinned Python 3.12 container.
3. Backend unit and integration tests with ephemeral PostgreSQL/Redis/MinIO; no network/provider calls.
4. Migration checks: exactly one head; upgrade from released baseline; downgrade of newest migration where supported; immutable hashes for released migrations.
5. Ownership validator: changed paths match task owner; generated files exempt only by manifest.
6. Contract/schema snapshot tests and backward compatibility.
7. Locked deterministic suite: mask precedence, composite pixel equality, binding/idempotency and acceptance state.
8. Web lint/typecheck/build/unit/e2e; build from a clean tree and assert it creates no source-tree files/private masters.
9. Flags-default test: locked experimental route off until POC approval; implicit demo/off-product tools off in production build.
10. Dependency/licence/SBOM scan, especially rembg model weights and any future provider/model.

Create `.github/CODEOWNERS` from section 5 but do not rely on it alone; CODEOWNERS cannot enforce task IDs, migration immutability or ownership of generated artifacts. A CI ownership script must read a versioned owner map.

GitHub plan support for required rulesets/code-owner reviews is **unknown**. P2 must inspect repository Settings before committing to protected-branch controls. If the plan lacks them, CI must still fail and a documented release manager must refuse unverified merges.

## 7. Implementation tasks

Every task includes allowed/prohibited files to keep parallel work conflict-free. “Expected improvement” is a measurable engineering outcome, not an invented accuracy percentage. Each phase ends with **exit criteria**: all must hold, with evidence attached to the phase review, before the next dependent phase merges.

### Phase 0 — Stabilization and contracts

| ID / owner / priority | Objective | Allowed / prohibited | Dependencies | Acceptance tests / measurable improvement | Rollback |
|---|---|---|---|---|---|
| S0-P2-01 / P2 / P0 | Select/freeze release baseline; archive divergent branches without merging | Allowed Git/docs only; prohibited app edits | none | Signed baseline SHA; branch disposition table; clean worktree | Revert docs/branch pointer, no code |
| S0-P2-02 / P2 / P0 | Add CI, CODEOWNERS, ownership/migration/clean-build checks; repair current red web validation | Allowed `.github/**`, web generated-config handling and lint fixes, no product behavior; prohibited provider/QA/schema | S0-P2-01 | Typecheck/lint/build/backend tests green in clean CI; no private asset copies; single migration head | Revert CI/fixes independently |
| S0-P2-03 / P2 / P0 | Freeze V1 contracts (section 2, including `VisibilityRecord`, envelopes, `CompatibilityDecision`, `CoordinationRule`, `ReferenceProfile`, `ExportRecord`, `review_required`) and fake provider/template/garment fixtures | `contracts/**`, contract tests; prohibited pipeline/quality/library production code | S0-P2-02; all-person review | Round-trip/schema snapshots; fake produces deterministic candidate; all three approve | Version contract, do not mutate merged V1 |
| S0-P1-01 / P1 / P0 | Reconcile schema/runtime inventory and protect released migrations | Models/migration docs/tests only; prohibited changing existing migrations | S0-P2-02 | One-head/immutability CI; report production row-count queries for orphan tables (0013-0016); no destructive migration | Revert new tests/docs; retain schema |
| S0-P2-04 / P2 / P1 | Baseline performance measurement on the current pipeline with fake provider and, if approved, ≤5 real calls | measurement script/report only | S0-P2-02 | Report per-stage p50/p95 from `OutputAttempt.timings` with run date; every number labelled MEASURED with its source | Delete report |

**Phase 0 exit criteria:** CI green on a clean checkout (backend tests, web typecheck/lint/build, single migration head, ownership check); contracts V1 merged with three approvals; a fake-provider contract test exercises every contract; baseline timing report exists with MEASURED and UNVERIFIED values separated.

### Phase 1 — Library, rights, visibility and masks (hallucination prevention by construction)

| ID / owner / priority | Objective | Allowed / prohibited | Dependencies | Acceptance tests / measurable improvement | Rollback |
|---|---|---|---|---|---|
| P1-01 / P1 / P0 | Rights/release manifest and immutable loader for ≤5 POC templates; `production_eligible` flag | `library/manifest.py,rights.py`, approved assets/manifests/tests; prohibited old pipeline | contracts | Missing licence/release/hash -> `production_eligible=false` and refusal in production mode; thumbnails map to exact masters by hash | Remove unapproved manifest version; assets stay quarantined |
| P1-02 / P1 / P0 | Human-verified `VisibilityRecord` per template (seeded from existing `framing`/`tags`) | `library/visibility.py`, records, tests | P1-01 | 100% of POC templates have every field set; second-person sign-off recorded; schema validation rejects missing fields | Revert record version |
| P1-03 / P1 / P0 | Category envelopes and target/complementary/protected/face/hair/skin/hand/occluder masks (manual annotation, u2net cloth-seg as seed only) | `library/envelopes.py`, `library/masks/**`, contact sheets/tests; prohibited online ML, SAM | P1-02 | Exact master dimensions; target ∩ complementary = ∅; precedence validated; feather ⊂ editable union; coverage-only property checked against current clothing mask; mask hashes recorded; second-person overlay sign-off | Revert mask version |
| P3-01 / P3 / P0 | Garment analysis V1: category/sub-attribute schema (incl. hoodie, footwear, sleeve, length, hood), colour in canonical sRGB, print/logo/text *presence* and location (deterministic: edge density, keypoints, high-contrast blobs), texture statistics, customer confirmation merge | `vision/**`, tests; prohibited workers/router (P2 wires it) | contracts, P3-02 | On a labelled fixture set: every attribute has `measured\|declared\|confirmed` source; presence detectors report false-negative count on labelled fixtures; analysis p95 time MEASURED on worker CPU | Feature flag returns to current `analyse_Apparel` output |
| P3-02 / P3 / P0 | ICC-aware canonical sRGB input/master processing | `quality/colour.py`, imaging adapter/tests; prohibited pipeline | contracts | sRGB/P3/AdobeRGB fixtures canonicalize within declared ΔE00 tolerance; malformed profile -> explicit `unknown` | Adapter off; retain originals |
| P1-04 / P1 / P0 | Compatibility engine + coordination rule tables | `library/compat.py,coordination.py`, tests; prohibited workers | P1-03, P3-01 | Refusal matrix fixtures pass: footwear w/o visible feet, trousers on half-body, front print on back view, short sleeve over long sleeve (`would_uncover_body`), long dress on hip-cropped frame, ineligible template; every refusal has a stable reason code; refusal happens before credit hold and provider call (integration test in P2-04) | Revert rule version |

**Phase 1 exit criteria:** ≤5 templates each with a rights record (or explicitly marked ineligible/internal), signed-off visibility record, full mask bundle passing all precedence/disjointness/coverage tests; compatibility matrix covers every POC (garment, template) pair with allow/refuse and reason; garment analysis returns all contract fields for the six POC garments; ICC fixture suite green.

### Phase 2 — Reference-locked generation, compositing and mandatory gates

| ID / owner / priority | Objective | Allowed / prohibited | Dependencies | Acceptance tests / measurable improvement | Rollback |
|---|---|---|---|---|---|
| P2-01 / P2 / P0 | Deterministic compositor, canonical composite and changed-pixel report per slot | `locked/composite.py`, locked tests; prohibited QA/library | contracts, P1-03 | On synthetic fixtures: 100% protected bytes equal; canvas size equals master; changed pixels ⊂ envelope ∪ permitted complementary masks; composite time MEASURED at master resolution | Locked flag off; revert module |
| P2-02 / P2 / P0 | Approval-gated masked provider experiment (master as base image, envelope mask, garment as reference) | `locked/experiments/**`, experiment doc only | P1-03, P3-02, budget/rights approval | Request IDs/cost/latency/hashes recorded; reports in-mask fidelity and out-of-mask drift (before compositing) per pair; no secrets/images committed | Stop calls; archive sanitized report |
| P2-03 / P2 / P0 | Locked provider adapter, neutral prompt (no identity/hair/expression/background/framing instructions), coordination applied as permitted masks only | providers/base/adapter + `locked/engine.py,prompt.py,apply_coordination.py`; prohibited legacy prompt changes | P2-02, P1-04 | Fake contract green; mask sent; prompt lint test rejects forbidden terms; complementary slots edited only when `CompatibilityDecision` lists them; legacy path unchanged | Flag off / revert adapter fields |
| P3-03 / P3 / P0 | Exact preservation gate on canonical composite | `quality/preservation.py`, tests; prohibited compositor internals | P1-03, P2-01 | Any single protected-pixel change fails; canvas/crop change fails; good composite passes; runtime MEASURED at master resolution | Exact gate cannot be bypassed; threshold-free |
| P3-04 / P3 / P0 | Garment identity gates: CIEDE2000 colour, silhouette vs envelope, print/logo keypoint agreement, text presence, texture/material statistics, construction checklist -> `review_required` | `quality/garment_identity/**`, tests; no new model | P3-01, labelled fixtures | Each seeded critical failure (wrong colour, removed logo, missing print, wrong silhouette, smoothed texture) is `fail` or `review_required`, never `pass`; any measurement error -> `unknown`; per-gate runtime MEASURED | Gates stay experimental until calibration; version rollback |
| P3-05 / P3 / P0 | Complementary restraint gates | `quality/complementary.py`, tests | P1-04 | Seeded added text/logo/pattern/accessory in a complementary slot fails; unchanged slot passes; changed slot without rule = application bug flag | Version rollback |
| P3-06 / P3 / P0 | Acceptance policy: `verified\|review_required\|rejected` from preservation + identity + photographic families | `quality/acceptance.py`, tests | P3-03, P3-04 | Truth-table tests: any mandatory `fail` -> rejected; any mandatory `unknown` -> review_required or rejected; never verified | Version rollback |
| P2-04 / P2 / P0 | Integrate locked branch end-to-end: refusal before credits, analysis during template browsing, masked edit, composite, gates, targeted garment-only repair (≤1), lineage, SSE progress on `/shoot` | pipeline/router/tasks/config one flag + integration tests; prohibited QA internals/schema unless P1 PR | P2-03, P3-03..06 | Binding hashes recorded; refused pairs make 0 provider calls and 0 credit holds; `review_required`/`rejected` cannot keep/download; repair never regenerates protected pixels; no duplicate paid call in crash tests; legacy path intact | Disable locked flag |
| P2-05 / P2 / P1 | Export derivatives from verified canonical composite (preview, display, Instagram, download) with `ExportRecord` | `locked/export.py`, protection wiring, tests | P2-04 | Derivatives produced only from `verified` composites; provenance hashes recorded; watermark never on canonical; no reframing beyond the decided Instagram rule (section 19) | Recipe version rollback |

**Phase 2 exit criteria:** end-to-end fake-provider run where correct IDs are bound, refusal matrix holds before credits, every protected pixel is byte-equal on the canonical composite, each seeded critical garment failure is not `verified`, an unknown gate yields `review_required`, only `verified` outputs produce downloadable exports, and per-stage timings are recorded for every run.

### Phase 3 — Photographic quality and masked finishing

| ID / owner / priority | Objective | Allowed / prohibited | Dependencies | Acceptance tests / measurable improvement | Rollback |
|---|---|---|---|---|---|
| P3-07 / P3 / P1 | `ReferenceProfile` metric code (extends `grade_stats`: WB/temperature/tint, exposure, contrast, highlights/shadows/black level, fade, saturation/vibrance, dynamic range, wavelet grain/noise, sharpness); P1 runs it offline and stores results | `quality/reference_profile.py` (P3); `library/build.py` invocation (P1) | P3-02, P1-01 | Deterministic on repeat (identical output for identical input); profile computed for every POC template; premium-bounds report lists templates to retire | Metric version rollback |
| P3-08 / P3 / P1 | Photographic gates relative to the profile and adjacent master pixels: tone delta, grain/noise match, sharpness match, seam/boundary continuity, blockiness, shadow continuity | `quality/photo/**`, tests | P3-07, composite fixtures | Seeded seam/noise/blur/tone-shift fails; textured knit and grainy-film templates pass; thresholds labelled uncalibrated until POC | Threshold version rollback |
| P3-09 / P3 / P2 | Masked corrective finishing inside editable masks only, then full re-QA | `quality/finish.py`, tests; prohibited global edits | P3-04, P3-08, POC baseline | Protected bytes exact after finishing; garment ΔE00 not worse; photographic gate deltas improve on seeded cases; unfinished composite retained; blind finished-vs-raw result reported | Finish flag off |
| P1-05 / P1 / P1 | Retire/replace templates outside premium bounds | manifests only | P3-07 | Every retirement has a profile report; retired templates refused by compatibility | Restore manifest version |

**Phase 3 exit criteria:** every POC template has a stored profile and an eligible/retired decision; photographic gates catch every seeded artefact class with no false fail on the clean fixture set; finishing never changes protected bytes and never worsens garment ΔE00 on fixtures.

### Phase 4/5 — POC, calibration, then application simplification

| ID / owner / priority | Objective | Allowed / prohibited | Dependencies | Acceptance tests / measurable improvement | Rollback |
|---|---|---|---|---|---|
| P1-06 / P1 / P0 | Assemble POC dataset: ≤5 templates × 6 garments, rights records, pre-registered compatibility and critical details | `benchmarks/datasets/**`; prohibited production code | P2-04, P3-08, approval | Every pair pre-registered before any call; refusals recorded as expected outcomes | Dataset version immutable |
| P3-10 / P3 / P0 | Human benchmark evaluation: blinded rating protocol, rater tool (restore from `3d20b33` only after audit), agreement statistics | `benchmarks/evaluation/**` | P1-06 | Every result has ≥2 independent blind ratings per dimension; agreement reported; disagreements adjudicated without overwriting originals | Rerun on new dataset version |
| P3-11 / P3 / P1 | Calibrate gates on calibration split; report held-out false-pass/false-fail | threshold files/report only | P3-10 | No threshold tuned on held-out; per-gate error table; unknowns reported | Revert threshold version |
| P2-06 / P2 / P1 | Simplify web to master picker (compatible templates only, with refusal reasons) and verified review; mobile follows | web/API integration | POC go, contracts frozen | Target flow e2e; exact thumbnail/master binding; demo isolated; `review_required`/`rejected` blocked from download | UI flag returns legacy flow |
| P2-07 / P2 / P2 | Disable off-product tools/controls and make historical outputs read-only | registry/routes/web; prohibited deletion/schema | P2-06 + telemetry/data review | Production defaults off; old output read/download tests pass | Re-enable feature flag |
| P2-08 / P2 / P3 | Extract/align mobile app | `apps/mobile/**` only | stable web/API release | Expo checks; same workflow; no dev-credit endpoint | Do not ship mobile build |

**Phase 4/5 exit criteria:** POC report with every pair's result, cost, latency, gate outcomes and blind ratings; product owners' pre-declared minimum accepted-pair rate, latency ceiling and cost-per-accepted-image ceiling compared with observed values (with small-sample uncertainty); explicit go/no-go decision recorded.

### Phase 6 — Optional ML

Create a task only if the POC has a named, material residual failure that deterministic gates cannot catch. SAM/SAM2, DINOv2, SigLIP2, OpenCLIP, LPIPS, OCR models, RAG/retrieval and any new generation model stay deferred until then. The task must include a baseline, licence/commercial review, GPU/latency/cost budget, held-out improvement target and removal criterion. Popularity is not justification.

## 8. Dependency graph

```mermaid
flowchart TD
    B[S0 baseline] --> CI[S0 CI]
    CI --> CT[S0 contracts]
    CI --> DB[S0 schema truth]
    CI --> PERF[S0 baseline timings]
    CT --> RM[P1 rights manifest]
    RM --> VR[P1 visibility records]
    VR --> MS[P1 envelopes + masks]
    CT --> ICC[P3 sRGB]
    ICC --> GA[P3 garment analysis]
    MS --> CO[P1 compatibility + coordination]
    GA --> CO
    MS --> CP[P2 compositor]
    MS --> EX[P2 provider experiment]
    ICC --> EX
    EX --> EN[P2 locked engine]
    CO --> EN
    CP --> PG[P3 preservation gate]
    GA --> GQ[P3 identity gates]
    CO --> CQ[P3 complementary gates]
    PG --> AC[P3 acceptance policy]
    GQ --> AC
    CQ --> AC
    EN --> IN[P2 integration]
    AC --> IN
    IN --> XP[P2 exports]
    ICC --> RP[P3 reference profile]
    RP --> PQ[P3 photo gates]
    IN --> PQ
    PQ --> POC[P1 POC dataset]
    POC --> HB[P3 human evaluation]
    HB --> CAL[P3 calibration]
    CAL -->|go| UI[P2 UI simplification]
    UI --> OFF[P2 disable off-product paths]
    CAL --> OPT{Residual measured gap?}
    OPT -->|yes| ML[Optional ML experiment]
```

## 9. Merge order

1. `S0-P2-01` baseline decision.
2. `S0-P2-02` CI/web validation/build privacy.
3. `S0-P2-03` contracts and fakes; `S0-P1-01` schema truth and `S0-P2-04` baseline timings after CI.
4. `P1-01` rights manifest and `P3-02` colour in parallel.
5. `P1-02` visibility records and `P3-01` garment analysis in parallel.
6. `P1-03` envelopes and masks.
7. `P2-01` compositor and `P1-04` compatibility/coordination in parallel.
8. `P2-02` controlled provider experiment.
9. `P2-03`; in parallel `P3-03`, `P3-04`, `P3-05`, then `P3-06`.
10. `P2-04` is the only pipeline integration PR; then `P2-05` exports.
11. `P3-07` (with `P1-05`), `P3-08`.
12. `P1-06` POC dataset, `P3-10` human evaluation, `P3-11` calibration.
13. Go/no-go. Only on go: `P2-06`, `P2-07`; `P3-09` finishing if the POC shows a measured tone gap; mobile later.

## 10. Five-day action plan

### Day 1

- P2 freezes baseline, opens branch-disposition ADR and introduces clean CI skeleton.
- P1 obtains rights/release documentation and nominates no more than five technically compatible masters.
- P3 creates colour/profile, garment-attribute and mask/composite synthetic fixture specifications.

### Day 2

- P2 fixes current web lint/typecheck/build hygiene without product redesign and adds private-asset packaging test.
- P1 writes manifest schema/content hashes, quarantines any unproven asset and drafts visibility records from existing `framing`/`tags`.
- P3 implements/tests canonical sRGB module behind no production path.

### Day 3

- All approve V1 contracts; P2 merges deterministic fake provider and compositor skeleton/tests.
- P1 produces first reviewed visibility record, envelope and mask bundle, plus refusal-matrix examples.
- P3 starts garment analysis V1 (attribute schema, presence detectors) on fixtures.
- P3 produces exact protected-diff gate against synthetic composites.

### Day 4

- P1 completes <=5 reviewed mask bundles, compatibility matrix and coordination rule draft.
- P2 validates master-first/mask request locally with fake and prepares the approval-gated real experiment script/report template.
- P3 builds CIEDE2000 reference tests, seeded critical-failure fixtures (colour, logo, print, texture, silhouette) and the acceptance truth table.

### Day 5

- Run no paid calls unless the team approves rights/data handling and spend cap.
- Demonstrate end-to-end fake path: immutable master -> compatibility decision -> fake candidate -> canonical composite -> exact preservation gate -> verified / review_required decision -> export derivative.
- Review blockers and approve/reject the real provider experiment. No frontend redesign begins.

Five days should produce a deterministic skeleton and evidence package, not a launch-ready generator.

## 11. Two-week roadmap

| Day | Milestone |
|---:|---|
| 1-2 | Baseline, CI, clean build, asset-privacy gate, rights shortlist |
| 3 | Contracts/fakes frozen |
| 4-5 | sRGB, visibility records, envelopes/masks, compatibility, garment analysis V1 and deterministic composite on synthetic fixtures |
| 6 | Approval-gated 2x2 provider experiment or explicit blocked decision |
| 7 | Locked engine adapter and neutral prompt |
| 8 | Preservation, identity, complementary gates and acceptance policy |
| 9 | Pipeline state/lineage/retry integration behind off-by-default flag |
| 10 | Reference profiles, photo gates, exports and POC dry run with fake provider |
| 11-12 | Up to 30 real POC pairs if approved; blind ratings, latency/cost collection |
| 13 | Error analysis and held-out threshold report; compare raw composite vs optional finish only if warranted |
| 14 | Go/no-go provider/product review; authorize or reject UI simplification phase |

If rights, provider approval or labelled garments are late, do not compress validation. End week two with an explicit blocked report rather than fabricated results.

## 12. Proof-of-concept and benchmark strategy

### POC composition

- Up to **5** rights-cleared/released library masters, selected for photographic tone and editable geometry—not style variety.
- Exactly **6** representative garments where possible: solid/light, solid/dark, multicolour print, logo, exact typography, and construction-rich item.
- At most **30 compatible pairs**. Fewer are acceptable if compatibility refuses pairs.
- At most one retry per pair; provider-call ceiling **60** for the POC, plus the smaller capability experiment if separately approved.
- Pre-register template/garment versions, pair compatibility, critical details and expected refusal cases before generation.
- Templates are chosen to cover visibility classes: at least one each of half/three-quarter body, full body front, back view and seated where rights allow. Expected refusals (e.g. trousers on half-body, front print on back view, sleeve-shortening swaps) are scored as **correct refusals**, not failures.
- Garments cover at least one upper (T-shirt or hoodie), one outerwear (jacket) and one lower (trousers/jeans) item. Footwear is excluded until a template shows feet clearly enough for a meaningful envelope. Dresses are included only if a compatible full-body template exists.
- At least two pairs exercise a permitted complementary-slot change and at least two exercise "keep".

### Acceptance rubric defined before generation

| Dimension | Deterministic/automated evidence | Blind human evidence | Hard failure |
|---|---|---|---|
| A. Model preservation | Exact protected-pixel equality; dimensions/hash/mask provenance | Same original photo/person/pose/background | Any protected change outside approved band |
| B. Garment identity | CIEDE2000 plus logo/text/print/component/silhouette gates | Attribute ratings and critical flags | Wrong/missing logo/text/print, garment substitution, incompatible structure or unknown mandatory gate |
| C. Photographic quality | Seam, blur, noise, clipping/oversharpen metrics | Natural/premium/integration rating | Visible seam, obvious AI distortion, unusable blur/noise |
| D. Tone consistency | Protected region exact; garment local WB/exposure delta | Soothing/cohesive without colour misrepresentation | Global tone/protected change or garment colour gate fail |
| E. Reliability/economics | Attempts, latency, cost, failures, peak resources | N/A | Missing lineage, duplicate paid call, unbounded cost |
| F. Complementary clothing | Changed-slot record, restraint gates | Coordinated vs distracting; any invented branding | Unpermitted slot change, text/logo/pattern/accessory added |
| G. Framing | Canvas/crop equality, refusal correctness | Same framing as template | Any extension, reframing or invented body region |

The exact protected-pixel gate is zero-tolerance by definition. Do **not** pre-invent a minimum commercial pair success percentage. Before calls, product owners must state the minimum accepted-pair rate and cost/latency ceilings that make the business viable. Report the observed rate with its small-sample uncertainty; do not generalize from 30 pairs.

### Calibration and held-out discipline

- Partition by garment and template so no exact asset crosses calibration/held-out when the dataset later grows.
- POC is feasibility/error discovery, not a definitive accuracy estimate.
- Human raters see randomized outputs without provider/condition labels and record per-attribute critical flags before an overall preference.
- Report agreement; adjudicate disagreements without silently replacing original labels.
- Expand to 150 pairs only after POC go, rights coverage and fixed acceptance criteria.
- Synthetic tests validate mechanics; only rights-cleared real pairs measure product feasibility.

## 13. Performance and budget requirements

### Measured today (MEASURED)

- Cloth segmentation: ~1.2 GB extra RAM per run; concurrent runs slower than sequential; four concurrent runs OOM-killed on a 5.7 GB VM (developer measurement, 2026-12-23).
- Nothing else. No end-to-end, provider, QA, first-preview or cost-per-accepted-image number has been measured in this audit (current-state audit section 15.4). The "~35 s per provider call" config comment is UNVERIFIED.

### Already in the merged code (EXISTING)

Parallel images per shoot (4), one retry only below threshold, one segmentation at a time, garment fetched once per worker, per-process reference-profile cache, configurable provider input size, streamed partial frames (off by default), SSE endpoint (not used by `/shoot`), single `worker` container with four queues. Phase-1 outbox/lease/versioned-artifact work is schema-only (current-state audit section 15.3).

### Proposed design (PROPOSED)

- **Offline library preprocessing:** masks, envelopes, visibility records, compatibility tables, reference profiles and canonical sRGB masters computed once per template version and cached by content hash in object storage, shared across workers. No online human parsing or cloth segmentation on templates.
- **Analysis during browsing:** garment analysis starts on upload and completes while the customer picks a template; the picker shows only compatible templates.
- **Single-pass controlled edit:** one masked provider call covers the target and any permitted complementary slots.
- **Targeted repair:** a failed identity gate triggers at most one garment-only re-edit inside the target mask; never a full-image retry. Protected pixels are re-copied by the compositor regardless.
- **Lightweight mandatory QA:** preservation gate is a byte comparison over the protected mask; identity gates run on the garment crop only; heavy photographic analysis uses precomputed template statistics.
- **Background verification:** only non-mandatory diagnostics may run after the result is shown; nothing mandatory is deferred. An output is not keepable or downloadable until every mandatory gate has completed.
- **Worker separation:** generation (I/O-bound, threads) and QA/compositing (CPU-bound, bounded processes) on separate queues/pools; revisit the reverted pool split with measurements.
- **SSE on `/shoot`:** stages `analysing -> compatible -> generating -> compositing -> verifying -> verified|review_required|rejected`.

### Proposed targets (to be confirmed by S0-P2-04 and POC; not measurements)

- Compatibility decision and template picker filtering: under 200 ms p95 server time (rule lookup only).
- Canonical composite + preservation gate at master resolution: under 1 s p95 on worker CPU.
- Identity + photographic gates: under 3 s p95 on worker CPU, excluding any human review.
- End-to-end time to verified result: provider latency plus under 5 s of our own processing p95.

These are engineering targets for discussion. Each will be replaced by a MEASURED value or revised.

### Instrument before optimizing

Record upload, queue, analysis, compatibility, input prep, provider, compositing, each QA gate, finishing, export, total/first-visible, retry, tokens/cost, CPU time, peak RSS, storage bytes and cache hit/miss per attempt. Use current `OutputAttempt`/`ProviderCall` scaffolding rather than a new telemetry platform.

### Approval budgets

- Repository/local fake/synthetic work: no provider budget.
- Capability experiment: propose a **hard authorization cap of USD 10**, not an expected spend.
- <=30-pair POC with <=60 provider calls: propose a **hard authorization cap of USD 20**, separate from the experiment.
- The adapter's embedded price constants are not reliable procurement evidence. Verify current provider pricing immediately before approval and use actual response usage/cost records.
- Any alternative VTON API/GPU trial needs a separate cap, commercial licence/data-retention review and the same pair set. No model installation is authorized by this plan.

## 14. Rollback strategy

1. All locked behavior is behind one off-by-default production flag until POC go and release approval.
2. Legacy read paths and historical outputs remain intact during rollout.
3. Version contracts, manifests, masks, thresholds and prompts; never mutate a version used by an accepted output.
4. Every output records versions/hashes so rollback selects an earlier complete bundle, not a mixture.
5. Provider/finish/quality changes roll back by configuration to an approved version; deterministic preservation remains mandatory.
6. UI/tool disabling uses flags first; code deletion occurs only after one clean release and telemetry/data review.
7. Released migrations are never edited. Schema cleanup is an additive migration with backup, row-count review and tested downgrade.
8. On locked-path incident: disable flag, stop new locked jobs, keep downloads for already verified immutable outputs, preserve evidence and refund/release credits according to existing ledger semantics.

## 15. Remaining blockers

1. Rights, source provenance and commercial model releases for the 11 current library photos are absent.
2. No approved <=5-template POC shortlist or six-garment labelled set exists.
3. No current provider capability result exists; paid calls require explicit approval.
4. Backend dependencies are unavailable on the host and all expected local service ports are closed; CI/runtime baseline is not green.
5. Current web typecheck/lint/build fails, and a prior clean-build investigation found byte-identical private-asset copies outside the source directory. Reproduction and packaging cause remain release blockers.
6. Production environment flags, deployed migration head, row counts, artifacts and customer usage are unknown.
7. GitHub plan/ruleset capability is unknown.
8. rembg package/model-weight commercial licensing and supply-chain record are not documented.
9. Product owners have not set a minimum POC accepted-pair rate, latency ceiling or cost-per-accepted-image ceiling.
10. Credit policy for rejected/unverified locked candidates needs an explicit business decision.
11. Local configuration currently has a real provider key present, visible preview watermarking off and `QA_REVIEW_THRESHOLD=0.0`; production values and key validity remain unknown and must be validated without logging secrets.
12. No current template has a human-verified visibility record or any mask; the 11 library entries carry free-text framing only.
13. Whether the current provider's masked edit keeps in-mask garment fidelity and respects the base image well enough is untested (P2-02 needs approval).
14. Phase-1 reliability runtime (outbox, leases, versioned artifacts, upload intents, credit state) and Phase 2A/2B benchmark/rater code are absent from the merged branch; restoring any of it needs an audit of the backup branch, not a merge.
15. No human raters or rating time is allocated for the POC evaluation (P3-10).
16. Workspace `ml_consent` scope for benchmark use of customer garments is unconfirmed; the POC uses only rights-cleared, team-owned garments until it is.

## 16. Immediate ownership summary

- **Person 1 next:** prove rights for ≤5 templates (or mark them internal-only), create immutable colour-managed template records, human-verified visibility records, category envelopes, target/complementary/protected/occluder masks, compatibility and coordination rules; assemble the POC dataset. Avoid pipeline, provider, web, vision and quality code.
- **Person 2 next:** freeze baseline/contracts, make CI clean, record baseline timings, isolate demo, implement fake-driven deterministic compositor, prepare the masked provider experiment, then the single integration PR, exports and SSE on `/shoot`. Avoid library assets/masks/rules, vision/quality internals and released migrations.
- **Person 3 next:** implement canonical sRGB, garment analysis V1, exact preservation gate, garment identity and complementary gates, acceptance policy, reference-profile metrics and photographic gates; own the human evaluation protocol and calibration. Avoid pipeline/provider/router/web/migrations/library assets.

## 17. Existing vs proposed vs measured vs unverified (summary)

- **EXISTING and reused:** platform shell (auth, credits, storage, previews, clean downloads, lineage/timings), moderation and input checks, garment-details confirmation step, `grade_stats`, colour helpers, cloth segmentation (moved offline), SSE endpoint, generation-speed settings.
- **PROPOSED:** everything in sections 1-2 not listed above: visibility records, envelopes, masks, compatibility/coordination, masked edit, compositor, canonical/export split, identity/complementary/photographic gates, acceptance policy, reference profiles, masked finishing, human evaluation, performance targets.
- **MEASURED:** segmentation memory/concurrency (2026-12-23); stale-credential 401s (2026-12-21); static asset/mask/rights counts at `1ce5b4a`.
- **UNVERIFIED:** provider latency, end-to-end latency, cost per accepted image, success/hallucination rates, masked-edit quality of the current provider, production configuration, the written photography values in `library.json`.

## 18. Smallest viable architecture: why no new model is needed yet

- Masks and envelopes for ≤5 fixed templates are cheaper to annotate by hand (with u2net seeding) than to automate; SAM is deferred until mask labour is measured as the bottleneck.
- Preservation, framing and complementary containment are guaranteed by compositing and refusal, not by recognition models.
- Garment identity V1 uses CIEDE2000, mask geometry, OpenCV keypoints and wavelet/texture statistics, all from dependencies already installed (`opencv-python-headless`, `PyWavelets`, `numpy`, `pillow`). Text and construction details are `review_required` until an experiment justifies more.
- Photographic gates compare against precomputed template statistics; no learned aesthetic model.

## 19. Unresolved architectural decisions

These need a product/engineering decision before the dependent task starts. Each has a recommended default.

1. **Who reviews `review_required` outputs, and how fast?** Internal reviewer queue vs customer-facing "needs review" state vs automatic reject after a timeout. Default: internal queue, auto-reject after a set SLA, no credit capture until verified. Blocks P2-04 and P3-06.
2. **Credit policy for refused, rejected and review-required outputs.** Default: refusals cost nothing; rejected outputs release the hold; review-required holds until decision. Blocks P2-04.
3. **Instagram export aspect.** Masters are mixed-aspect; Instagram feed accepts 4:5 to 1.91:1. Options: export at native aspect when within range; centre-safe crop only if it keeps every target-garment pixel and stays within the template's declared safe crop; padding never. Default: native aspect where valid, else P1-defined per-template safe crop. Blocks P2-05.
4. **Provider and mask format.** Depends on P2-02 results: whether the provider honours the base image and mask, required mask polarity/feathering, and output size vs master size (resampling the candidate to master grid inside the envelope only).
5. **Feather/blend band rule.** Width per category and whether any non-envelope pixel may ever be blended. Default: blending strictly inside the envelope; protected bytes untouched. Blocks P2-01/P3-03.
6. **Coordination palette and trigger.** When a complementary change is "justified" (rule-only vs a measured colour-clash score) and which palette is allowed. Default: rule-only, small neutral palette, keep otherwise. Blocks P1-04/P2-03.
7. **Silhouette tolerance for coverage-only envelopes.** How much smaller than the original garment a new garment may be before the pair is refused for `would_uncover_body`. Default: only within the feather band. Blocks P1-03/P1-04.
8. **Canonical master resolution and bit depth.** 8-bit sRGB PNG at master resolution vs 16-bit working space. Default: 8-bit sRGB PNG, matching the source masters. Blocks P3-02/P2-01.
9. **Reference-profile premium bounds.** Who signs off the bounds that retire templates (e.g. fisheye, heavy flash, strong grade in the current 11). Product/art-direction decision. Blocks P1-05.
10. **Worker topology.** Whether to restore separate pools (reverted) and the CPU/RAM budget for QA workers; decide after S0-P2-04 measurements.
11. **Fate of schema-only Phase-1 tables and off-branch Phase 2A/2B code.** Re-implement against the contracts vs leave unused. Default: leave schema untouched; re-implement only what P2-04 and P3-10 need.

## Final recommendation

Proceed incrementally. Preserve the platform shell, freeze contracts, build visibility records, envelopes and masks for a few rights-cleared templates, prove deterministic preservation and correct refusal, then measure the current provider on a small POC. Do not merge divergent vision/mobile branches, install more models, redesign the frontend or delete legacy data until that proof supports the next decision.
