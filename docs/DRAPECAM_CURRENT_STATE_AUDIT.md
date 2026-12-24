# DRAPECAM Current-State Audit

**Audit date:** 2026-12-24  
**Audited branch:** `ref/newidea`  
**Audited commit:** `1ce5b4a94da842e09e4a02eab92cb8cf26c9fa0a`  
**Scope:** repository, local configuration, static runtime trace, safe local checks, tracked assets, sanitized local logs, migrations, branch history and current official provider documentation. No application code, schema, dependency, flag or infrastructure was changed; no paid provider call was made.
**Revision:** 2026-12-24, product-requirement addendum. Section 15 audits the merged code against the addendum (multi-category support, complementary clothing, framing/visibility, photographic quality, hallucination prevention, performance, three-person ownership). Sections 1-14 are unchanged except where marked.

## Evidence conventions

- **Verified working** means current representative execution passed, not merely that code exists.
- **Implemented but unverified** means an executable path exists but could not be run in this audit.
- **Direct evidence** is current code, configuration or command output. Commit messages and old plans are historical claims.
- Production data, production flags, customer images, provider behavior and GitHub repository settings were unavailable. They are **unknown**, not assumed healthy.
- Local `.env` values are reported only as safe booleans or non-secret settings. No secret value is reproduced.

Every claim in the addendum sections uses one of four labels:

- **EXISTING**: code present at the audited commit (whether or not it was executed).
- **PROPOSED**: design for future work. Nothing labelled proposed exists in the repository.
- **MEASURED**: a number from a recorded execution, with its date and source.
- **UNVERIFIED**: an assumption, estimate, code comment or historical claim that no execution in this audit confirms.

## Executive summary

The application is not currently a reference-locked fashion-photography system. It is a broad AI image studio whose active photoshoot path sends the garment first and the library photograph last to an unmasked whole-image edit. The prompt explicitly asks for a different adult and different face, then asks the provider to recreate the reference pose, camera, location, light, grade, grain and optionally hair, expression, styling and background. The provider's returned frame becomes the output without original-pixel compositing. Face, hair, pose, body, background and lighting therefore have no technical preservation guarantee.

The platform shell is salvageable: workspace isolation, authentication, credits, upload/storage controls, output lineage, preview/display protection, metadata-cleaned downloads, queues, spend tracking and dataset-consent scaffolding are substantive. The generation core must be replaced incrementally with a library-base masked-edit path, deterministic original-pixel compositing and mandatory QA gates. A whole-application rewrite is not justified.

Garment QA is not an acceptance gate. It evaluates only colour and a lightness-independent palette histogram inside a detected clothing mask. It cannot detect a wrong logo, text, print, fabric, pocket, button, zipper, sleeve, length, silhouette or construction. A score below the pass threshold becomes `needs_review`, which the API and UI still allow the customer to keep and download. Similar dominant colour can therefore conceal a critically wrong garment.

Wrong images can arise from both generation and application behavior. Provider-driven changes are expected from the unmasked request. Independently, the signed-out browser uses unrelated bundled mock result images and live model-list failures silently return demo models. More seriously, any API 401 clears the token while `ShootFlow` retains its mounted `signedIn` state; a later `createShoot` call selects the browser mock solely because the token is now absent and can return unrelated `MOCK_RESULTS` for a real garment ID. This is a confirmed wrong-image application path, not an AI hallucination. No evidence was found of cross-workspace storage-key collision or output overwrite; storage keys include fresh UUIDs.

A sanitized local investigation log records a separate real runtime failure on 2026-12-21: a four-hour-old worker made two moderation requests with an expired provider credential and received 401 responses after the API container had been recreated. The current task code now classifies that as `analysis_unavailable`, but this proves worker configuration drift can stop garment analysis. It does not prove that the currently configured key is valid.

No real-image benchmark result exists at the audited commit. The tracked style library contains 11 unique files, but its manifest has no source, licence or model-release metadata. Dataset directories contain no export, MLflow artifacts were not found, and the local Docker stack is stopped. Actual success rate, retry rate, latency, GPU/CPU use, cost per accepted image and commercial readiness are unknown.

The prior realignment audit and 23-task three-person plan were found only on backup commit `1b7357c`, not on current HEAD. None of the plan-specific `contracts`, `library`, `locked` or `quality` modules exists on the audited branch. The honest counts are **0/23 implemented plan tasks** and **0/23 verified complete plan tasks**.

## 1. Current Git state

### 1.1 Baseline

| Item | Finding | Evidence |
|---|---|---|
| Current branch | `ref/newidea`, tracking `origin/ref/newidea` | `git status --short --branch` |
| HEAD | `1ce5b4a94da842e09e4a02eab92cb8cf26c9fa0a` (`cmt`) | `git rev-parse HEAD` |
| Initial tree state | Clean | audit start status |
| Remote | `origin` = `evolkun-digital-studio/ShowPic` | `git remote -v` |
| Authors | 67 commits: `evolkun-digital-studio`; 14: `NAVNEET_RAWAT` | `git shortlog -sne --all` |
| Third developer identity | Not present in Git history | same |

The requested three-person ownership model is therefore not represented in commit metadata. Team membership may differ from Git identities, but authorship evidence supports only two identities.

Remote conclusions use the locally cached refs. No `git fetch` was performed because that would mutate Git metadata during the read-only audit; upstream movement after the cached refs is unknown.

### 1.2 Branch disposition

| Branch/tip | Relation to HEAD | Actual interpretation | Action |
|---|---:|---|---|
| `main` / `cf9c4fa` | ancestor | Old baseline; current branch is substantially ahead | Do not reset to it |
| `origin/feat/reference-match` / HEAD | same tip | Merged/current | Baseline only |
| `origin/feat/house-models` | ancestor | Merged rename/model work | No separate merge |
| `origin/feat/ui` | ancestor | Merged UI lineage | No separate merge |
| `origin/feat/front` / `723be6a` | 3 HEAD-only / 15 branch-only commits | Divergent fidelity/scenario/reliability work; portions were reverted | Never merge wholesale; review isolated changes |
| `origin/feat/andriod` / `dc022f6` | 10/11 | Divergent Expo app plus backend/migration changes | Extract mobile-only files later |
| `origin/feat/output-quality` / `6ab2b20` | 34/1 | Old divergent one-commit line | Obsolete; do not merge |
| local `feat/image-acc` / `8fb604b` | 0/18 | Superset containing divergent work and old audit docs | Evidence archive, not integration branch |
| backup `1b7357c` | 1/17 | Contains prior audit/plan and divergent code | Preserve as historical evidence |

### 1.3 Merge, revert and regression history

| Commit | Claim | What current code proves |
|---|---|---|
| `cf9c4fa` | UI merge | Common ancestor only |
| `1abaafa` | `datapipeline/sam-dino` | No SAM/DINO runtime exists at current HEAD |
| `2d4084f` | Revert `feat/front` merge | Scenario/fidelity/reliability source was removed; later migrations remain |
| `ff3627a` / `43d923b` | match reference photography/look | Active prompt now copies reference photography and can copy look, but still generates a new person |
| `9ef34e0` | streamed partials/configurable inputs | Partial-image code and timing fields exist; default activation remains configuration-dependent |
| `723be6a` | privacy/style/cleaning tests | Commit is on divergent branch, not HEAD |
| `1b7357c` | prior audit/implementation plan | Documents are not present at HEAD |

The most important post-merge regression is structural: migrations `0014`-`0016` define reliability fields/tables, but current `backend/app` and `backend/tests` have zero references to `trace_id`, leases, outbox, upload intents, versioned artifacts or generation-attempt tables named by those migrations. Runtime code that motivated the schema was reverted or overwritten.

Migration `0013` creates model-reference/scenario tables, while the current ORM and modules contain no corresponding classes or routes. Released migrations must remain immutable; this is orphan schema, not permission to edit old migration files.

### 1.4 Overlap and conflict hotspots

All-history touch counts identify these shared files as the highest conflict risk:

| File | Approx. commits | Why it conflicts |
|---|---:|---|
| `backend/app/workers/pipeline.py` | 24 | generation, QA, previews, retries, lineage and tools converge here |
| `apps/web/src/lib/api.ts` | 19 | every frontend feature shares API types/client behavior |
| `backend/app/core/config.py` | 17 | flags, model/provider, quality and infrastructure settings |
| `backend/app/modules/shoots/router.py` | 15 | creation, keeping, downloads, redo and tools |
| `backend/app/db/models.py` | 14 | all schema-backed features |
| `apps/web/src/components/studio/StudioShell.tsx` | 14 | shared navigation/tool UI |
| `apps/web/src/lib/studio-api.ts` | 13 | live/mock workflow bridge |
| `apps/web/src/app/globals.css` | 13 | global visual changes |
| `backend/app/ai/prompts.py` | 12 | every photoshoot prompt behavior |

The previous pattern—multiple developers changing the pipeline, models, config, router and shared frontend client in parallel—explains repeated merge conflicts. Section 5 of the revised plan assigns one owner per shared file.

The three most recent first-parent changes also show the merge problem plainly: HEAD changes only one comment in `pipeline.py`; its parent adds migrations 0014-0016 without the runtime consumers; the preceding style commit changes `ShootFlow.tsx`, both frontend API/type layers, prompts, style-library code/data, tools, pipeline and tests in one 585-line cross-boundary change. Large cross-layer commits make review and rollback unreliable.

Current duplicate/conflicting implementations include two customer on-model flows (`/shoot` and generic `/model-shoot/ai-model-tryon`), two unrelated mock systems (browser stock results and backend compositing mock), two frontend API layers (`api.ts` and `studio-api.ts`), and both product-photo border segmentation and generated-output cloth segmentation. The latter two masks serve different inputs but their fallback makes provenance ambiguous. Brand-model/look customization and fixed-library selection are also conflicting product modes, not complementary requirements.

### 1.5 Commit-to-feature map

| Feature family | Merged evidence at HEAD | Separate/divergent evidence | Verdict |
|---|---|---|---|
| House/brand models | `b1df962`, current `modules/brand_models` | Mobile/front variants | Implemented, off-product |
| Output previews/protection | migrations 0008, `protection.py`, `previews.py` | Front tests differ | Implemented, runtime unverified |
| Metadata-clean downloads | migration 0005, cleaner service, `shoots/cleaning.py` | — | Implemented, strong test source exists but not executed here |
| Dataset export/consent | migrations 0009-0012, exporter, admin route, MLflow client | Fidelity benchmark only on divergent branch | Implemented scaffolding, no data/results |
| Style library/reference match | 11 assets, `style_library`, prompt/pipeline integration | Additional privacy tests on `feat/front` | Active but reference-inspired, not locked |
| Reliability/outbox/leases | schema migrations 0014-0016 | source on reverted/divergent line | Overwritten regression/orphan schema |
| SAM/DINO/vision registry | commit claims only | divergent `feat/front` | Not implemented at HEAD |
| Fidelity benchmark/rater | none at HEAD | divergent `feat/front` | Not implemented at HEAD |
| Mobile | none at HEAD | `origin/feat/andriod` | Experimental/unmerged |
| Prior realignment plan | none at HEAD | backup `1b7357c` | Historical claim only |

## 2. Complete feature inventory

Status vocabulary is the user-requested classification. “Tests” describes repository coverage; execution results are in section 11. No major feature is classified **VERIFIED WORKING** because the application stack was unavailable and the existing suites could not be executed; passing static inspection is not promoted to runtime proof.

| Feature | Status / activation | Files and functions | Dependencies / tests | Product contribution, problem, complexity | Action |
|---|---|---|---|---|---|
| Auth and workspace isolation | IMPLEMENTED BUT UNVERIFIED; active when API runs | `modules/auth/router.py`; `core/security.py:create_token,_resolve`; workspace filters across routers | FastAPI, JWT, DB; auth/flow tests | Essential. HS256 secret quality is deployment-dependent; SSE token is in query string. Medium | KEEP / IMPROVE |
| Credits ledger and spend cap | IMPLEMENTED BUT UNVERIFIED; active | `modules/credits/ledger.py`; `shoots/router.py:_check_spend_cap,keep_output`; `pipeline._spend_today` | PostgreSQL advisory/row behavior; flow tests | Essential commercial control. Keep semantics while changing generation. Medium | KEEP |
| Upload signing/proxy | IMPLEMENTED BUT UNVERIFIED; active | `garments.sign_uploads`; `core/storage.py`; `modules/files/router.py` | S3-compatible store, JWT file tokens; `test_files.py` | Essential. Raw outputs fail closed. Medium | KEEP |
| Garment upload/analysis | IMPLEMENTED BUT UNVERIFIED; active | `garments.create_Apparel`; `pipeline.analyse_Apparel`; `imaging.reencode,input_quality,dominant_colours,signature` | Pillow/NumPy/OpenAI moderation; `test_Apparel_analysis.py` | Core input path. No ICC conversion; border mask is fragile. Medium | IMPROVE |
| Garment detail confirmation | PARTIALLY IMPLEMENTED; active | `garments.confirm_Apparel`; `ShootFlow.saveDetails`; `prompts._Apparel_facts` | DB JSON; flow tests | Facts reach prompt, but material/pattern/logo/must-keep do not reach QA. Low | IMPROVE |
| Presets | IMPLEMENTED BUT UNVERIFIED; active | `modules/presets`; `scripts/seed.py` | DB seed | Useful only as internal compatibility/config metadata. Low | SIMPLIFY |
| Style library, 11 photos | IMPLEMENTED BUT UNVERIFIED; active for on-model photos unless `style_id=none` | `ai/style_library/*`; `pipeline.choose_style,provider_inputs`; `modules/style_library/router.py` | Tracked images/JSON; style-library tests | Core assets used incorrectly as style references. No rights/release fields; customer sees proxy tiles. Medium | IMPROVE |
| Brand models | IMPLEMENTED BUT UNVERIFIED; user-accessible through tools | `modules/brand_models`; `pipeline.brand_model_ref`; frontend model grid | DB/storage; reference tests | Conflicts with fixed-library-person objective. Medium | DISABLE, retain data |
| Photoshoot creation | IMPLEMENTED BUT UNVERIFIED; active | `shoots.create_shoot,save_job`; `pipeline.generate_output` | DB/Celery/Redis/storage/provider | Central path, but wrong generation semantics. High | REPLACE INCREMENTALLY |
| Customer on-model entry points | DUPLICATED; both exposed | `/shoot` via `ShootFlow.tsx`; `/model-shoot/ai-model-tryon` via `StudioShell.tsx` and tool jobs | Two frontend/API paths converging on related generation code; flow/tool tests | Splits product behavior and doubles integration surface. High | KEEP `/shoot`; disable legacy tool entry after dependency review |
| OpenAI image adapter | IMPLEMENTED BUT UNVERIFIED; selected when API key nonempty | `ai/providers/openai_provider.py:_edit`; `ai/router.py:route` | `openai==3.66.0`; generation-speed mocks | Multiple images supported in call, no mask/input fidelity/determinism. Medium | IMPROVE |
| Mock backend provider | IMPLEMENTED BUT UNVERIFIED; selected with no API key | `providers/mock.py:MockProvider` | Pillow/NumPy; flow tests | Useful fake. Produces a composite mock, deliberately hue-shifts every fifth nonce. Must be unmistakably non-production. Low | KEEP AS TEST FAKE |
| Browser demo/mock flow | IMPLEMENTED BUT UNVERIFIED; static path is active when no token or mock IDs | `lib/studio-api.ts`; `config/studio.ts:MOCK_RESULTS` | Browser sessionStorage/local assets | Useful demo but can display unrelated images and blur live/demo boundary. Medium | ISOLATE / LABEL |
| Prompt system | IMPLEMENTED BUT UNVERIFIED; active | `ai/prompts.py:build_prompt,style_reference_lines,subject_lines,direction_lines_for` | Prompt-only | Directly conflicts with fixed identity and soothing tone; asks for different face and reference grain/grade. High | REPLACE FOR LOCKED MODE |
| Garment colour/palette QA | IMPLEMENTED BUT UNVERIFIED; active | `ai/qa.py:score,weighted_delta_e`; `imaging.ab_signature` | NumPy/Pillow/rembg; `test_qa.py` | Only weak garment signal; not CIEDE2000, thresholds uncalibrated. Medium | IMPROVE |
| Style-match QA | IMPLEMENTED BUT DISABLED in score by default (`qa_style_weight=0`) | `qa.style_match`; `imaging.grade_stats,luma_histogram` | Cloth mask/NumPy; `test_style_match.py` | Reports reference grade similarity; not preservation. Low | DEFER / replace with protected diff |
| Cloth segmentation | IMPLEMENTED BUT UNVERIFIED; active in photoshoot QA | `imaging._cloth_seg_session,output_Apparel_mask` | rembg, ONNXRuntime, baked `u2net_cloth_seg`; QA tests | Useful baseline but CPU/RAM-heavy and silently falls back. Precomputed template masks can remove online use. Medium | KEEP TEMPORARILY |
| Human/background segmentation | IMPLEMENTED BUT UNVERIFIED; active only in background-removal tool | `tools/processing.py:Background,session` | `u2net_human_seg`, `isnet-general-use` | Ancillary garment-prep value. Medium | KEEP OUTSIDE CORE |
| Protected-region masks | NOT IMPLEMENTED | no active files/functions | none | Mandatory for product. — | IMPLEMENT |
| Face/hair/occluder masks | NOT IMPLEMENTED | no active files/functions | none | Mandatory template preprocessing. — | IMPLEMENT OFFLINE |
| Template compatibility | NOT IMPLEMENTED | no check in `create_shoot` or `choose_style` | none | Current system can be asked to invent impossible coverage. — | IMPLEMENT |
| Masked provider edit | NOT IMPLEMENTED | request dataclass/adapter have no mask | none | Required but not sufficient for exact locking. — | IMPLEMENT / EXPERIMENT |
| Original-pixel compositing | NOT IMPLEMENTED | no photoshoot compositor | none | Required deterministic guarantee. — | IMPLEMENT |
| Protected-pixel verification | NOT IMPLEMENTED | no diff gate | none | Required hard gate. — | IMPLEMENT |
| Retry orchestration | PARTIALLY IMPLEMENTED; active | `pipeline.generate_output`; Celery retries | provider, QA | One QA retry only below .65; .65-.799 not retried. No reason-specific correction. Medium | IMPROVE |
| Preview/display protection | IMPLEMENTED BUT UNVERIFIED; active | `ai/protection.py`; `workers/previews.py`; `storage.presign_get` | Pillow/OpenCV/PyWavelets | Useful security. Local visible watermark is off. Renditions alter pixels by design. High value | KEEP / CONFIGURE |
| Metadata-clean download | IMPLEMENTED BUT UNVERIFIED; active after keep | `shoots/cleaning.py`; `core/cleaner.py`; cleaner service | HTTP/ExifTool; `test_cleaning.py` | Good fail-closed behavior, preserves ICC when present. Medium | KEEP |
| Output/attempt lineage | IMPLEMENTED BUT UNVERIFIED; active | `models.OutputAttempt,ProviderCall`; `pipeline.record_attempt,_record_call` | DB; dataset/generation tests | Valuable benchmark evidence. `generation_meta.references` is empty for photoshoots despite refs being sent. Medium | KEEP / FIX PROVENANCE |
| Dataset export/consent | IMPLEMENTED BUT UNVERIFIED; inactive without opt-in/build | `scripts/export_dataset.py`; `modules/datasets/router.py`; migrations 0009-0012 | PyArrow/DB/Redis; extensive dataset tests | Useful later. No export exists. Medium | KEEP / DEFER |
| MLflow | IMPLEMENTED BUT UNVERIFIED; opt-in client/server, stack stopped | `ml/tracking.py`; `services/mlflow`; Compose | `mlflow-skinny`; dataset-admin tests | Only useful for approved benchmark metadata. Added service complexity. Medium | DEFER / profile-only |
| pgvector embeddings | PARTIALLY IMPLEMENTED; DB columns active | `models` vector columns; `imaging.signature,ab_signature` | pgvector | Stores handcrafted colour histograms, not semantic embeddings/RAG. Low | SIMPLIFY LABELING |
| RAG/retrieval/preference learning | NOT IMPLEMENTED at HEAD | none | none | No demonstrated need. — | DEFER |
| OpenCLIP/CLIP/SigLIP2/DINOv2 | NOT IMPLEMENTED at HEAD | none/import absent | weights/deps absent | No measured contribution. — | DO NOT INSTALL |
| SAM/SAM2/DensePose/pose estimation | NOT IMPLEMENTED at HEAD | none/import absent | weights/deps absent | SAM may help offline annotation only; no online need proven. — | DEFER |
| LPIPS/OCR/logo detector | NOT IMPLEMENTED | none | deps absent | Needed capability, not necessarily these models. Start deterministic OCR/feature fixtures after POC. — | DEFER TO QA PHASE |
| Local recolour tool | IMPLEMENTED BUT UNVERIFIED; exposed | `tools.processing.Colour` | OpenCV/cloth segmentation; tool test | Off-product and can change sold colour if misused. Medium | DISABLE CUSTOMER TOOL |
| Local enhance tool | IMPLEMENTED BUT UNVERIFIED; exposed, local default | `LocalEnhancer`, `Enhance` | OpenCV/scikit-image; tool test | Global denoise/CLAHE/sharpen violates protected-pixel guarantee. Medium | DISABLE IN CORE |
| Six other generative tools | IMPLEMENTED BUT UNVERIFIED; exposed | `ai/tools/generation.py`, registry, `/model-shoot/[tool]` | provider/prompts; per-tool tests | Dress, pose, model, angle, scene and flat-lay modes are off-objective and encourage changes to locked properties. High | DISABLE, then remove |
| Admin homepage/style library | IMPLEMENTED BUT UNVERIFIED; active for admins | `modules/admin`, admin web page, style admin router | DB/storage | Operationally useful. Medium | KEEP |
| Web guided workflow | BROKEN relative to target; runnable only when services available | `app/shoot/ShootFlow.tsx`; `lib/studio-api.ts` | Next/React/API | Requires model choices and proxy scene tiles; lint/typecheck fail. High | SIMPLIFY AFTER POC |
| Saved looks | PARTIALLY IMPLEMENTED; browser-only | `studio-api.ts:getSavedLooks,toggleSavedLook` | localStorage/signed URLs | URLs can expire/stale; no server binding. Low | DEFER / remove from core |
| Mobile app | EXPERIMENTAL, unmerged | only `origin/feat/andriod:apps/mobile` | Expo | API mismatches and branch contamination risk. High | DEFER, extract later |
| Legacy output-quality branch | OBSOLETE; unmerged one-commit line 34 commits behind HEAD | only `origin/feat/output-quality` / `6ab2b20` | historical branch, no current runtime dependency | Reintegrating it would revive stale assumptions and create merge risk. Low product value | DO NOT MERGE |
| CI/CODEOWNERS | NOT IMPLEMENTED | no `.github` workflows/CODEOWNERS | GitHub plan unknown | Required to stop regressions/conflicts. Medium | IMPLEMENT PHASE 0 |

## 3. Current architecture

```mermaid
flowchart TD
    U[Web upload] --> S[Signed storage upload]
    S --> G[Garment/Apparel row]
    G --> A[Celery analyse_Apparel]
    A --> N[EXIF transpose; blind RGB conversion; resize; PNG]
    N --> IQ[Resolution / blur / exposure / moderation]
    IQ --> F[Dominant Lab colours + 64-bin colour signature]
    F --> CS[create_shoot: preset + look + optional style id]
    CS --> W[Celery generate_output]
    W --> L[Load garment + optional brand refs + style photo]
    L --> P[Prompt: new person + copied reference photography/look]
    P --> R[GenerationRequest: garment first, refs after; no mask]
    R --> O[OpenAI images.edit or MockProvider]
    O --> Q[Cloth mask or fallback; colour + palette QA]
    Q -->|score below .65| O2[One extra provider try]
    Q --> B[Best score; ready or needs_review]
    O2 --> B
    B --> PV[Raw provider frame -> preview JPEG + display rendition]
    PV --> ST[Store raw output + attempt/cost/timing metadata]
    ST --> K[Customer may keep ready OR needs_review]
    K --> C[Metadata cleaner makes clean copy]
    C --> D[Download clean full-resolution provider output]
```

There is no library-master base image, editable mask, protected mask, occluder precedence, compositing or protected-region verification in this graph.

## 4. Actual runtime pipeline: upload to download

Latency is “recorded” only where code stores timing; no database was running, so values are unknown. Safe local configuration inspection found a real provider key present, `IMAGE_QUALITY=high`, visible preview watermarking disabled and `QA_REVIEW_THRESHOLD=0.0`; secret values were not read out. The key's validity and production configuration are unknown. The zero local review threshold means `qa_details.low_confidence` is never set for any non-negative score even though results below `.80` still become keepable `needs_review`.

| # | Stage | Active file/function | Input -> output / active configuration | Pixel effect and failure modes |
|---:|---|---|---|---|
| 1 | Garment upload | `garments.sign_uploads`, `create_Apparel` | JPG/PNG/WebP -> storage key + analysing row | Upload unchanged initially; wrong MIME/key or interrupted upload fails |
| 2 | Decode/normalize | `imaging.load,reencode` | bytes -> EXIF-transposed RGB, max side 2048, PNG | **Changes pixels/size**, strips metadata/profile; malformed image fails |
| 3 | ICC handling | `imaging.load` | embedded channels -> `convert("RGB")` | No ICC-to-sRGB conversion; colour may be misinterpreted |
| 4 | Background removal | none in photoshoot; separate `Background` tool | N/A in core | No core cutout; provider sees garment photo background |
| 5 | Garment segmentation | `imaging.Apparel_mask` during analysis | normalized garment -> border-difference mask | Analysis mask is heuristic; centre fallback can include background |
| 6 | Garment analysis | `analyse_Apparel`; `input_quality`, colours/signature | image -> quality JSON, colours, vector, ready/rejected | Measures blur/exposure/colour, not logo/structure; moderation paid only with real provider |
| 7 | Library selection | `choose_style`, `pick_reference` | chosen style ID or seeded preset/gender match -> JSON entry | No rights or garment-template compatibility check; customer tile is not master |
| 8 | Reference preparation | `provider_inputs`, `library_png`, `brand_model_ref` | refs -> garment first, brand refs, style last | Library may be resized/re-encoded later; no masks |
| 9 | Resize/encode | `sent_image`, `provider_image` | garment/ref -> configured max side/PNG-JPEG-WebP | Can resize and lossy-encode refs; cached only per worker process |
| 10 | Prompt construction | `build_prompt` and direction/style helpers | snapshots + garment facts + look/style -> text | Encourages new identity and copied styling/grade/grain; facts do not constrain pixels |
| 11 | Provider selection | `ai.router.route` | API key empty -> mock; otherwise OpenAI route/model | Local config has a key set; production unknown; no multi-provider failover actually configured |
| 12 | Provider parameters | `OpenAIImageProvider._edit` | model, images, prompt, `1024x1536`, high, n=1 | Fixed 2:3 changes composition for mixed-aspect library; no seed/determinism |
| 13 | Reference order | `_edit` | image 0 garment, then refs | Unsuitable for a mask that must apply to the library base |
| 14 | Mask generation | absent | none | Entire frame is editable/regenerated |
| 15 | Mask transmission | absent | none | Provider receives no spatial constraint |
| 16 | Generation | `images.edit` / `MockProvider.generate` | request -> one PNG | Real provider unverified; mock pastes garment on unrelated backdrop and can hue-shift |
| 17 | Decode | base64 decode + `imaging.load` for QA | response -> bytes/Pillow RGB | Invalid/missing image raises provider error |
| 18 | Compositing | absent for photoshoot | provider result remains final raw | No original pixel survives by guarantee |
| 19 | Garment QA | `qa.score` | source colours/signature + output -> score/details | Cloth ONNX may use ~high CPU/RAM; errors silently fall back; critical garment details invisible |
| 20 | Model preservation QA | absent | none | Changed face/hair/body/pose/background cannot be rejected |
| 21 | Enhancement | none in main photoshoot; separate tool | raw result unchanged in core | Separate enhancer is global and unsafe for locked output |
| 22 | Retry | `generate_output` loop | first score < .65 -> one new generation; select max score | New OpenAI attempt is nondeterministic; score can favor similarly coloured wrong garment |
| 23 | Preview protection | `previews.build`; `protection.render_*` | raw -> <=configured JPEG q80 preview + q90 display | Global resize/encode changes pixels; visible/forensic marks depend on flags; failures fail generation |
| 24 | Storage | `storage.output_key`, `put_bytes`; `record_attempt` | random UUID raw key + preview/display + DB lineage | Fresh UUID avoids overwrite. Photoshoot `references` provenance is recorded as empty |
| 25 | Keep/download | `keep_output`, `clean_now`, download endpoints | ready/needs_review -> clean copy -> attachment | Low QA is still acceptable; cleaning fails closed and preserves ICC if one exists |

## 5. Reference-lock audit

| Requirement | Current state | Evidence / consequence |
|---|---|---|
| Fixed library photos | Partial | 11 backend assets exist, but customer sees proxy tiles and can also choose plain presets |
| Human parsing | Absent | Only cloth/subject rembg models; no person-part map |
| Garment segmentation | Partial | Product border heuristic; generated cloth segmentation |
| Face mask | Absent | Face only described in prompt |
| Hair mask | Absent | Hair can be copied/changed through prompt |
| Protected-region mask | Absent | No keep region |
| Garment-specific editable masks | Absent | No dress/top/bottom template masks |
| Occluder masks | Absent | Hands, hair, bags and jewelry have no precedence |
| Compatibility map | Absent | Any category can reach an incompatible template |
| Masked edit | Absent | Provider request has no mask |
| Original-pixel composite | Absent | Raw provider frame is final |
| Boundary blend inside edit region | Absent | No compositor |
| Final protected verification | Absent | No pixel diff or face/background gate |
| Lossless master exactness | Impossible today | Entire output is generated and later re-encoded for display |

The desired precedence—protected regions and occluders override editable regions, with blending contained inside the edit region—is not implemented. Fixed-library preprocessing is highly cacheable and should be done once: colour-managed master, editable masks by garment class, protected/face/hair/skin/occluder masks, landmarks, compatibility metadata and rights records.

Likely refusal examples include a long dress on a seated trousers template whose editable mask excludes the legs, a sleeveless top on a template with arms occluded by hair/bags, a back-print garment with only a front upload, or a high collar that overlaps protected hair/face pixels. Refusal is safer than invention.

## 6. ML/CV/RAG activation matrix

| Technology | Implemented/imported in active pipeline? | Weights/deps/runtime | Evaluated benefit / latency | Commercial status | Verdict |
|---|---|---|---|---|---|
| Pillow + NumPy | Yes | Installed in container intent; local backend unavailable | Core deterministic image handling; no real benchmark | Library licences should remain in SBOM | KEEP |
| OpenCV | Yes, local tools/protection | Required | No core fidelity benchmark | Dependency licence review routine | KEEP narrowly |
| rembg `u2net_cloth_seg` | Yes, QA | Docker build downloads/bakes weights; running weights not verified | Code comments report high memory/CPU; no audited real-image accuracy | Package/model commercial review not recorded | KEEP temporarily; legal review |
| rembg human/ISNet | Separate background tool | Baked by Docker | Not core-evaluated | Licence review not recorded | DEFER outside core |
| SSIM | Enhancer QA only | scikit-image transitive/runtime intent | Measures whole-image similarity, not garment fidelity | N/A | DO NOT call core accuracy |
| Lab / CIE76-like | Yes | NumPy | Active colour baseline; custom weighted distance, not CIEDE2000 | N/A | IMPROVE |
| pgvector | Schema/queries | Dependency present | Holds 64-bin colour vectors; no semantic evaluation | N/A | KEEP only if queried; rename accurately |
| MLflow | Client/server scaffold | Compose stopped; no artifacts | No runs/results found | N/A | DEFER to benchmark profile |
| OpenCLIP / CLIP | No | No deps/weights | No evidence | N/A | DO NOT ADD |
| SigLIP2 | No | No deps/weights | No evidence | N/A | DO NOT ADD |
| DINOv2 | No at HEAD | No deps/weights | Commit/branch claims only | N/A | DEFER until deterministic gates fail |
| SAM/SAM2 | No at HEAD | No deps/weights | Could assist offline masks; no online evidence | Licence/version must be reviewed if adopted | OFFLINE DEFER |
| DensePose / pose estimation | No | No deps/weights | No evidence | N/A | DEFER |
| LPIPS | No | No dependency | No evidence | N/A | DEFER |
| OCR/logo detector | No | No dependency | No evidence | N/A | Build fixture-driven deterministic check first |
| Texture/silhouette model | No dedicated model | Cloth mask and colour only | No evaluation | N/A | IMPLEMENT SIMPLE METRICS FIRST |
| RAG/retrieval/preference learning | No | No active code/data | No evidence | N/A | DO NOT BUILD |

Mocked embedding tests or migration vector columns are not evidence of ML accuracy. The minimum viable stack is Pillow/ImageCms, NumPy, the existing storage/queue/provider shell, pre-reviewed static masks, deterministic compositing, OpenCV only for bounded local measurements, and calibrated QA. Online SAM/DINO/CLIP/RAG are not necessary for the first proof.

## 7. Dataset and benchmark reality

| Item | Measured state |
|---|---|
| Total available garment source images | Unknown; no asset manifest identifies which marketing/reference images are usable garment inputs |
| Tracked garment evaluation images | 0 labelled benchmark garments found |
| Other tracked raster assets | 21 web-public marketing images and 1 non-public web reference image; rights and benchmark eligibility are undocumented |
| Library photographs | 11 unique image hashes |
| Rights-cleared photographs | Unknown; manifest has no source/licence/release fields |
| Eligible benchmark templates | 0 until rights/release evidence is attached |
| Eligible benchmark pairs | 0 currently |
| Human-labelled pairs | 0 found |
| Consented workspaces | Unknown; database stopped/unavailable |
| Dataset versions | No export directory/manifest found |
| Duplicate images | 0 among the 11 library source assets; duplicates outside that bounded set were not established |
| Calibration set | None found |
| Held-out set | None found |
| Annotation agreement | Not measured |
| MLflow experiments/runs | No local artifacts found; service stopped |
| Benchmark results | None at current HEAD |

The exporter has useful versioning, attempt lineage, dedup and consent scaffolding, but infrastructure is not data. Synthetic unit tests should validate algorithms; they cannot establish real garment/model accuracy.

## 8. Frontend and mobile findings

- The guided flow is `Upload -> Details -> Model -> Scene -> Photos`, not the target workflow. Gender and skin tone are required; age, body type, hair, model variation, reference-look copy, camera and lighting remain configurable.
- Customers choose curated proxy tiles from `config/picker-tiles.ts`, not the actual backend library photographs. They therefore cannot verify the source face, pose, accessories and composition they expect to preserve.
- Signed-out generation returns unrelated bundled marketing images after a timer. The top bar labels demo mode, but the data-layer fallback remains too permissive for an accuracy product.
- `getModels()` catches live API errors and silently returns mock models. API client 401 handling clears the token; the next workflow decision is token-presence based.
- Because `ShootFlow.signedIn` is not updated when `request()` clears the token, an expired session can leave the mounted UI looking live while `studio-api.createShoot()` silently takes its browser-mock branch and binds unrelated stock results to the flow.
- Output array indices are labelled with synthetic pose/angle values; those labels are not provider-verified metadata.
- `needs_review` outputs show “check closely” and an “accuracy” percentage even though the score measures only colour/palette. This overstates what was verified.
- Saved looks store expiring URLs in localStorage rather than stable output IDs resolved server-side.
- No mobile directory is present at HEAD. The divergent Android-named branch contains an Expo app plus unrelated backend changes and must not be merged wholesale. Its client still calls lowercase `/v1/garments*`, while the current backend exposes case-sensitive `/v1/Apparels*`; it also contains a `/v1/credits/dev-grant` client call that must not ship in a release build.

Do not redesign the UI yet. First prove the generation contract. After POC, reduce the customer path to upload, actual library master selection, generate, explicit verified/unverified review and download.

## 9. Performance and reliability

### What is instrumented

`OutputAttempt.timings` records input preparation, provider, QA, preview, fingerprint, upload, total task and first-visible milliseconds plus input bytes/count/sizes. `ProviderCall` records tokens, latency and cost. Admin metrics derive AI cost and cost per kept image. Output attempts retain random UUID storage keys and hashes. This is good instrumentation.

### What is not measured in this audit

Upload latency, queue delay, real provider latency, QA latency, first-preview latency, retries, real cost, cost per accepted image, CPU, GPU, peak memory, storage volume and cache hit rate are unknown because the stack/database were stopped and paid calls/customer data were prohibited.

### Reliability risks

- Provider calls can be duplicated by task-level retries unless durable lease/outbox behavior is restored and verified. Current basic compare-and-set claiming is useful but does not use migration 0014's stronger schema.
- Sanitized runtime evidence shows API/worker configuration drift: the API container had restarted while an older worker retained an expired provider key and failed garment moderation twice with 401. Deployment must restart all credential consumers atomically and surface worker/provider readiness.
- Garment/style/reference conversions are cached only per worker process; fixed library preprocessing is recomputed after restart and across workers.
- The ONNX cloth mask runs once per QA candidate and can run twice on retry; fixed library masks could remove much of this cost in the locked path.
- Style measurement errors and segmentation errors silently degrade to partial/fallback QA rather than “unverified.”
- Provider fallback is architected as a list but current real routes each contain one provider.
- Photoshoot generation metadata writes `references: []`, weakening provenance despite sending references.
- `needs_review` is success for credit/keep/download purposes, conflating generation completion with product acceptance.
- The stronger reliability fields/tables in migrations 0014-0016 are unused by current code.

## 10. Database, infrastructure and security

### Database/migrations

- Static migration graph: 16 revisions, one root (`0001`), one head (`0016`), no missing parent.
- `0005_brand_model_house.py` declares revision `0006`; the filename is misleading but graph-valid.
- Migrations 0013-0016 contain orphaned or unused schema after reverts. Do not edit them. Reintroduce compatible runtime behavior or add later cleanup migrations only after a clean release and data review.
- Live `alembic current`, row counts and migration integrity against a deployed database were not run because no DB was active.

### Infrastructure

- Compose defines PostgreSQL/pgvector, Redis, MinIO, metadata cleaner, MLflow, migration, API, worker, beat and web services.
- The local stack was stopped. Starting it could build/download model weights and was outside this audit.
- Only the metadata-cleaner has a tracked Render manifest. Production API/web/worker deployment configuration is not evidenced in this repository.
- No GitHub Actions workflow, CODEOWNERS or ownership validation exists.
- Whether the GitHub plan supports required rulesets, multiple required reviewers or code-owner enforcement is unknown; inspect repository Settings before promising those controls.

### Security and privacy to preserve

- Workspace checks and scoped storage keys.
- Signed short-lived file proxy tokens; raw generated objects are never signed or proxied.
- Append-only credit ledger behavior.
- Metadata-cleaned full-resolution downloads; cleaning failure refuses download.
- Preview/display renditions and optional visible/forensic watermarking.
- Dataset consent flags, salted split/dedup lineage and platform-admin gate.

Risks: SSE bearer tokens appear in query parameters and can enter proxy/access logs; local preview watermark is disabled; deployment secrets/defaults were not validated; library rights metadata is absent. One exploratory production build created an untracked root `show pic/` directory containing byte-identical copies of all 11 private library images. It was moved to `/tmp` without deletion. The exact packaging trigger and deploy exposure are unconfirmed and require a regression test.

## 11. Test and verification results

| Check | Result | Interpretation |
|---|---|---|
| Initial Git state | PASS, clean | Reliable audit baseline |
| Python AST parse | PASS, 119 files | Syntax only, not imports/runtime |
| JSON parse | PASS, 7 inspected files | Includes style manifest integrity |
| Style entries/files/hashes | PASS, 11 IDs/files, all unique | Does not prove rights or quality |
| Migration graph static parse | PASS, single head | Does not prove deployed DB state |
| Docker services | None running | Runtime verification unavailable |
| Local service ports | 3000/5000/5005/5433/6380/8000/9000/9001 closed | Confirms no local web/API/DB/queue/storage/MLflow runtime was available |
| Sanitized prior worker log | FAIL: two moderation 401 responses from expired provider credential | Confirms worker credential drift can produce `analysis_unavailable`; current credential validity unknown |
| Safe local configuration | Key present; high quality; review threshold 0; visible preview watermark off | Environment-specific risk, not proof of production settings or provider validity |
| Backend imports/tests | BLOCKED: host lacks FastAPI/pytest/Alembic/Pillow stack | Dependencies were not installed per audit rules |
| `npm run typecheck` | FAIL | Stale `.next-dev` validators import deleted routes |
| `npm run lint` | FAIL: 4 errors, 1 warning | React render purity/ref violations in `ShootFlow` and `ProtectedImage` |
| `npm run build` | FAIL after compile | Same stale `.next-dev` type validator; it also attempted generated config edits, restored after check |
| Paid provider behavior | BLOCKED pending approval | No API call made |
| Real-image benchmark | BLOCKED: no eligible labelled data/rights evidence | Must be created before claims |

There are 26 backend `test_*.py` files and exactly 171 discovered test functions, but none was executed in the current host. Presence is coverage intent, not a pass. No web unit/e2e tests were found.

## 12. Previous plan completion audit

Historical source: `backup/ref-newidea-20261224:docs/SHOWPIC_TEAM_IMPLEMENTATION_PLAN.md`. The plan is absent from current HEAD. “Implemented” below means the task's named outputs and acceptance contract exist on the audited commit; pre-existing partial ingredients do not count.

| ID | Owner | Original objective | Current implementation/evidence | Tests/runtime | Status / recommendation |
|---|---|---|---|---|---|
| P1-01 | P1 | Locked fixtures/fakes | `tests/fixtures/locked` absent | none | NOT IMPLEMENTED; retain |
| P1-02 | P1 | Rights manifest/loader | `app/library` absent; old style JSON lacks rights | none | NOT IMPLEMENTED; retain |
| P1-03 | P1 | Masks/landmarks for <=5 templates | no template masks | none | NOT IMPLEMENTED; retain |
| P1-04 | P1 | Garment prep/compatibility | no `library/garment.py` or `compat.py` | none | NOT IMPLEMENTED; retain |
| P1-05 | P1 | <=30-pair POC and labels | no POC directory/data | none | NOT IMPLEMENTED; retain |
| P1-06 | P1 | 150-pair benchmark | no eligible data | none | NOT IMPLEMENTED; cancel until POC passes |
| P2-01 | P2 | Verify/update `main` baseline | audit remains on feature branch; no recorded checklist | none | NOT COMPLETE; revise to baseline decision |
| P2-02 | P2 | CI/ownership/test repair | no `.github` workflow/CODEOWNERS; tests fail/block | current failures | NOT IMPLEMENTED; urgent |
| P2-03 | P2 | Frozen contracts | `app/contracts` absent | none | NOT IMPLEMENTED; retain |
| P2-04 | P2 | Deterministic compositor | `app/locked` absent | none | NOT IMPLEMENTED; retain |
| P2-05 | P2 | Controlled paid experiments | no experiment report; correctly no call in audit | none | NOT IMPLEMENTED; approval-gated |
| P2-06 | P2 | Locked engine/mask adapter | request has no mask; no engine | none | NOT IMPLEMENTED; retain |
| P2-07 | P2 | Flagged pipeline integration | no locked flag/branch | none | NOT IMPLEMENTED; retain |
| P2-08 | P2 | Actual template picker/export | proxy tiles; no template API/export variants | web checks fail | NOT IMPLEMENTED; defer until POC |
| P2-09 | P2 | Mobile alignment | no mobile at HEAD | none | NOT IMPLEMENTED; defer |
| P3-01 | P3 | ICC/sRGB conversion | no ImageCms | none | NOT IMPLEMENTED; urgent |
| P3-02 | P3 | Preservation gates | no protected diff | none | NOT IMPLEMENTED; retain |
| P3-03 | P3 | CIEDE2000 garment colour | custom weighted distance only | old QA tests unrun | NOT IMPLEMENTED; retain |
| P3-04 | P3 | Logo/print feature checks | absent | none | NOT IMPLEMENTED; retain after fixtures |
| P3-05 | P3 | Silhouette check | absent | none | NOT IMPLEMENTED; retain after masks |
| P3-06 | P3 | Blur/noise/seam gates | absent in core | none | NOT IMPLEMENTED; retain |
| P3-07 | P3 | Masked corrective finish | global tool only; no bounded finish | none | NOT IMPLEMENTED; defer until baseline |
| P3-08 | P3 | Calibration/held-out report | no dataset/results | none | NOT IMPLEMENTED; retain after POC |

**Counts:** implemented plan tasks **0/23**; verified complete plan tasks **0/23**. This is deliberately not converted into a misleading percentage.

Previous removal tasks R-01 through R-13 were also not executed as a coordinated rollout on current HEAD. Some scenario source is absent because of a revert, while its tables remain. Look controls, camera/light, custom prompts, ten tools, brand models, MLflow service, dataset export and legacy schema remain. Reassess removals from the revised plan rather than blindly continuing old tasks.

## 13. Known regressions and technical debt

### Critical

1. Unmasked full-frame generation contradicts the product contract.
2. Prompt explicitly requests a different person/face.
3. No exact protected-pixel composite or verification.
4. Low/unverified QA outputs can be kept/downloaded.
5. No library rights/release evidence or template compatibility.
6. Colour pipeline ignores ICC and then strips the source profile.
7. Browser demo can display unrelated marketing results.
8. Expired frontend auth can silently turn a mounted live flow into the unrelated browser demo path.

### High

1. Orphan reliability/scenario migrations after reverts.
2. Build/typecheck/lint are red and there is no CI.
3. Customers do not inspect the actual library master they select.
4. QA is blind to garment identity and critical details.
5. Fixed 2:3 output conflicts with mixed template aspects.
6. No current benchmark, calibration or provider experiment.

### Medium

1. Ten tools and broad customization increase maintenance without advancing the target.
2. Per-worker caches repeat fixed preprocessing.
3. Photoshoot reference provenance is incomplete.
4. MLflow and dataset services add operational surface before data exists.
5. Saved-look URLs can stale.
6. SSE token-in-query logging risk.
7. Untracked `__pycache__` artifacts refer to removed modules and obscure repository reality.

## 14. Direct answers and independent verdict

1. **What have we actually completed?** A useful platform shell: upload/storage, workspace/auth, credits, garment input checks, style assets, provider adapter, queueing, preview/display protection, cleaned downloads, attempt/cost/timing records and dataset-export scaffolding. None of the prior 23 reference-lock tasks is complete.
2. **What is implemented but not working?** The intended reference-locked generation, mandatory fidelity QA, exact colour management, CI, current web validation and post-merge reliability schema integration. The current generator can produce images but does not meet the product contract.
3. **Which features are unnecessary?** Customer model/look/camera/light/custom-prompt controls, brand-model selection, eight off-product customer tools (keeping background removal as an internal preparation utility), browser saved-look URLs, scenario/retrieval remnants, MLflow always-on operation and optional ML stacks without benchmark evidence.
4. **Why is the AI hallucinating?** The request regenerates the whole frame, provides no spatial mask, asks for a different person, asks it to imitate creative photographic traits and has no preservation gate. This is expected behavior, not an edge case.
5. **AI or application bugs?** Both. Generative deviations are expected from the design. Unrelated demo images, the expired-auth live-to-demo transition and silent mock-model fallback are confirmed application paths. A sanitized log also confirms expired worker credentials can break analysis. Cross-tenant/key collision was not evidenced.
6. **Why are garment colours inaccurate?** ICC profiles are not converted to sRGB, uploads are re-encoded untagged, prompts request non-neutral grades/lighting, provider generation is nondeterministic, QA downweights lightness and uses lenient uncalibrated thresholds, and previews/displays are lossy renditions.
7. **Why do faces, hairstyles or poses change?** The prompt explicitly requests a different person, may copy or override hair/expression/pose, and the entire photograph is regenerated. No face/hair/pose pixels are protected.
8. **Which ML genuinely improves accuracy?** Only the existing cloth segmentation is used to localize colour QA, and even its real accuracy is unmeasured. Lab/colour histograms are deterministic CV, not learned ML, and provide a limited useful signal. No other ML component has evidence of improvement.
9. **Which ML should be disabled?** Do not activate SAM/DINO/CLIP/SigLIP/RAG/retrieval or divergent vision code. Keep MLflow out of the default stack. Remove online cloth segmentation from the locked path once reviewed template/edit masks make it redundant.
10. **Can the current provider meet requirements?** Not as currently called and not by prompt alone. It may be a candidate garment renderer with the library master first, a tested mask, strict prompt and deterministic post-composite. Paid behavior and garment fidelity remain unverified.
11. **What blocks Instagram-ready quality?** An unsuitable/rights-unproven library mix, copied grain/flash/fisheye grades, whole-frame regeneration, no seam/noise/blur gates, no colour management, no native-template composition and no controlled benchmark. Global enhancement is not the solution.
12. **What should each person do next?** P1: rights, five-template masters/masks/compatibility and POC data. P2: contracts, CI, masked request experiment, compositor and flagged integration. P3: sRGB, exact protected diff, CIEDE2000/critical garment/photo gates and rubric calibration.
13. **Which files must each avoid?** P1 avoids provider/pipeline/web/quality; P2 avoids library assets/masks/quality internals and released migrations; P3 avoids pipeline/provider/web/migrations/library manifests. Exact ownership is in the revised plan.
14. **First measurable milestone?** At most five rights-cleared, manually reviewed templates and six garments (<=30 compatible pairs), with byte-exact protected pixels as a hard gate, explicit critical garment-detail labels, latency/cost recording and blind human review.
15. **Salvage or replace?** Salvage the platform. Replace the photoshoot generation subsystem specifically: prompt-only whole-frame edit -> library-base masked candidate -> deterministic composite -> hard-gate QA. No whole-application rewrite is warranted.

**Independent verdict:** DRAPECAM is a credible application platform wrapped around the wrong image-generation contract. Stop adding AI technologies and stop UI expansion. Establish rights-cleared library masters, masks and compatibility; prove exact preservation and acceptable garment fidelity on the <=30-pair POC; then decide whether the current provider is viable.

## 15. Addendum audit: product requirements vs merged code

### 15.1 Product definition used from here on

Drapecam is a **reference-locked fashion photography system**, not a general image generator. The customer's uploaded product is transferred onto an existing, rights-cleared library photograph. The library photograph is the sole authority for model identity, face, expression, hair, skin tone, body proportions, pose, visible body regions, camera angle and perspective, background, composition, framing, lighting and photographic tone. The system may change only approved clothing regions, never invents regions that the original frame does not show, and refuses combinations it cannot display truthfully.

Judged against that definition, the merged code is a general image generator with a garment input (sections 4-5). The gap is architectural, not a tuning problem.

### 15.2 Capability matrix against the addendum

| Addendum capability | State at `1ce5b4a` | Evidence | Verdict |
|---|---|---|---|
| Multi-category garments | EXISTING, partial: user-declared category; `CATEGORY_REGION` maps top, shirt, tshirt, jacket, coat, knitwear, other -> upper; trousers, jeans, skirt -> lower; dress, gown, lehenga, saree -> full | `ai/imaging.py:278`; `db/models.py:121` default `top` | IMPROVE. No `hoodie` (falls to `other`), no `footwear`, no sleeve/length/fit attributes |
| Garment analysis (category, colour, fabric, texture, logo, print, construction) | EXISTING, minimal: moderation, resolution/Laplacian-sharpness/exposure check, 3 dominant colours, colour signature. Category is the customer's selection | `workers/pipeline.py:80 analyse_Apparel`; `imaging.input_quality` | IMPROVE. Fabric, texture, logo, print, text and construction are not analysed at all |
| Customer attribute confirmation | EXISTING: garment-details confirm step in `/shoot` (commit `08982e7`) | `apps/web/src/app/shoot/ShootFlow.tsx` | REUSE as the source of declared critical details until automated detection is proven |
| Reference-locked generation | ABSENT | `openai_provider.py:60` sends `images.edit` with no mask; raw frame is final | MISSING |
| Prompt asking provider to copy hair/expression/styling/background | EXISTING (commit `43d923b`) | `ai/prompts.py`, `style_library/library.json` | REMOVE from locked path: a prompt cannot lock pixels and actively invites change (hallucination audit C3) |
| Target vs complementary clothing masks | ABSENT | no mask files or mask code for library photos | MISSING |
| Complementary-clothing coordination | ABSENT; the provider may restyle any clothing because the whole frame is regenerated | section 4 rows 14-18 | MISSING. Today complementary clothing changes *uncontrolled*, which is worse than either "keep" or "coordinate" |
| Framing/visibility metadata | EXISTING as free text only: `framing` ("full body, back view…", "3/4 body…"), `tags` (`back`, `front`, `seated`, `full_body`), `photography.crop` | `style_library/library.json`, 11 entries | IMPROVE: convert to structured, human-verified visibility records |
| Compatibility/refusal before generation | ABSENT | any category reaches any template | MISSING |
| No outpainting / canvas expansion | NOT ENFORCED: fixed `1024x1536` output for mixed-aspect library photos; provider may reframe | `core/config.py`, hallucination audit C15 | MISSING; must be a technical guarantee, not a prompt request |
| Written reference photographic profile | EXISTING as hand-authored text (lens, WB, tint, fade, grain, contrast, saturation, vignette) | `library.json` `photography` block | UNVERIFIED labels. Useful as curation notes, not as measurements |
| Measured reference profile | EXISTING, partial: `grade_stats` (black/white point, contrast, saturation, warmth a*/b*, vignette) with an in-process cache per reference hash | `ai/imaging.py:202`; `ai/qa.py:85-106` | REUSE as the start of the offline `ReferenceProfile`; add noise, grain, sharpness, dynamic range |
| Colour accuracy | EXISTING, partial: custom weighted Lab distance and a*b* histogram cosine | `ai/qa.py:48-88` | IMPROVE to CIEDE2000 on canonical sRGB; current metric is not CIEDE2000 and is uncalibrated |
| ICC/sRGB management | ABSENT: profiles are discarded by `convert("RGB")` | `imaging.load`; hallucination audit C13 | MISSING |
| Noise, grain, sharpness, clarity, seams, folds, shadows | ABSENT in output QA (input-side Laplacian sharpness only) | `imaging.input_quality` | MISSING; OpenCV and PyWavelets are already installed, so first versions need no new dependency |
| Logo, text, print, texture, construction, silhouette fidelity | ABSENT | `ai/qa.py` measures colour and palette only | MISSING |
| Exact protected-pixel verification | ABSENT | no compositor, no diff | MISSING |
| Separation of canonical master from exports | ABSENT: only raw provider output, preview and display copies exist; no canonical composite | `ai/protection.py`, `core/storage.py` | MISSING |
| Unknown QA handling | Unknowns silently fall back to partial scores; `needs_review` is keepable/downloadable | `ai/qa.py`; section 13 | MUST CHANGE: unknown mandatory result = review-required or failed |
| Rights and model releases | ABSENT from manifest; 0 eligible templates | section 7 | MANDATORY production blocker |
| Masked corrective finishing | ABSENT; only a global enhance tool exists | `ai/tools/processing.py` | Global enhancer is UNNECESSARY/unsafe for locked output; masked finishing is MISSING |

### 15.3 Reliability and performance improvements: what survived the merge

Verified by reading code and configuration at `1ce5b4a`, not by execution (the stack is stopped).

| Improvement (historical claim) | State in merged branch | Evidence |
|---|---|---|
| Durable job outbox / dispatcher | SCHEMA ONLY | `alembic/versions/0014_phase1_reliability.py`; no ORM class, worker or test references |
| Generation-attempt lineage table, output leases, lease keeper | SCHEMA ONLY; leases/keeper code absent | migration 0014 only; `OutputAttempt` (migration 0010) is the lineage actually used |
| Per-output `credit_state` | SCHEMA ONLY | migration 0014; ledger still uses hold/capture/release in `modules/credits/ledger.py` |
| Versioned artifacts + ETag memory cache | SCHEMA ONLY | migration 0014; no runtime reference |
| Upload intents | SCHEMA ONLY | migration 0014; uploads still use `garments.sign_uploads` |
| Four separate worker pools | REVERTED to one `worker` container consuming `realtime,batch,exports,maintenance` with `-P threads -c 8` | `docker-compose.yml` |
| SSE progress on `/shoot` | ABSENT on `/shoot` (polls `GET /shoots/{id}` every 1.5 s); SSE endpoint exists and is used only by `OutputCard` on legacy pages | `ShootFlow.tsx:244`; `shoots/router.py:383`; `components/OutputCard.tsx:34` |
| Parallel images per shoot | EXISTING: `shoot_parallel_images=4` realtime and batch | `core/config.py:75-76`; `tests/test_generation_speed.py` |
| One segmentation at a time per process | EXISTING: `qa_segmentation_concurrency=1` | `core/config.py:92`; `imaging.py` semaphore |
| Retry only below threshold, one retry | EXISTING | `tests/test_generation_speed.py:61` |
| Garment fetched once per worker; reference profile cached per process | EXISTING (per process only, lost on restart) | `test_generation_speed.py:163`; `qa.py:85` |
| Configurable provider input size/format; preview quality route | EXISTING | `config.py:54-55`; `test_generation_speed.py:176,228` |
| Streamed partial frames | EXISTING, OFF by default (`provider_partial_images=0`) | `config.py:60`; tests at `test_generation_speed.py:291-327` |
| Phase 2A/2B vision registry, benchmark V1, blinded rater app | NOT ON THIS BRANCH: only on `backup/ref-newidea-20261224` and `feat/image-acc` (commits `736b782`, `3d20b33`) | `backend/app/ai/fidelity` absent at HEAD |

### 15.4 Measured evidence vs unverified assumptions

**MEASURED** (recorded, with source):

- Cloth segmentation peaks at about 1.2 GB extra RAM per run; two concurrent runs were slower than two sequential runs; four concurrent runs were OOM-killed on a 5.7 GB Docker VM (2026-12-23, recorded in `core/config.py` comments and `imaging.py`). This is a recorded developer measurement, not re-run in this audit.
- Two moderation calls failed with HTTP 401 from a stale worker credential (2026-12-21, sanitized local log; section "Executive summary").
- Static facts from this audit: 11 library files, 0 with rights/release metadata, 0 masks, 0 benchmark pairs at HEAD.

**UNVERIFIED** (must not be quoted as performance):

- "Each image waits ~35 s on the provider" (`core/config.py` comment). No timing row was read in this audit.
- Any end-to-end latency, first-preview time, retry rate, QA latency, cost per accepted image, success rate or hallucination rate.
- Production flags, migration head, row counts, provider key validity.
- The written `photography` profile values in `library.json`.
- Whether the current provider honours a mask well enough for the locked path (hallucination audit section 4).

### 15.5 Reuse / improve / unnecessary / missing summary

- **Reuse:** auth and workspace isolation, credits ledger, signed uploads and storage proxy, preview/display protection and forensic marks, metadata-cleaned downloads, `OutputAttempt` timings and `ProviderCall` cost records, the SSE endpoint, moderation, input quality checks, the garment-details confirmation step, `grade_stats`, Lab conversion, the per-reference profile cache pattern, OpenCV/PyWavelets already in the image.
- **Improve:** category taxonomy (add hoodie, footwear, sleeve/length/fit attributes); library free-text framing into structured visibility records; `grade_stats` into an offline reference profile; colour metric to CIEDE2000; QA into per-gate pass/fail/unknown; per-process caches into content-hash caches shared across workers; `/shoot` polling into SSE; u2net cloth segmentation moved out of the online path and used only as an offline mask *seed* reviewed by a human.
- **Unnecessary for the locked product:** prompt instructions that copy hair/expression/styling/background; look/camera/light/custom-prompt controls; brand models in the customer flow; off-product tools; the global enhancer; a single weighted QA score; the MLflow default service.
- **Missing:** rights/release records; visibility metadata; category-specific editable envelopes; target, complementary, protected and occluder masks; compatibility refusal; masked edit; deterministic compositor; canonical master separated from exports; protected-pixel gate; ICC handling; garment identity gates (colour, logo, text, print, texture, material, construction, silhouette); photographic gates (noise, grain, sharpness, seams, shadows, tone delta); masked finishing; acceptance states where unknown is never a pass.

### 15.6 Rights eligibility

A library photograph is **not production-eligible** without: documented source, commercial licence covering derivative generation and customer use, a signed model release covering AI-assisted garment alteration, territory/term, and a content hash binding the documents to the exact master. A photograph lacking any item may be used only in internal synthetic tests. Current count of production-eligible templates: **0**.
