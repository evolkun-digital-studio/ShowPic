# DRAPECAM Image Hallucination Audit

**Audit baseline:** `ref/newidea` @ `1ce5b4a94da842e09e4a02eab92cb8cf26c9fa0a`, 2026-12-24  
**Important limitation:** no customer image or paid provider call was used. “Confirmed” means the code/configuration definitely permits or directs the failure; it does not claim that every listed visual symptom was reproduced on a real output. Image-specific incidence and severity require the controlled POC.
**Revision:** 2026-12-24, product-requirement addendum. Sections 10-15 add framing invention, complementary clothing, the full hallucination-class control map, identity-vs-aesthetic QA separation and canonical-vs-export verification. Labels EXISTING / PROPOSED / MEASURED / UNVERIFIED follow `DRAPECAM_CURRENT_STATE_AUDIT.md`.

## Executive finding

The central failure is architectural, not a clever-prompt problem. DRAPECAM currently asks a generative model to synthesize a new whole photograph from a garment image plus reference images. It does not edit a protected library master. There is no mask, no original-pixel composite and no model-preservation gate. The active prompt explicitly says to generate a different adult with a different face, while copying the reference pose, camera, location, lighting, grade and grain. Changes to identity, face, hair, pose, background and photographic tone are therefore expected.

Garment failures are weakly policed. QA checks only colour and an a*b* palette histogram inside a segmented clothing area. It cannot see logos, typography, prints, stitching, buttons, zippers, pockets, collar, sleeve, length, silhouette, construction or fabric. A low score is not a hard failure and can still be kept/downloaded.

At least one wrong-image symptom can be produced entirely by application code: the signed-out flow returns unrelated bundled `MOCK_RESULTS` instead of generating from the upload. Live model API errors also silently return mock models. These are application behaviors, not provider hallucination.

## 1. Confirmed causes

### C1 — Whole-frame, unmasked generation

| Field | Finding |
|---|---|
| Symptom | Face, hair, body, pose, hands, camera, background, lighting and composition can change; garment details can be invented or removed |
| Reproduction | Create any on-model photoshoot and inspect the provider request construction; no paid call is needed to reproduce the unconstrained request |
| Root cause | `GenerationRequest` has no mask; `OpenAIImageProvider._edit` sends `images.edit` with images/prompt/size/quality only; the provider result becomes the stored output |
| Evidence | `backend/app/ai/providers/base.py:GenerationRequest`; `backend/app/ai/providers/openai_provider.py:_edit`; `backend/app/workers/pipeline.py:generate_output` |
| Severity | **Critical** |
| Correction | Put the colour-managed library master first, transmit a tested editable mask, generate only a candidate edit, then copy every pixel outside the approved region from the original master |
| Regression test | Synthetic red editable rectangle on a patterned master; assert every protected pixel is byte-equal after compositing and all changed pixels are inside editable+approved feather band |

### C2 — Prompt explicitly requests a different person

| Field | Finding |
|---|---|
| Symptom | Changed face, identity, apparent gender, skin tone, hairstyle, body and expression |
| Reproduction | Build any styled on-model prompt and inspect the resulting text |
| Root cause | Style-reference instruction says not to copy the person and to generate a different adult/model/face |
| Evidence | `backend/app/ai/prompts.py:style_reference_lines` and related style-reference constants |
| Severity | **Critical** |
| Correction | Locked prompt must describe a localized garment replacement on the first image and forbid edits outside the mask; identity preservation must still be enforced by composite, not wording |
| Regression test | Snapshot test rejects prompt phrases `different person`, `different face`, model variation, new pose/background/grade and verifies the library base is image 0 |

### C3 — Reference look copying intentionally changes protected properties

| Field | Finding |
|---|---|
| Symptom | Hair, grooming, expression, gaze, head angle, hand placement, other garments, footwear, accessories, props and background can be changed to match the style image |
| Reproduction | Select a library situation, use `match`, optionally set `copy_look`; inspect `subject_lines` and `photography_lines` |
| Root cause | Prompt helpers explicitly transfer those attributes from a reference photo, while the final product requires the selected library master itself to remain fixed |
| Evidence | `prompts.py:subject_source,subject_lines,photography_lines`; `ShootFlow` copy-look and look controls |
| Severity | **Critical** for identity lock; **High** for accessories/background |
| Correction | Eliminate subject synthesis in locked mode. Compatible existing accessories remain original pixels. Only garment edit-region instructions are allowed |
| Regression test | Contract test enumerates forbidden mutable attributes and asserts the locked prompt/config contains none |

### C4 — Customer is not selecting the actual library master

| Field | Finding |
|---|---|
| Symptom | Customer expects one photograph but backend uses a different private source; face/pose/composition surprise appears as “hallucination” |
| Reproduction | Compare `SITUATIONS[].image` with backend style-library file; comments state picker tiles are not reference photos |
| Root cause | Frontend intentionally uses proxy picker tiles while master images are admin-only |
| Evidence | `apps/web/src/config/picker-tiles.ts`; `shoot-flow.ts`; `modules/style_library/router.py` |
| Severity | **High** product-trust failure |
| Correction | Serve rights-cleared, watermarked customer thumbnails derived from the exact master and bind selection to immutable `template_id` + asset version/hash |
| Regression test | API/fixture test verifies thumbnail/master share template ID/version and UI request sends that exact ID |

### C5 — No garment-template compatibility refusal

| Field | Finding |
|---|---|
| Symptom | Wrong sleeve/length/silhouette, invented lower body or accessories, garment substitution when requested coverage cannot fit the photograph |
| Reproduction | Submit any garment category with any style ID; `create_shoot` validates readiness but not spatial compatibility |
| Root cause | No compatibility manifest or preflight check exists |
| Evidence | `modules/shoots/router.py:create_shoot`; `pipeline.choose_style`; library JSON |
| Severity | **Critical** for predictable fidelity |
| Correction | Versioned per-template allowed garment classes, required views and editable coverage; reject incompatible pairs before holding credits/provider call |
| Regression test | Matrix-driven API tests: compatible pair accepted; long dress/seated-trousers, back-print/front-only and occluded-collar cases rejected with stable reason codes |

### C6 — QA is blind to garment identity and construction

| Field | Finding |
|---|---|
| Symptom | Wrong garment with similar colour can pass; logos/text/print/pockets/buttons/zippers/collar/sleeves/length/fabric/stitching may be wrong |
| Reproduction | Read `qa.score`; its only components are colour and palette. Synthetic same-colour but structurally different images can receive similar signals |
| Root cause | Score aggregation has `WEIGHTS = {colour: .6, palette: .4}` and no critical hard-failure component |
| Evidence | `backend/app/ai/qa.py:score`; `imaging.ab_signature` |
| Severity | **Critical** |
| Correction | Separate hard gates: wrong/missing text/logo/print, structural components and silhouette cannot be averaged away. Keep calibrated statistical scores only for non-critical uncertainty |
| Regression test | Fixture pairs: same dominant colour/wrong garment, missing logo, changed text, removed pocket, short sleeve and wrong length must hard-fail |

### C7 — QA failure is not a product failure

| Field | Finding |
|---|---|
| Symptom | A visibly wrong or unverified image can be shown as successful, kept and downloaded |
| Reproduction | Score below `.80`; pipeline returns `needs_review`; `keep_output` and `OutputCard` permit Keep |
| Root cause | `qa_status` reserves `failed` for provider errors; QA never discards. API accepts `ready` and `needs_review` |
| Evidence | `pipeline.py:qa_status`; `modules/shoots/router.py:keep_output`; `components/OutputCard.tsx` |
| Severity | **Critical** acceptance defect |
| Correction | Introduce `verifying`, `verified`, `rejected` and `unverified` semantics. Download/credit capture requires every mandatory gate pass. Manual override, if ever allowed, must be privileged/audited and not marketed as verified |
| Regression test | API test asserts any mandatory gate fail or unknown blocks keep/download and does not label an “accuracy %” |

### C8 — Retry threshold gap and unrelated nondeterministic retries

| Field | Finding |
|---|---|
| Symptom | Scores .65-.799 are below pass but never retried; low scores trigger an entirely new frame that may change unrelated content |
| Reproduction | Configure/report score .70: loop breaks at retry threshold .65, then status is `needs_review` at pass threshold .80 |
| Root cause | Retry and pass thresholds have different meanings; real provider receives no seed and no localized correction |
| Evidence | `pipeline.generate_output`; `core/config.py`; `providers/base.py` nonce comment |
| Severity | **High** |
| Correction | Retry by explicit failed gate and immutable base/mask; never regenerate protected regions. Treat provider nondeterminism as candidate variation, not recovery evidence |
| Regression test | Table tests at .64/.65/.79/.80 plus failed-gate-specific retry; assert protected hash stays identical across attempts |

### C9 — Browser demo returns unrelated images

| Field | Finding |
|---|---|
| Symptom | Uploaded garment is followed by a stock marketing result with another garment/model |
| Reproduction | Use `/shoot` without an auth token; `uploadApparel` returns `mock-apparel-*`; `createShoot` returns `MOCK_RESULTS` after 2.5 seconds |
| Root cause | In-browser mock is selected solely by token presence/mock ID and does not generate from upload |
| Evidence | `apps/web/src/lib/studio-api.ts`; `config/studio.ts:MOCK_RESULTS` |
| Severity | **Critical** if mistaken for live; otherwise acceptable demo fake |
| Correction | Put demo on an explicit route/build flag, watermark every result `DEMO — NOT GENERATED`, never silently transition a live workflow, and prohibit keep/download/accuracy labels |
| Regression test | Browser test with missing/expired token asserts blocking sign-in state in production and explicit demo labeling in demo build |

### C10 — Live model API failure silently uses mocks

| Field | Finding |
|---|---|
| Symptom | User selects a demo model while believing it is a saved/live model; result/reference binding differs |
| Reproduction | Authenticate, make `api.brandModels()` fail; `getModels` catches and returns `MOCK_MODELS` |
| Root cause | Error is converted into plausible data instead of an error state |
| Evidence | `apps/web/src/lib/studio-api.ts:getModels` |
| Severity | **High** |
| Correction | Fail visibly in live mode; never mix mock and live IDs/data in the same list |
| Regression test | Mock 500/401 and assert error UI, no `mock-model-*` entries, no generation request |

### C11 — Expired frontend authentication can silently switch a live flow to demo output

| Field | Finding |
|---|---|
| Symptom | A user who began in a live session can later receive unrelated stock/demo images for a real uploaded garment |
| Reproduction | Mount `ShootFlow` with a token, make any API request return 401 so `request()` clears local storage, then call `createShoot` without remounting; `signedIn` remains true in the component while `isLive()` is false |
| Root cause | Authentication state has two sources of truth. The UI snapshots token presence once, while each data-layer operation re-reads local storage and `createShoot` treats absence as authorization to run the mock branch even when the garment ID is real |
| Evidence | `apps/web/src/app/shoot/ShootFlow.tsx:signedIn`; `apps/web/src/lib/api.ts:request`; `apps/web/src/lib/studio-api.ts:isLive,createShoot` |
| Severity | **Critical** wrong-image application defect |
| Correction | Use one reactive authenticated-session state; a 401 invalidates and blocks the live flow. Demo requires an explicit route/build mode and mock garment provenance; never infer demo from token absence mid-workflow |
| Regression test | Begin authenticated with a real garment ID, inject 401 before generation, and assert sign-in blocking/error with zero mock shoot/sessionStorage writes |

### C12 — Worker credential drift has caused real garment-analysis failures

| Field | Finding |
|---|---|
| Symptom | UI reports garment check unavailable, so generation cannot safely proceed |
| Reproduction | Sanitized local investigation log records two worker moderation calls at 11:25:05/11:25:15 receiving 401 for an expired key; API container was two minutes old while worker was four hours old |
| Root cause | Credential/config change restarted the API but not the long-lived worker that performs moderation |
| Evidence | `.tmp/garment-check-investigation.log`; `workers/tasks.py:analyse_Apparel`; `pipeline.py:analyse_Apparel,fail_Apparel_analysis` |
| Severity | **High** reliability/configuration defect; not a visual hallucination |
| Correction | Restart/redeploy all credential consumers atomically; add worker provider-readiness telemetry and fail the UI explicitly. Never bypass failed moderation into demo/live generation |
| Regression test | Rotate an injected fake credential across API/worker generations; readiness and task error must identify stale worker configuration without exposing credentials |

### C13 — ICC profiles are ignored and stripped before generation

| Field | Finding |
|---|---|
| Symptom | Garment hue/saturation/lightness differs from upload before the provider acts |
| Reproduction | Use a tagged non-sRGB image and compare colour-managed sRGB conversion with `imaging.load` channel conversion/re-encoded PNG |
| Root cause | `ImageOps.exif_transpose(...).convert("RGB")` does not transform from embedded profile; saved PNG omits ICC |
| Evidence | `backend/app/ai/imaging.py:load,reencode`; no `ImageCms` use |
| Severity | **High** colour fidelity defect |
| Correction | Detect embedded ICC, transform to canonical sRGB with `PIL.ImageCms`, attach/record profile and reject/flag malformed/unknown profiles. Use the same canonical pixels for provider input and QA |
| Regression test | sRGB, Display P3 and Adobe RGB fixtures of the same target colours converge within predeclared conversion tolerance |

### C14 — Prompt and library deliberately request non-neutral photographic changes

| Field | Finding |
|---|---|
| Symptom | Artificial grain, flash, HDR-like contrast, saturation, white-balance shift, invented shadows, non-soothing tone |
| Reproduction | Build a style-matched prompt from entries whose guide includes film/flash/fisheye/high contrast; inspect prompt text |
| Root cause | Prompt asks to reproduce the grade even if non-neutral and contains grain/texture language; library itself mixes flash, film, fisheye and strong grades |
| Evidence | `prompts.py:photography_lines,realism_rules`; `style_library/library.json`; filenames/asset inspection |
| Severity | **High** relative to premium/soothing objective |
| Correction | Curate the tone at template selection. Locked mode should preserve master pixels and avoid global aesthetic adjectives; garment-only finishing may match local exposure/WB under a colour guard |
| Regression test | Locked prompt snapshot contains no grain/HDR/grade/saturation instruction; protected pixels remain exact after finishing |

Representative visual inspection of the red studio, bar flash, street-film and court-fisheye masters confirms strong red casts, direct flash/motion blur, visible film grain, heavy wide-angle distortion and aggressive crops. These are real source characteristics, not merely filename assumptions. They are editorially valid but inconsistent with a uniformly soothing, colour-neutral product library.

### C15 — Fixed 2:3 generation changes mixed-aspect composition

| Field | Finding |
|---|---|
| Symptom | Crop, camera distance, framing or composition differs from selected photograph |
| Reproduction | Library assets span several aspect ratios while request size is configured `1024x1536` |
| Root cause | Provider output canvas is fixed rather than tied to the master dimensions/aspect |
| Evidence | safe local config inspection; asset dimensions; `OpenAIImageProvider._edit` |
| Severity | **High** |
| Correction | Generate/edit at supported native-equivalent aspect, composite back to exact master dimensions, then derive separate safe social exports without mutating the master |
| Regression test | For every template, lossless master dimensions/hash outside edit region remain unchanged; 4:5 export has documented safe crop |

### C16 — Fallback measurement is treated as valid QA

| Field | Finding |
|---|---|
| Symptom | Background/model pixels contaminate garment colour; high score or low score is misleading |
| Reproduction | Make cloth model unavailable or produce <2% matching coverage; code catches all errors and uses border/centre mask |
| Root cause | Measurement failure does not yield an unverified state |
| Evidence | `imaging.output_Apparel_mask`; `qa.score` |
| Severity | **High** |
| Correction | A mandatory measurement that cannot run is `unverified`, never pass. In the locked architecture use known edit/template masks and garment crop correspondences |
| Regression test | Missing weights, empty mask and wrong-category mask each block acceptance with explicit reason |

### C17 — Preview/display renditions alter appearance

| Field | Finding |
|---|---|
| Symptom | Preview appears softer, more compressed or slightly different from final download; user may judge wrong image/color from rendition |
| Reproduction | `render_preview` resizes and JPEG-encodes at quality 80; display normally JPEG quality 90 |
| Root cause | Deliberately protected delivery renditions are lossy, while UI does not explain that QA used the raw output |
| Evidence | `ai/protection.py:render_preview,render_display` |
| Severity | **Medium**; not a raw-generation defect |
| Correction | Keep protection, add explicit preview-rendering note, colour-manage rendition and use a stable review rendition with quantified delta from master |
| Regression test | Rendition metadata/profile and perceptual/colour deltas are measured; download hash corresponds to clean raw copy |

## 2. Suspected causes requiring controlled verification

These are hypotheses, not confirmed incidents.

| ID | Hypothesis | Why plausible | Verification experiment | Status |
|---|---|---|---|---|
| H1 | OpenAI may give disproportionate fidelity to earlier images | Garment is image 0; style is last; multiple references compete | Paid factorial test with library first vs garment first, identical mask/prompt, >=3 repeats per compatible pair | Blocked pending approval |
| H2 | Mask adherence may bleed beyond boundary | Provider documentation describes mask as guidance, not an exact pixel boundary | Checkerboard protected region; diff candidate before and after deterministic composite | Blocked pending approval; composite removes product risk |
| H3 | Logos/text are frequently corrupted | Generative image models commonly struggle with exact small glyphs; QA is blind | Six garments include exact logo/text; OCR + human transcription before/after | No local result |
| H4 | Hands/occluders create seams or garment inventions | No occluder masks; references contain varied poses | Include hand-over-garment and hair-over-shoulder templates in POC, label seam/occlusion failures | No local result |
| H5 | Non-sRGB phone uploads have material colour shifts | ICC is ignored/stripped | Canonical color target photographed/exported in sRGB/P3; compare decoded Lab and generated garment region | No local result |
| H6 | Stale signed saved-look URLs appear as missing/wrong previews | URLs are stored in localStorage and expire | Advance token expiry or reload later; resolve by output ID vs stored URL | Not executed |
| H7 | Concurrent jobs duplicate provider calls | Basic CAS exists, stronger migration fields/outbox are unused | Fault-injection integration test: worker crash after provider response/before commit, retry same task | Backend runtime unavailable |
| H8 | A build may package private library masters | Exploratory build produced root duplicates | Clean-room build, enumerate output/package hashes, inspect Docker/standalone deployment context | Reproduction/cause pending; treat as release blocker |
| H9 | Metadata cleaner may preserve/alter provider ICC inconsistently | It preserves ICC tags, but provider output profile is unknown | Fixture matrix through cleaner; pixel hash, profile hash and rendered Lab comparison | Service not run |
| H10 | Current configured model IDs may be unavailable or behaviorally different in production | Local config names custom/current routes; no paid call | One approved capability probe per model, log request ID/parameters/error only | Blocked pending approval |

## 3. Prompt engineering audit

### Active instruction groups

| Prompt behavior | Current intent | Product conflict |
|---|---|---|
| Different person/face | Avoid copying a private reference subject | Directly violates selected-library-model preservation |
| Pose/framing/camera copy | Recreate reference composition | Prompt cannot guarantee exact composition; fixed 2:3 canvas conflicts |
| Location/background copy | Match editorial scene | Regenerates background instead of preserving original pixels |
| Light/grade/grain copy | Match editorial aesthetic | Changes skin/garment colour and can add grain/flash/HDR artifacts |
| Subject-look copy | Hair/grooming/expression/gaze/accessories | Directly changes protected attributes |
| Customer look controls | Generate gender/skin/age/body/hair | General generator behavior, not fixed library selection |
| Custom prompt/tools | Flexible creative edits | Expands attack/error surface and contradicts narrow workflow |
| Garment facts/preserve text | Ask for colour/material/details | Useful context, but not a technical constraint or QA gate |

There are two contradictory “reference” concepts in the current system: the reference photograph is treated as a creative style to imitate, while the target product requires it to be the immutable base photograph. Prompt refinement cannot bridge that semantic mismatch.

### What should be technical, not prompt-only

- Person, face, hair, skin, body, pose, camera, background, composition, lighting outside the edit region: exact original-pixel composite.
- Editable extent: binary/soft masks with protected/occluder precedence.
- Template compatibility: deterministic manifest and refusal.
- Correct template/garment/job: immutable IDs, versions, hashes and lineage.
- Colour: ICC-to-sRGB canonicalization plus measured garment-only gate.
- Logo/text/print/structure: critical QA gates and human-reviewed POC labels.
- Acceptance: state machine that blocks keep/download on failed/unknown mandatory gates.

Prompt should only tell the provider how to render the garment inside the allowed region and how local folds/lighting should meet the original boundary.

## 4. Provider capability audit

### Current adapter behavior

| Capability | Adapter status |
|---|---|
| Multiple input images | Yes; garment + optional brand refs + style photo |
| Image editing | Yes, `images.edit` |
| Mask | Provider API can support masks, but DRAPECAM request/adapter does not |
| Native master dimensions | Provider supports constrained custom dimensions, but adapter always uses one configured `1024x1536` size |
| Aspect control | Provider supports constrained custom sizes; adapter has no per-template size/aspect selection |
| Output quality | Explicit `quality` |
| Deterministic seed | No; `attempt_nonce` is not sent to OpenAI |
| Input fidelity control | Not sent by adapter |
| Reference provenance | Partial; input labels/sizes recorded, `references` empty in photoshoot metadata |

OpenAI's current image-generation guide documents multiple-image edits and masks, states that the mask applies to the first input image, and warns that masking is prompt-guided rather than an exact shape guarantee: [OpenAI image generation guide](https://developers.openai.com/api/docs/guides/image-generation). Therefore:

1. The current garment-first order is wrong for a library-master mask experiment.
2. Even a successful provider mask does not establish exact protected pixels.
3. Deterministic original-pixel compositing is mandatory regardless of provider.
4. Provider suitability for garment logos, prints, texture and construction is unknown until the POC.

### Approval-gated experiment

Use two rights-cleared templates and two compatible garments (one solid, one logo/print) before the full POC. For each pair:

1. Canonicalize all inputs to sRGB and hash them.
2. Test library-first + editable mask + neutral locked prompt.
3. Test the current unmasked call only as the baseline.
4. Run three repeats per condition because the provider is nondeterministic.
5. Capture model, full non-secret request parameters, request ID, latency, usage/cost, raw output hash and failure reason.
6. Measure candidate protected-region diff before composite, then assert zero diff after composite.
7. Blind-rate garment identity, colour, logo/text/print, structure, seams and photographic integration.

No experiment should run until rights/release evidence, a written spend cap and data-handling approval exist.

## 5. Garment-fidelity QA audit

### Current scoring

`qa.score` performs:

- rembg `u2net_cloth_seg` selection by garment category, or a border/centre fallback;
- dominant output colour comparison to the first recorded source dominant colour;
- a custom Lab distance `sqrt((0.35*dL)^2 + da^2 + db^2)`, not CIEDE2000;
- a 64-bin a*b* histogram cosine similarity;
- weighted sum: colour 0.6, palette 0.4;
- optional style score that has default weight zero.

### Failure modes

- A blue blazer and blue T-shirt can appear similar to colour/palette despite being different garments.
- A removed white logo may barely affect a dominant blue histogram.
- A misspelled word, wrong zipper, pocket or button is invisible.
- Downweighting L* intentionally tolerates scene lighting, but also permits meaningful light/dark misrepresentation.
- Large zero-score distances (25 studio/35 lifestyle in the custom metric) are uncalibrated against customer labels.
- One overall score can hide a critical component. There are no hard failures.
- Segmentation failure is hidden by fallback instead of blocking verification.
- QA runs on the raw provider output before preview/display; there is no post-finish gate because no core finishing exists.

### Required separation

**Deterministic preservation gates:** template/garment IDs and hashes, mask validity/precedence, output dimensions, exact protected pixel equality, all changed pixels within approved region, no alpha/profile corruption.

**Calibrated garment-quality gates:** CIEDE2000 on canonical garment correspondences, logo/text/print feature/OCR checks, silhouette/component checks, texture/detail confidence and human labels. Until calibrated, output must be labelled experimental/unverified.

No aggregate score may override wrong logo/text/print, incompatible silhouette, protected-region change or unknown mandatory measurement.

## 6. Colour science and photographic quality

### Colour chain today

1. Source profile is ignored during `convert("RGB")`.
2. Re-encoded upload becomes untagged PNG.
3. Provider receives canonical-looking bytes that may already contain a colour error.
4. Prompt may request non-neutral reference lighting/grade.
5. Provider synthesizes garment colour under that light.
6. QA compares custom Lab signals from the same potentially misinterpreted source.
7. Preview/display resize and JPEG-encode the generated frame.
8. Clean download strips metadata but preserves an ICC profile if the provider supplied one; there is no validation that it did.

This chain cannot guarantee product colour.

### Tone and artifact findings

- “Soothing” should be primarily an acquisition/curation property of rights-cleared library masters. Current library labels/files include direct flash, film, fisheye, golden-hour and strongly colored studio looks.
- Genuine fabric texture, source photographic grain, provider-generated noise and JPEG artifacts are not separately classified.
- No core seam, blur, noise, oversharpening, HDR, plastic-skin or hand/anatomy gate exists.
- The separate enhancer can globally denoise, apply CLAHE and sharpen. It can erase stitching/fabric detail and change protected pixels, so it must not be applied to a lossless master.
- Corrective finishing, if needed after POC, should be restricted to the garment edit region, derive WB/exposure from adjacent original pixels and refuse any correction that worsens calibrated garment colour. Blending must remain inside the editable mask.

## 7. AI vs application-bug triage procedure

For every reported wrong image, collect non-secret identifiers before visually blaming the provider:

1. UI mode: explicit live/demo; auth state and 401 event.
2. Workspace, garment ID/hash, template ID/version/master hash, shoot/output/attempt IDs.
3. Source keys and input image labels/order/sizes/hashes.
4. Provider/model/request ID and whether mock provider ran.
5. Mask version/hash, prompt version/hash and request parameters.
6. Raw output hash, preview/display/clean key and hash.
7. Mandatory gate results and unknown/fallback flags.
8. UI output ID -> URL mapping and token expiry.

Classification:

- Wrong garment/template/master ID or a `mock-*` result: **application defect**.
- Correct inputs but changed protected candidate before composite: **provider behavior expected to be contained**.
- Protected pixels changed after composite: **compositor/application critical defect**.
- Raw verified output correct but preview wrong: **storage/UI mapping defect**.
- Raw and preview correct but perceived colour differs: **colour-management/display/rendition investigation**.

## 8. Regression suite proposals

| Suite | Required fixtures/assertions |
|---|---|
| Binding | Garment/template/shoot/output/attempt IDs and hashes survive retries; no mock/live mixing |
| Mask algebra | `final_edit = editable - protected - occluders`; feather subset of editable; exact dimensions |
| Composite | Byte equality on protected region; changes bounded to editable+feather; alpha/profile stable |
| Compatibility | Matrix accept/refuse with reason codes before credits/provider call |
| Prompt | Locked snapshot has no new-person, pose, hair, background, grain, grade or global-light changes |
| Provider contract | Master is first image; mask sent; size/quality explicit; request metadata recorded |
| Colour | ICC fixtures canonicalize; CIEDE2000 unit references; exposure-tolerant but hue-critical cases |
| Identity | Face/hair/body/background protected-change fixtures hard-fail |
| Garment criticals | Same-colour wrong garment, missing/wrong logo/text/print, pockets/buttons/zippers/sleeves/length hard-fail |
| Photo quality | Seam, blur, noise, skin smoothing, oversharpen and textured-knit negative control |
| Acceptance | Failed/unknown gate blocks keep/download/credit capture and cannot show “accuracy %” |
| Rendition | Raw/master linkage; preview clearly marked; profile/dimensions/hash provenance |
| Privacy/build | No private masters in web public or deploy output; customer gets only approved derivative thumbnails |
| Concurrency | Worker crash/retry/finalize faults do not duplicate paid calls or bind a stale artifact |

## 9. Recommended correction order

1. Make live/demo/provider/template/garment lineage explicit and fail live errors visibly.
2. Establish rights-cleared template masters, reviewed masks, occluders and compatibility.
3. Canonicalize input/template colour to sRGB once.
4. Add locked provider request contract and run the approval-gated capability experiment.
5. Composite original protected pixels deterministically.
6. Enforce exact preservation before any statistical QA.
7. Add critical garment gates and an `unverified` acceptance state.
8. Run the <=30-pair POC with blind human labels, latency and cost.
9. Only then add bounded garment finishing or another provider if measured failure categories justify it.

## Independent conclusion

The current system is hallucinating because it is designed to generate a new editorial photograph, not to preserve a photograph. Prompts, style copying and lenient colour QA reinforce that behavior. The highest-leverage correction is not another model: it is changing the contract to a rights-cleared library master with reviewed masks, compatibility refusal, deterministic compositing and hard acceptance gates. The provider can then be evaluated solely on the garment pixels it is allowed to propose.

## 10. Framing and visibility invention (addendum)

### C18 — Nothing prevents invented body regions or scene extension

**State:** EXISTING risk, confirmed by code path. The provider returns a fixed `1024x1536` frame (C15) produced from a whole-frame unmasked edit (C1). Nothing compares the output's framing, crop, visible body regions or view direction with the library photograph. A provider that "completes" a half-body reference to show trousers and shoes, turns a back view to the front so a front print is visible, or straightens a seated pose produces an output that passes current QA, because QA only measures clothing colour.

**Required control (PROPOSED):** framing is not something the provider is asked to respect. It is enforced by three mechanisms that need no new model:

1. **Pre-generation refusal.** The compatibility engine reads the template's human-verified visibility record (visible regions head/torso/upper arms/forearms/hands/hips/thighs/knees/calves/feet, framing class, view direction, pose class, occlusions) and refuses any garment whose meaningful display needs a region the frame does not show. Examples: footwear on a template without visible feet; trousers on a half-body template; a front-only graphic on a back-view template; a full-length dress on a template cropped at the hips.
2. **Pixel-level containment.** The canonical output is the library master with only editable-envelope pixels replaced (section 14). Canvas size, crop, pose and every pixel outside the envelope are copied from the master, so extension is technically impossible, not merely discouraged.
3. **Coverage rule for envelopes.** An editable envelope may only *cover* pixels with garment. It may never *uncover* what the original garment hides. Swapping a long-sleeved garment for a short-sleeved one would require inventing an arm; replacing trousers with shorts would require inventing legs; replacing a loose coat with a slim top would require inventing background behind it. These pairs are refused (or, for small silhouette differences, limited to a declared feather tolerance), never generated.

### C19 — "Matching the reference" by prompt invites change instead of preventing it

**State:** EXISTING (commit `43d923b`). The prompt asks the provider to reproduce the reference's hair, styling, expression and background. Because the provider regenerates every pixel, this instruction is at best an approximation and at worst a request to reinterpret those properties. Under the locked architecture these properties are copied from the master by the compositor; the prompt must not mention them. This is an **application-level cause** (the system asks for reconstruction), not a provider hallucination.

## 11. Complementary clothing (addendum)

### C20 — Complementary clothing is changed without permission or record

**State:** EXISTING risk. Whole-frame generation lets the provider alter trousers, shoes, innerwear and accessories freely. No mask separates target from complementary clothing; QA cannot tell which garment is the uploaded product, and nothing records whether complementary clothing changed.

**Required control (PROPOSED):**

- **Default is keep.** Complementary clothing pixels are protected unless a coordination rule explicitly unlocks a named visible slot.
- **Coordination rules are data, not prompts.** A versioned rule table keyed by (uploaded category, template, slot) states whether the slot may change and to what constrained palette (plain, unbranded, solid neutrals chosen to avoid clashing with the product). Example: an uploaded dark hoodie may unlock visible light-blue jeans only if a contrast rule flags a clash; otherwise the jeans are kept.
- **Separate masks.** `target[slot]` and `complementary[slot]` masks are disjoint by construction. Protected and occluder masks override both.
- **Separate QA.** The uploaded product is judged by garment-identity gates against the upload. A changed complementary slot is judged only by restraint gates: no text, no logo-like high-contrast marks, no pattern beyond a declared low-texture threshold, colour within the rule's palette, no accessories added (pixel change confined to the slot mask).
- **Record.** Every output stores which slots changed, the rule ID/version and the reason.

## 12. Hallucination class control map (addendum)

Each class is assigned a primary cause type, a preventive control and a detecting gate. "Provider" means the model produced it inside a region it was allowed to edit; "application" means our system asked for, allowed or mislabelled it. No row relies on prompt wording as its guarantee.

| Hallucination | Today's dominant cause | Preventive control (PROPOSED) | Detecting gate (PROPOSED) | Residual risk |
|---|---|---|---|---|
| Incorrect garment substitution | Application (unmasked whole-frame edit, C1) + provider | Masked edit restricted to target envelope; correct garment bound by hash | Garment identity gates: silhouette, colour, print/texture, construction checklist | Provider can still render a similar-but-wrong item inside the mask |
| Invented logos | Provider | Plain/no-logo instruction is advisory only; complementary slots unlocked only with no-text palette | Logo/text presence check vs upload's declared logo/text (keypoint match on garment crop; review-required when the upload declares any logo/text, until a verified automated gate exists) | Small marks below detector resolution |
| Incorrect text | Provider | Same as above | Text regions declared in garment analysis are review-required until an OCR gate is justified by experiment | High until verified |
| Missing garment details | Provider + application (no declared critical details) | Customer-confirmed critical-detail checklist (pockets, zips, buttons, hood, drawcords, print location) | Checklist verified by human review in POC; automated component checks later if justified | Medium |
| Changed identity / hair / expression / pose | Application (C2, C3, C19) | Compositor copies face, hair, skin and pose pixels from the master | Exact protected-pixel equality on canonical master | Zero outside the envelope by construction; inside the envelope boundary, see feather rule |
| Invented body regions / shoes / trousers outside framing | Application (no visibility model, fixed canvas) | Visibility-based refusal + coverage-only envelopes + canvas copied from master | Canvas size/crop equality; changed-pixel bounds inside envelope | None by construction once refusal rules are correct |
| Changed background | Application (C1) | Background is protected | Exact protected-pixel equality | None by construction |
| Incorrect shadows | Provider (inside envelope) + application (prompt asks for copied light) | Neutral prompt; cast shadows outside the envelope are copied from the master | Shading continuity: luminance gradient across envelope boundary vs master; human review in POC | Medium |
| Unnatural lighting on garment | Provider | Garment-only tone correction from adjacent master pixels (masked finishing) | Garment tone delta vs adjacent original pixels; colour must not worsen after finishing | Medium |
| Distorted hands | Application (hands editable today) | Hands are protected; hand occluders override envelopes; templates where hands overlap the garment heavily are refused or need hand occluder masks | Protected-pixel equality covers hands | Low |
| Unwanted noise | Provider + re-encoding | Lossless canonical pipeline; no lossy step before verification | Garment-region noise vs reference profile and upload (wavelet noise estimate) | Low-medium |
| Artificial fabric textures | Provider | Upload at adequate resolution; refuse blurry uploads (existing check) | Texture-energy comparison of garment crop vs upload; review-required on large deviation | Medium |

## 13. Garment identity QA vs photographic aesthetic QA (addendum)

The two families answer different questions and must never be combined into one score.

**Garment identity QA** asks "is this the customer's product?" It is mandatory and blocks acceptance. Gates (all PROPOSED; first versions use NumPy/OpenCV/PyWavelets already installed):

- Colour: CIEDE2000 between canonical-sRGB garment regions of upload and output, with lighting-normalised comparison and a separate absolute check.
- Silhouette: output garment mask vs the template's target envelope and the category's expected shape (coverage, sleeve and hem positions).
- Print and logo: presence, location and keypoint agreement (ORB/SIFT in OpenCV) between upload crop and output crop.
- Text: presence agreement; exact text is review-required until a justified OCR experiment.
- Texture and material: band-pass/wavelet energy and orientation statistics of the garment region vs the upload, tolerant of scale.
- Construction: customer-confirmed critical components; human-verified in POC, automated only where an experiment proves reliability.

**Photographic aesthetic QA** asks "does the edit look like it was shot in this photograph?" It is mandatory but measured **relative to the template's reference profile**, never against absolute ideals:

- White balance, temperature, tint, exposure, contrast, highlights, shadows, black level, fade, saturation, vibrance, dynamic range: garment-region and boundary statistics compared with adjacent master pixels and the reference profile.
- Film grain, unwanted noise, sharpness, clarity: wavelet noise/grain estimates and Laplacian/gradient energy relative to the master's local values.
- Seams and boundaries, natural shadows, folds, compression artifacts: boundary-band gradient continuity, blockiness detection, and POC human review for folds.

**Unknown handling (both families):** a gate returns `pass`, `fail` or `unknown`. Any `unknown` in a mandatory gate yields `review_required` (not keepable, not downloadable until a human reviewer records a pass) or `failed`; it is never automatically treated as a pass. A measurement error, empty mask, missing reference profile or segmentation fallback is `unknown`, not a degraded score.

**Template retirement:** if a reference profile is outside the premium bounds (excessive noise, heavy grade, fisheye distortion, extreme flash), the template is retired or replaced. Protected pixels are never "corrected" to fit.

## 14. Canonical verification vs export derivatives (addendum)

- The **canonical composite** is a lossless sRGB PNG at the library master's exact dimensions. Protected-pixel equality and all mandatory gates run on it, before any resize, watermark, compression or format change.
- **Export derivatives** (protected preview, on-screen display, Instagram export, full-resolution download) are produced from the verified canonical composite by a versioned, deterministic recipe. Their check is provenance (derived from master hash X with recipe version Y), not pixel equality, because resizing and JPEG encoding necessarily change pixels.
- Watermarks apply only to previews, never to the canonical composite.
- An export may not crop, pad or reframe in a way that violates the template's framing. Instagram aspect handling is an open decision (plan section 19).
- Corrective finishing produces a new canonical candidate that must pass every mandatory gate again; the unfinished composite is retained.

## 15. App-level bug vs provider hallucination: addendum triage rules

Extending section 7:

1. If the wrong pixels lie **outside** the editable envelope in the canonical composite, it is an application bug (compositor, mask or binding), never a provider hallucination.
2. If the output shows a region the template does not show, it is an application bug (refusal rule or canvas handling).
3. If the wrong garment, template or reference was bound (hash mismatch), it is an application bug.
4. If a complementary slot changed without a recorded rule, it is an application bug.
5. Only defects **inside** a correctly bound, correctly masked envelope are attributed to the provider, and they are handled by targeted garment-only repair (one bounded retry inside the target mask), then `review_required` or `failed`.
