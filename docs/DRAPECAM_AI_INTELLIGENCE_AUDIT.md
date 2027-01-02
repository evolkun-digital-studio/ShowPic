# Drapecam AI Intelligence audit — 2027-01-01

> Baseline audit: this document's inventory describes the starting system. Subsequent implementation,
> fixes, current verification and remaining work are tracked in
> [progress](DRAPECAM_AI_IMPLEMENTATION_PROGRESS.md) and
> [continuous learning](DRAPECAM_CONTINUOUS_LEARNING.md). The running Supabase application's optional
> intelligence features were not activated or migrated by this work. Treat synthetic and historical-source
> evidence separately from real image-quality, neural-inference and current-trend validation.

Scope: current `feat/testing`, migrations through `0026`, installed runtime, frontend/backend source,
existing documentation/tests. December 24 documents describe another commit; they are historical evidence.
No Supabase data was changed by this audit. Separate read-only investigations covered learning, vision,
and frontend/admin paths; they made no code changes or paid calls.

## Runtime and data flow

Next.js/React/TypeScript → API proxy → FastAPI/SQLAlchemy → Supabase PostgreSQL session pooler (5432),
Redis/Celery and S3 storage. Generation uses the existing OpenAI image adapter. The scanner uses
`gpt-4.1-mini-2025-04-14`; its earlier real jacket smoke took 12.52s, not a benchmark percentile.
Active development overrides include QA_ALLOW_UNVERIFIED=true and face/scene variation ON. SFace weights,
identity calibration and approved-mask assets are absent. Strict preservation is not established live.

Upload → pixel classification/details/quality → hash-bound VERIFIED proof → model/reference preflight →
legacy/locked/identity prompt → existing provider → finishing/compositing → measured QA/UNKNOWN checks →
output attempt/protected renditions → keep/redo/download → consent-gated feedback → fixed corrections and
periodic workspace preference training. The last part is not a general incremental fashion learner.

Testing uses local `drapecam_intelligence_test`, Redis 9/10, bucket `drapecam-intelligence-test`, blank
provider key and explicit test pools. Default application URLs point to Supabase and must never be reset.

## Capability inventory

| # | Capability | Previous status | Paths, functions, entities/endpoints and tests | Missing work |
|---|---|---|---|---|
| 1 | DINOv2 | NOT IMPLEMENTED | No adapter/weights; torch/transformers absent | Model resources, licensing and inference proof |
| 2 | OpenCLIP | NOT IMPLEMENTED | open_clip/torch absent | Cross-modal adapter and inference |
| 3 | SigLIP2 | NOT IMPLEMENTED | No runtime/weights | Semantic adapter and resources |
| 4 | FashionCLIP | NOT IMPLEMENTED | No runtime/weights | Fashion inference and validation |
| 5 | Garment extraction | OPERATIONAL smoke; PARTIALLY IMPLEMENTED | `ai/garment_analysis.py:infer,decide`, worker; `/v1/Apparels/{id}/events`; `test_garment_validation/policy` | Orientation/aesthetic/season/layering/box dimensions; benchmark |
| 6 | Vector retrieval | IMPLEMENTED BUT DISCONNECTED | garments/outputs.signature Vector(64), HNSW; exporter dedup query | Model-space-aware runtime retrieval |
| 7 | Garment similarity | PARTIALLY IMPLEMENTED | `qa.score`, RGB and a*b* histograms; `test_qa` | Structural/semantic features; spaces are incompatible despite same dimensions |
| 8 | Fashion compatibility | NOT IMPLEMENTED | Fixed vocabulary in `ai/prompts.py` | Candidate plans/features/ranking/exposure |
| 9 | Logo detection | PARTIALLY IMPLEMENTED | Multimodal scanner observations | Localization/dimensions/output checks |
| 10 | OCR | PARTIALLY IMPLEMENTED via scanner | `Details.printed_text`; no OCR library | Aligned OCR/readability comparison |
| 11 | Colour accuracy | PARTIALLY IMPLEMENTED | `qa.weighted_delta_e`, CIE76-like distance; colour tests | CIEDE2000/alignment/calibration; neutral 0.5 missing-input fallback is not evidence |
| 12 | Fabric comparison | NOT IMPLEMENTED beyond observations | Scanner material/texture fields; mandatory UNKNOWN | Aligned texture checks and calibration |
| 13 | Segmentation | OPERATIONAL installed models | `imaging.output_Apparel_mask`; rembg/ORT cloth/human/isnet (~176/176/179MB) | Resource isolation and explicit fallback availability |
| 14 | Reference preservation | PARTIALLY IMPLEMENTED | `locked/{preflight,masks,composite,verify}`, `identity/engine`; reference/model tests | Approved masks, missing mandatory garment checks, active overrides |
| 15 | Customer feedback | OPERATIONAL source wiring | `learning/router`, generation_feedback; output feedback endpoints; learning tests | Separate operational collection/training; stars/preferred image |
| 16 | Written feedback | OPERATIONAL with gaps | `ImageFeedback.tsx`, `interpret.process/by_model`, written tests | Queued OFF/consent checks and pre-provider PII redaction |
| 17 | Training collection | IMPLEMENTED; count unmeasured | Export views/scripts, training_consents, reviewed classifier export, MLflow | General memory/example records and provenance |
| 18 | Incremental learning | NOT IMPLEMENTED | Existing learner is batch gradient descent | Test-then-train/replay/checkpoint/concurrency/drift |
| 19 | Batch retraining | IMPLEMENTED for preference ranking | `learning/model.evaluate`, `runtime.tick/train_workspace`, learning_runs | Shadow/approval/rollback; no image-provider training |
| 20 | Fashion crawling | NOT IMPLEMENTED | No source/crawl runtime tables or modules | Permissions, safe connector, attribution and scheduling |
| 21 | Intelligent styling | NOT IMPLEMENTED | Legacy style text; locked complementary preservation rule | Opt-in reference-safe planner/workflow switch |
| 22 | Recommendations | IMPLEMENTED for best output | `runtime.learned_best` → shoot responses; heartbeat/consent/revision gates | Outfit ranking/history/preferences |
| 23 | Model versioning | PARTIALLY IMPLEMENTED | LearningRun, prompt constants, provider IDs, ml/tracking | Immutable object artifacts/registry/deployments/rollback; retirement erases coefficients |
| 24 | Admin controls | OPERATIONAL single-switch path | `modules/admin/settings`, `/admin/settings`, learning_settings; admin tests | Independent controls, Intelligence dashboard |
| 25 | Failure analysis | PARTIALLY IMPLEMENTED | Scalar retry, CorrectionOutcome, fixed corrections, attempt errors | Terminal events, taxonomy, bounded targeted repair records |

## Findings and integration constraints

- `runtime.record` labels every redo negative. New policy requires ambiguous redo to remain unlabelled.
- `interpret.process` neither rechecks the master switch/consent before inference nor before persistence.
  `by_model` sends raw comments externally. Existing fixed enums and injection-resistant instructions stay.
- `runtime.retire_models` erases coefficients. Current batch training activates after evaluator approval,
  without a manual shadow/deployment/rollback lifecycle.
- No universal terminal-generation event. Reuse existing outbox/leases; cover success, `fail_output`,
  `fail_shoot`, and the sweeper's separate raw-SQL failure branch. Savepoints must isolate learning failures
  from generation and credit transactions. Download-request events must not claim completed transfers.
- Consent withdrawal currently purges feedback and LearningRun only; new records/artifacts must participate.
- Learning jobs share the realtime generation process. Isolate heavy work and protect Supabase pool limits.
- New features default OFF and must not query new tables in the running Supabase app before local-tested
  migrations and explicit activation. Normal generation must survive missing optional intelligence.
- Styling cannot weaken anchor, identity, pose, background or framing locks. Without approved supporting
  edit regions, recommendations cannot honestly authorize modifying supporting clothes.
- Historical catalogue/museum metadata is fashion knowledge, not evidence of current popularity. External
  permissions and dates must be explicit; fixtures and synthetic labels are never current live evidence.

## Frontend seams

Main shoot DTOs are `lib/locked-shoot.ts`, `lib/model-shoot.ts` and `studio-api.ts`. Scanner uses backend SSE
plus polling. Written feedback is already visible without selecting a negative rating when available,
but API availability is coupled to learning ON. Admin navigation is in `admin/(protected)/layout.tsx`;
the protected admin proxy allowlist must admit a new Intelligence namespace. Reuse `adminFetch` and forms.
No crawler/trend/styling/personalization screens currently exist. Settings copy overstates outfit learning.

## Baseline

Working tree initially clean, branch `feat/testing`; source inventory/docs/migrations inspected.
Frontend baseline: **75 tests passed**, 21 suites; typecheck exit 0. Worker inventory confirms
rembg/ORT/cv2 installed; torch/transformers/open_clip/timm/easyocr/pytesseract absent. Fresh isolated
backend baseline and phase verification results are appended to the implementation progress evidence log.
Historical test reports are not promoted to fresh runtime evidence.
