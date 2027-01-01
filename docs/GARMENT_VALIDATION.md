# Garment validation implementation and audit

## Live configuration verification — 2027-01-01

After explicit customer approval for billable scanning, configured the private local `.env` with
`GARMENT_VISION_MODEL=gpt-4.1-mini-2025-04-14` and recreated the local API and worker. Both services
reported the pinned model and an existing API key. A real image-input scan of the customer's failed
upload identified a denim jacket and returned `ACCEPTED`; deterministic quality checks reported no
hard issues and a `low_resolution` warning. Classification plus secondary detail verification and
quality checking took 12.52 seconds for this single sample. Results were cached for the normal retry.
The customer's saved garment status was not modified by this diagnostic, and no generation credits
were deducted. This is a live smoke test, not an accuracy benchmark or a p50/p95 measurement. The
earlier implementation-stage statements below about no paid calls describe that earlier stage.

## Root cause

The original `workers.pipeline.analyse_Apparel` decoded the upload, optionally ran safety moderation,
measured resolution/blur/exposure, extracted a colour palette and histogram, then assigned `ready` whenever
the quality issue list was empty. It copied the customer-supplied category into garment metadata.
There was **no object-identification inference**. Safety moderation is not product identification. A sharp,
well-exposed frying pan therefore legitimately passed those old checks. Confirmation and shoot creation
trusted that status. The frontend waited for the backend result, but that result established image quality
only. The explicit browser demo also has simulated timing/results; it remains visibly labelled as demo.

## Implemented pipeline

Upload signing and storage ownership checks remain in place. Creating an Apparel enqueues analysis
immediately after a successful upload. The Celery task atomically claims `UPLOADED` and publishes actual
database stages: `SCANNING`, `CLASSIFYING`, `ANALYSING`, `QUALITY_CHECK`, then `VERIFIED`, `REJECTED`,
`NEEDS_REVIEW` or `FAILED`. A duplicate delivery cannot reclaim an active or finished scan. Run IDs fence
late worker writes. The sweeper fails lost/stuck scans. Scanning does not debit credits.

Classification uses the existing OpenAI client/infrastructure through a dedicated image-input structured
Responses adapter. It receives image pixels, not filenames, user categories or dimensions as class hints.
Only classification copies are resized (1024px JPEG); generation masters retain the decoded original grid.
Pydantic validates a closed hierarchical fashion taxonomy plus explicit `non_garment` and `unknown` classes.
The open-ended non-garment category handles unseen objects; rejection is not a blacklist.

A clear unsupported/non-garment result exits before detail inference. Every supported candidate requires
a second reading which also extracts visible attributes. Both readings must agree on category/subcategory,
one primary product, adequate visibility and usability. Different/uncertain views cannot verify a product.
The prompt treats a matching shoe pair as one product, excludes printed graphics from product counts, and
allows a clear target worn by a person. These semantic behaviours still need real-image evaluation.

Details include colours, visually identifiable material, pattern, sleeves, collar, closure, neckline, fit,
silhouette, visible buttons/zippers/pockets/logos/text/embroidery/texture/design elements. Uncertain values
remain null/empty. Existing confirmation fields are populated from the result. Editable notes summarize
additional visible attributes within the existing 500-character limit. No non-garment/manual correction can
override eligibility. Confirmed corrections retain the existing generation prompt integration.

Deterministic resolution, blur and exposure checks run independently, in parallel with visual inference.
Visual observations add cropping, occlusion, background, compression and logo-visibility checks. Recognizable
images down to `GARMENT_MIN_RECOGNIZABLE_SIDE` (256px) may carry a low-resolution warning; unusably small or
blurred images fail. This is separate from product identity, so a high-resolution pan is still rejected.

## Eligibility and security

`require_verified` is shared by confirmation, both shoot options, reference/model navigation endpoints,
garment-based tools, redo and the generation worker. The worker compares the current proof to the proof
pinned at shoot creation before any generation call. Rejected/failed/unverified inputs are blocked before
credit holds. Existing reference-locking engines and Supabase connection mechanisms are unchanged.

The proof binds garment/workspace/uploader, asset version, ordered source keys and SHA-256 hashes,
generation category, full-resolution clean/back master keys/hashes, vision model and policy version.
Original upload keys can be overwritten by an unexpired signed upload URL: content is therefore rechecked
at authoritative gates. Generation uses server-owned immutable master keys. Image/model/policy changes
invalidate eligibility. Legacy quality-only `ready` rows must be scanned again; metadata backfills cannot
manufacture verification. The existing 30-day cleanup retires raw originals with a durable hash record,
keeps source identity stable, and continues validating immutable masters. If a retired raw key reappears,
its bytes are checked again. Changes to confirmed descriptive fields do not alter the proof.

## Real-time interface

Authenticated fetch-based garment SSE emits actual snapshots; the UI switches to authenticated polling if
streaming fails or does not finish within the stream window. The 120-second monitor deadline produces a
retryable failure. A failed scan never produces garment fields or Continue eligibility. Abort signals and
per-selection run counters fence old stream/poll/upload results after replacement or unmount. A mutable
busy ref prevents duplicate submissions. The original photo remains visible under a subtle scan line;
there are no artificial progress percentages or time-based completed stages.

## Provider setup and capability boundaries

Set `GARMENT_VISION_MODEL` to a pinned image-input, structured-output model available to the operator's
OpenAI account, alongside `OPENAI_API_KEY`, in API and worker environments. Do this only after approving
the provider cost. `GARMENT_VISION_TIMEOUT_SECONDS` defaults to 20 seconds per call. No provider call or
production deployment was made during this work. Empty/missing provider configuration fails closed;
image-generation mock mode cannot grant verification.

The generation map is explicit. Current upper/lower garments and dress/gown/lehenga/saree map to existing
generation categories. Recognized footwear, accessories, jumpsuits, overalls and suits remain unsupported
because the existing garment-region/preflight pipeline does not establish support for them. Recognition
alone never enables generation. There is no supported-footwear accuracy claim.

SigLIP/OpenCLIP/FashionCLIP were not present in the classification infrastructure. Existing rembg ONNX is
used for output garment QA, not general object identity. Reusing the current multimodal provider avoids
adding a second model stack and model downloads. SAM2 is not used. A local calibrated classifier remains
a future option requiring a labelled validation set and deployment resources.

The model supplies no calibrated confidence. `confidence` is null and `confidence_kind` is
`uncalibrated_vision`. Experimental 90%/70% probability thresholds are **not implemented as fabricated
LLM confidence gates**. Every candidate takes secondary verification. Two readings of the same model are
not statistically independent and can share mistakes. Calibrated thresholds require held-out labels and
a suitable calibrated model before a single-reading fast path can be enabled.

## Learning and benchmark

Customer correction proposals are collected only when self-learning, current ML consent and separate
current training consent all permit it. Admin review checks image hashes and current consent again.
Proposals never change eligibility or automatically become labels. A workspace-scoped export includes
only approved reviewed examples with unchanged images; it can feed an offline classifier training/evaluation
process. Turning learning off leaves normal scanning fully enabled.

The existing learning trainer is an output-preference ranker; it cannot retrain the hosted vision classifier.
No classifier retraining/model promotion has been performed or automatically wired to customer feedback.
This remains an explicit limitation pending a supported training target, sufficient reviewed data and an
evaluation/promotion process. Exported datasets must follow existing consent-withdrawal/retention rules.

See [benchmark instructions](../backend/benchmarks/garments/README.md). The representative manifest lists
23 cases but contains no supplied labelled photographs. The evaluation command is protected by explicit
`--allow-paid-inference`; it reports class accuracy, non-garment false acceptance, supported-product false
rejection, unknown/failure rate, per-category accuracy, average/p50/p95 latency and individual predictions.
It makes no claims based on synthetic rectangles or mocked responses.

## Verification results

Frontend: 75 tests passed, including actual transport-monitor transitions, polling fallback, rejected
navigation eligibility, cancelled in-flight results and timeout/transport retry handling. TypeScript
`next typegen` plus `tsc --noEmit` passed. These are logic/contract tests, not browser screenshot tests.

Backend: the focused regression run passed **91 tests in 116.84s**, including the 52 taxonomy/adapter policy
cases, validation/security/lifecycle checks, reviewed learning exports, all three garment tools, Supabase
transaction/lease regressions and category-to-reference-slot mapping. Evidence:
`backend/garment-validation-results.xml`. An earlier broader run passed 130 cases before encountering one
obsolete test fixture for the `other` upload hint; that fixture and regression were updated and passed in
the focused run. The broader passes include full shoot/credit/redo/recovery workflows, back views and
reference-locking checks. These are separate runs, not a claim that the entire repository suite passed.
The final rerun passed **24 tests in 55.23s**, repeating security/lifecycle checks with strict 409 assertions
for both shoot options and running the existing selected-model identity generation workflow. Evidence:
`backend/garment-validation-final.xml`. Counts overlap the 91-test run and must not be added together.
The database is `studio_garment_validation_test`, Redis databases 7/8, and bucket `studio-garment-test`.
AI providers are explicitly mocked; no real classification accuracy can be inferred from this suite.
Inline Celery tests require explicit test connection pools because the outbox transaction stays open
while eager tasks execute; a one-connection inherited setting caused two initial environment failures.

Persisted **mock-provider worker** timings from that isolated run (33 scans): average **150.12ms**, p50
**159ms**, p95 **255.2ms**. First-classification stage timings (30 samples): average **36.53ms**, p50
**30.5ms**, p95 **58.75ms**. These measure real preprocessing/storage/worker overhead around synthetic
images and mocked observations; they are **not AI inference latency** and do not establish the real-model
performance targets. Failed scans are included where timing was persisted. Classification-only samples
exclude three failures without a completed classification stage.

Python compile checks and `git diff --check` passed. Frontend lint could not start because the existing
ESLint config imports `eslint-config-next/core-web-vitals` without a resolvable installed export. The cached
Python linter launcher also lacked its executable. No lint-clean claim or browser E2E claim is made.
Installed-SDK introspection confirmed that `client.responses.parse` supports the structured `text_format`
argument without making a network request. This verifies adapter availability, not a real provider response.

Real classification accuracy, non-garment false acceptance, valid false rejection, unknown rate and
real-provider average/p50/p95 latency: **not measured**. No labelled real-image corpus or authorized paid
inference run was provided. The <2s classification/<5s total targets remain engineering goals. Worker
timings exclude upload/queue latency and include cache hits; benchmark timings exclude quality checks.

## Changed files

- Backend inference/policy: `backend/app/ai/garment_analysis.py`, `backend/app/workers/garment_analysis.py`.
- Enforcement and lifecycle: `backend/app/modules/garments/router.py`, `backend/app/modules/shoots/router.py`,
  `backend/app/modules/model_identities/router.py`, `backend/app/workers/pipeline.py`,
  `backend/app/workers/tasks.py`, `backend/app/db/models.py`, `backend/app/ai/prompts.py`.
- Configuration: `backend/app/core/config.py`, `.env.example`.
- Frontend: `apps/web/src/lib/{garment-scan,studio-api,api,types}.ts`,
  `apps/web/src/app/shoot/ShootFlow.tsx`, `apps/web/src/app/shoot/model/ModelShootFlow.tsx`.
- The older garment tool picker also uses the shared monitor: `apps/web/src/app/model-shoot/[tool]/page.tsx`.
- Benchmark/learning tools: `backend/app/scripts/{benchmark_garments,garment_scan_metrics,export_garment_classifications}.py`,
  `backend/benchmarks/garments/{manifest.example.json,README.md}`.
- Tests: `apps/web/tests/garment-scan.test.ts`, `backend/tests/{test_garment_validation,test_garment_policy,test_garment_learning,vision_fixtures}.py`,
  updates to backend `conftest.py`, `fixtures.py`, `test_Apparel_analysis.py`, `test_flow.py`,
  `test_garment_back.py`, `test_reference_locked.py`, `tool_case.py`.
- Documentation: this report and `README.md`.

Substantial validation changes already existed uncommitted when this task started. They were preserved,
audited and extended. This inventory describes the resulting working-tree implementation as a whole.
