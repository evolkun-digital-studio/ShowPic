# ShowPic ML, performance, and scalability audit

Bottom line: do not ship RAG, new embeddings, SAM, DINO, or another vision model yet. The highest-confidence work is instrumentation and correctness. ShowPic already has a sensible asynchronous foundation, but several lifecycle defects can strand jobs or credits, the current QA covers only colour, and the measured feedback needed to justify ML expansion does not exist.

This was a read-only audit of branch ref/newidea at commit 4ad389e. No repository files were changed. Full tests were not run because their setup recreates a test schema; source, migrations, tests, the running Compose topology, Celery state, Redis state, Postgres contents, and provider SDK were inspected instead.

Evidence labels used below:

- FACT FROM CODE — directly verified in source.
- MEASURED RESULT — observed in the local running stack; not a production baseline.
- INFERENCE — follows strongly from code/topology.
- HYPOTHESIS — requires an experiment.
- RECOMMENDATION — proposed action.

———

## A. Executive Summary

1. FACT FROM CODE: Current QA measures only garment-region colour and palette. It does not evaluate logos, print, texture, structure, silhouette, pockets, buttons, zippers, collars, sleeves, fit, or length.
2. FACT FROM CODE: A QA score below 0.80 triggers a second full paid generation, even though the score is only colour-based and no correlation with keep/redo behaviour has been established.
3. FACT FROM CODE: OpenAI generation does not receive the stored seed. The second attempt is another stochastic request with the same explicit inputs, not a controlled “new-seed” retry, and the recorded seed cannot reproduce the output.
4. FACT FROM CODE: Shoot creation commits the shoot, credit hold, and outputs before enqueueing. A broker failure can leave a permanently queued shoot with credits held. Idempotent replay does not repair it.
5. FACT FROM CODE: Redo has the same commit-before-enqueue gap and can leave an output permanently pending.
6. FACT FROM CODE: Failed output → redo → keep has a credit defect. Failure releases the hold, redo creates no new hold, and keep then requires a hold. A one-image shoot will deterministically raise hold_exhausted.
7. FACT FROM CODE: One Celery worker consumes generation, analysis, exports, and maintenance. Eight outer worker threads can create four inner image threads each, permitting up to 32 image lanes plus ONNX threads in one process.
8. FACT FROM CODE: Late acknowledgement is enabled, but worker-loss recovery is incomplete. A dead worker can leave outputs generating; redelivery does not reset them to pending.
9. FACT FROM CODE: Garments and outputs each have a 64-dimensional pgvector field, but they encode different things—RGB histogram versus ab histogram. No vector-distance query exists. The HNSW indexes are unused.
10. FACT FROM CODE: Garment upload accepts up to five front/back/detail images, but analysis and normal shoot generation use only the first image.
11. FACT FROM CODE: Some result screens poll while SSE is active; the primary shoot flow polls every 1.5 seconds without SSE and fetches both shoot and garment every time.
12. FACT FROM CODE: Input artifacts, garment signatures, brand-model images, and image transforms are repeatedly downloaded or recomputed per output. Preview generation decodes the result twice and performs three object-storage writes before publishing readiness.
13. FACT FROM CODE: Proxy file mode is the default. Browser uploads and image downloads traverse Next.js and FastAPI, despite direct presigned storage support.
14. MEASURED RESULT: The local database contained only eight provider calls. Their observed p50/p95/p99 were approximately 31.96/33.68/33.91 seconds. This is too small and non-production to establish a latency baseline, but it confirms provider generation dominates that local sample.
15. RECOMMENDATION: P0 must be instrumentation and lifecycle correctness. SigLIP2, DINOv2, fashion parsers, detail detection, local LPIPS/SSIM, and retrieval should remain controlled experiments until SHOWPIC_FIDELITY_BENCHMARK_V1 exists.

———

## B. Current Architecture

This Mermaid diagram uses features the terminal renderer doesn't support.
flowchart LR
    U[Browser / Next.js App Router]
    N[Next.js same-origin /api rewrite]
    A[FastAPI]
    PG[(Postgres + pgvector)]
    R0[(Redis DB 0\nrate limits + Pub/Sub)]
    R1[(Redis DB 1\nCelery broker)]
    S[(MinIO locally / R2 intended)]
    W[Single Celery worker\n8 outer threads]
    V[CPU ONNX\nu2net_cloth_seg]
    O[OpenAI image + moderation]
    C[Metadata cleaner\nGunicorn 1x4]
    B[Celery Beat]

    U --> N --> A
    A --> PG
    A --> R0
    A --> S
    A --> R1
    R1 --> W
    B --> R1
    W --> PG
    W --> S
    W --> V
    W --> O
    W --> C
    W --> R0
    R0 --> A
    A --> N --> U

### Source-verified discovery ledger

| FILE | FUNCTION/CLASS | CURRENT BEHAVIOUR | WHY IT MATTERS |
|---|---|---|---|
| next.config.mjs | nextConfig | Next.js 16 standalone app proxies all /api/* traffic to FastAPI; proxy bodies allow 25 MB and requests may remain open for 10 minutes. | API traffic, file bytes, polling, and SSE all traverse Next.js. |
| studio-api.ts | getShoot | Fetches the shoot and then the garment on every refresh. | A 1.5-second shoot poll becomes two authenticated API calls and at least two membership lookups. |
| security.py | _resolve | Every authenticated request verifies JWT and queries members. SSE takes its bearer token in the query string. | Polling amplifies DB traffic; URL tokens can leak into proxy/access/telemetry logs. |
| garments/router.py | create_Apparel | Runs blocking S3 HEAD checks inside an async route, commits analysing, then enqueues. | Event-loop blocking and another commit/enqueue gap. |
| pipeline.py | analyse_Apparel | Uses only source_keys[0], re-encodes it, performs quality/moderation, stores a clean PNG, dominant colours, and RGB histogram. | Back/detail inputs are ignored; expensive reusable artifacts are not generated or cached. |
| imaging.py | Apparel_mask | Source mask is a border-colour heuristic with a centre-box fallback. | Background contamination can distort attributes, colour, and embeddings. |
| imaging.py | output_Apparel_mask | Generated images use CPU u2net_cloth_seg, mapped only to upper/lower/full regions. | Better than whole-image QA, but layered garments and fine details can be mixed or missed. |
| prompts.py | FIDELITY_RULES, build_prompt | Explicitly demands exact colour, fabric, print, logo, construction, length, and fit. Confirmed facts are added when available. | Prompt intent is strong, but most properties are neither automatically extracted nor verified. |
| garments/router.py | confirm_Apparel | Supports material, pattern, must-keep details, and notes. No frontend caller was found. | A useful structured fidelity signal is effectively absent from the main user flow. |
| style_library | pick_reference | Chooses among 11 curated images using broad scene/front/back rules and deterministic modulo selection. | This is heuristic reference selection, not retrieval or outcome learning. |
| shoots/router.py | create_shoot, save_job | Validates inputs, reserves credits atomically, inserts outputs, commits, then enqueues. | Database transaction is sound; broker handoff is not durable. |
| ledger.py | ledger functions | Insert-only ledger and materialized balance use per-workspace advisory locks. | Good concurrency foundation; the redo lifecycle violates its hold assumptions. |
| tasks.py | run_shoot | Atomically claims the shoot and runs pending outputs in an inner thread pool. | Per-image checkpoints are useful, but nested concurrency and recovery are problematic. |
| pipeline.py | generate_output | Reloads inputs, builds prompts, calls provider, runs QA, may regenerate, builds two renditions, writes three objects, updates DB, then publishes. | This is the critical path for latency, cost, and first-preview delay. |
| openai_provider.py | OpenAIImageProvider.generate | Sends multipart product/reference images and receives one base64 image. It does not pass seed, stream, or request partial images. | No deterministic retries; perceived latency cannot improve until the full response finishes. |
| qa.py | score | Scores 60% dominant colour and 40% ab palette cosine inside the coarse garment mask. | Most of “the garment must stay the garment” is unmeasured. |
| previews.py | build | Creates and stores both unkept preview and clean display rendition before output readiness. | Work for a potentially never-kept image delays the first preview. |
| models.py | Apparel, Output, ProviderCall | Two HNSW vector columns exist; provider calls lack output_id and attempt; stage timestamps are absent. | Existing vectors cannot support proposed retrieval and attempts cannot be attributed accurately. |
| celery_app.py | Celery configuration | Late ACK, reject-on-loss, prefetch 1, one-hour visibility timeout, four logical queues. | Sensible settings, but worker topology and DB state recovery undermine them. |
| docker-compose.yml | worker | A single -P threads -c 8 worker consumes all queues. API runs development --reload. | This is not a horizontally scalable production topology. |

———

## C. Current Critical Path

This Mermaid diagram exceeds the terminal renderer's size limits.
sequenceDiagram
    participant B as Browser
    participant N as Next.js
    participant A as FastAPI
    participant R as Redis
    participant D as Postgres
    participant S as Object storage
    participant W as Celery worker
    participant P as OpenAI
    participant V as CPU vision
    participant C as Metadata cleaner

    B->>N: POST /api/v1/uploads/sign
    N->>A: JSON request
    A->>D: membership SELECT
    A-->>B: signed/proxy PUT URL

    B->>N: PUT image bytes
    N->>A: proxy image bytes
    A->>R: upload rate-limit counters
    A->>S: upload_fileobj
    A-->>B: object key

    B->>N: POST /api/v1/Apparels
    N->>A: JSON
    A->>D: membership SELECT
    A->>S: HEAD each source key
    A->>D: INSERT garment + COMMIT
    A->>R: enqueue Apparels.analyse

    R->>W: garment-analysis task
    W->>D: SELECT garment
    W->>S: GET first source only
    W->>V: decode, resize, quality, mask, colour, RGB histogram
    opt Real provider
        W->>P: image moderation
    end
    W->>S: PUT clean PNG
    W->>D: UPDATE garment + COMMIT

    loop Every 1.2 seconds
        B->>N: GET garment
        N->>A: request
        A->>D: membership + garment SELECT
        A-->>B: state
    end

    B->>N: POST shoot
    N->>A: JSON
    A->>D: membership, spend SUM, garment/preset/model SELECTs
    A->>R: rate limit
    A->>D: INSERT shoot, outputs, credit ledger/balance + COMMIT
    A->>R: enqueue shoot after commit

    R->>W: shoots.run
    W->>D: atomic shoot claim; SELECT pending outputs

    par Up to four outputs per shoot
        W->>D: atomic output claim; load shoot/garment/output/model; spend SUM
        W->>S: GET clean garment and model references
        W->>W: decode/re-encode refs, choose style, build prompt, source a*b* signature
        W->>D: heartbeat UPDATE
        W->>P: multipart image-edit call
        P-->>W: base64 result
        W->>V: decode, garment segmentation, colour/palette QA
        opt QA below 0.80
            W->>D: heartbeat UPDATE
            W->>P: full second image-edit call
            P-->>W: base64 result
            W->>V: decode and QA again
        end
        W->>W: decode twice, resize, visible/forensic watermark, encode preview/display
        W->>S: PUT preview
        W->>S: PUT display
        W->>S: PUT raw output
        W->>D: compare-and-set output UPDATE
        W->>R: publish output event
    end

    W->>D: finish shoot UPDATE
    W->>R: publish shoot event

    loop Polling, sometimes concurrently with SSE
        B->>N: GET shoot
        N->>A: request
        A->>D: membership, shoot, outputs, possibly source SELECT
        A-->>B: URLs + state
        B->>N: GET preview
        N->>A: file request
        A->>S: GET preview stream
        A-->>B: preview bytes
    end

    opt User keeps image
        B->>A: POST keep
        A->>D: row lock + capture/release credits + UPDATE
        A->>R: enqueue export clean
        R->>W: export task
        W->>S: GET raw
        W->>C: multipart image
        C-->>W: metadata-clean image
        W->>S: PUT clean export
        W->>D: UPDATE clean status
    end

### Operation inventory

| Type | Current operations |
|---|---|
| Network hops | Browser→Next→FastAPI for every API call; proxy file mode adds FastAPI→S3; workers call S3, OpenAI, Redis, Postgres, and metadata cleaner. |
| Database operations | Membership lookup on each authenticated request; garment/preset/model validation; spend aggregation; atomic credit and output lifecycle operations; repeated worker sessions; full shoot/output reload on polling. |
| Storage operations | Upload PUT; source HEAD; analysis GET and clean PUT; per-output clean/reference GETs; raw/preview/display PUTs; preview GET; post-keep raw GET and clean PUT. |
| AI calls | Optional upload moderation; one or two image-edit calls per output. Moderation calls are not represented in provider_calls. |
| CPU-heavy | PNG encode/optimization, blur calculation, Lab conversion, quantization, ONNX cloth segmentation, watermarking, resizing, JPEG/PNG encode, metadata cleanup. |
| GPU-capable | Segmentation, proposed embeddings/detail detection, local perceptual features. None currently uses a GPU. |
| Queue boundaries | Garment analysis, shoot generation, redo, export cleaning, maintenance, preview refresh. |
| Polling loops | Garment 1.2 s; primary shoot 1.5 s; looks 2 s; older results 2.5–3 s; credits 15 or 20 s. |
| Blocking calls | Boto3 HEAD inside async garment/model routes; synchronous preview construction can occur during GET shoot; synchronous download-time cleaning. |
| Serialization | JSON HTTP/Celery payloads/events; JSONB prompt/config metadata; multipart input to provider/cleaner; base64 provider output. |
| Image transforms | Upload decode→PNG; brand references decode→PNG per output; output decode for QA; decode twice for preview/display; JPEG/PNG encode; browser decode. |
| Duplicate work | Clean garment GET per output, source ab signature per output, brand-model downloads/re-encodes per output, eager display generation, full query invalidation on every SSE event. |

———

## Performance audit

### What is measured now

| Measurement | Current status |
|---|---|
| HTTP request total | Logged per request, but no durable histogram or percentile dashboard. |
| Provider generation | provider_calls.latency_ms, tokens, cost, provider, model, success. |
| Per-output total cost | Stored cumulatively. |
| QA | Final score and details; no QA latency. |
| Keep/redo | Keep timestamp, redo count, labelled redo reason. |
| End-to-end or stage latency | Not recorded. |
| Queue wait | Not recorded. |
| First preview/browser paint | Not recorded. |
| Segmentation, storage, encoding | Not recorded. |
| Embedding/retrieval | Not implemented or measured. |

MEASURED RESULT: The inspected local database had 8 provider calls, 6 outputs, 4 garments, and 3 shoots. Provider-call p50/p95/p99 were about 31,962/33,682/33,905 ms. With n=8, these are diagnostic observations only.

### Required instrumentation

Use one trace_id, shoot_id, output_id, attempt_id, and garment_id across API, Celery, storage, and provider calls. Persist durable stage facts and export OpenTelemetry/Prometheus histograms.

| Metric | Exact boundary | Required dimensions | Percentiles |
|---|---|---|---|
| upload_ms | Browser PUT start→confirmed object completion; record proxy server subspan separately | bytes, MIME, proxy/presigned, workspace tier | p50/p95/p99 |
| garment_analysis_ms | Task received→garment ready/rejected | category, source count, moderation, result | p50/p95/p99 |
| queue_wait_ms | durable job enqueued_at→worker claim | queue, priority, worker pool, task | p50/p95/p99 |
| provider_generation_ms | request body ready→complete provider response | provider, model, quality, input count, attempt, success | p50/p95/p99 |
| qa_ms | decoded candidate ready→QA report complete | QA version, category, mask source | p50/p95/p99 |
| segmentation_ms | segmentation input ready→mask ready | model/version, device, category, fallback | p50/p95/p99 |
| postprocess_ms | selected candidate→first required rendition ready | preview/display/export version, dimensions | p50/p95/p99 |
| storage_read_ms | object GET start→last byte | artifact type, region, byte size, outcome | p50/p95/p99 |
| storage_write_ms | PUT start→ack | artifact type, byte size, outcome | p50/p95/p99 |
| first_preview_ms | shoot committed→first preview URL available; separate browser paint beacon | preset, image count, queue | p50/p95/p99 |
| shoot_total_ms | shoot committed→all outputs terminal | image count, model, preset, success | p50/p95/p99 |
| embedding_ms | preprocessed crop ready→vector ready | model/version, device, batch size | p50/p95/p99 during experiments |
| retrieval_ms | retrieval request→ranked result set | index/model/filter/reranker, corpus size, K | p50/p95/p99 during experiments |

Also record:

- prompt_build_ms, image_decode_ms, image_encode_ms, moderation_ms.
- provider_upload_bytes, provider_response_bytes.
- Worker active lanes, CPU, memory, GPU utilization, DB pool wait, Redis connections, queue depth and oldest-job age.
- Time-to-first-output and time-to-each-output, not only whole-shoot completion.
- Counterfactual cost: second-generation attempt triggered, whether it became the selected candidate, and whether the user kept it.

———

## D. Top 10 Bottlenecks and Risks

| # | Bottleneck | Severity | Confidence | User impact | Source | Recommended action |
|---|---|---:|---:|---|---|---|
| 1 | Provider generation dominates the observed local critical path | High | Medium; local n=8 | Long wait and high cost | provider | Instrument production first; compare provider/model/quality settings using fidelity and keep outcomes. |
| 2 | Colour-only QA can trigger a complete second paid generation | Critical | High | Doubled cost/latency without proven keep-rate gain | pipeline | Disable or gate the retry only after an offline/online benchmark demonstrates positive expected value. |
| 3 | Shoot and redo commit-before-enqueue gaps | Critical | High | Permanently stuck jobs and held credits | save_job, redo | Transactional outbox or DB-backed dispatcher; sweep stale queued/pending jobs. |
| 4 | Failed→redo→keep credit inconsistency | Critical | High | User cannot keep a successful redo or consumes another output’s hold | fail_output, ledger | Define redo charging semantics and make the hold transition atomic and tested. |
| 5 | Shared worker pool and nested concurrency | High | High | Queue starvation, DB/CPU contention, unstable tail latency | tasks, Compose | Separate physical worker pools and move toward output-level tasks with bounded provider concurrency. |
| 6 | Worker-loss recovery does not resume generating outputs | High | High | Jobs eventually fail instead of recovering | claim_shoot, run_shoot | Add leases/attempt ownership and atomically reclaim stale outputs. |
| 7 | Repeated input reads and transforms per output | High | High | Storage, CPU, and provider-preparation overhead grows with image count | generation path | Cache a versioned per-garment/per-shoot input bundle and source mask/signatures. |
| 8 | Preview and unused display rendition precede first readiness | Medium–High | High | Slower first visible result and excess writes | previews | Publish/store protected preview first; generate display lazily on keep. |
| 9 | Polling and SSE duplicate full-state loads | Medium–High | High | Extra API, DB, Redis, and network load | OutputCard, ShootFlow | SSE when healthy, slow polling fallback only; patch query state from event payloads. |
| 10 | Proxying uploads/downloads through web and API | Medium–High | High | API bandwidth and connection pressure at scale | files router, storage mode | Use direct presigned storage in production with CORS, ownership validation, and size verification. |

———

## Scalability audit

### Current workload classification

| Workload | Bound by | Current queue/pool | Isolation verdict |
|---|---|---|---|
| Image generation | External provider + network | realtime/batch, shared 8-thread worker | Must isolate |
| Garment analysis | Storage I/O + CPU + moderation | Routed to realtime | Must isolate from realtime generation |
| Current QA | CPU ONNX + image processing | Inline inside generation | Initially split into a controlled CPU pool; GPU only if benchmarked models win |
| Embeddings | Not present; likely GPU/CPU batch | None | Low-priority separate queue if adopted |
| Post-processing | CPU encode/watermark + storage | Inline generation | Separate after measurement or at least bound concurrency |
| Exports | Storage + HTTP + ExifTool | exports, same worker process | Separate worker pool |
| Maintenance | DB/storage coordination | maintenance, same worker process | Dedicated low-concurrency pool |
| SSE/API | I/O + one Redis subscription per stream | API | Horizontally scalable after removing blocking calls and controlling connections |

### Expected failure modes by load

| Load | Expected issues |
|---|---|
| 10 concurrent shoots | Eight outer tasks plus up to 32 inner image lanes can saturate CPU, DB pool, provider quota, or storage unpredictably. |
| 100 concurrent shoots | Queue wait grows; no global provider concurrency/rate gate; polling and SSE amplify API/DB load; exports and maintenance can starve. |
| 1,000 concurrent shoots | Per-SSE Redis connections, per-replica DB pools, proxy file bandwidth, and Redis single-instance dependence become material. |
| 10,000 jobs/hour | Unsupported by current topology: no admission control, autoscaling policy, provider quota scheduler, spend reservation, or queue-age SLO. |

These are inferences, not load-test results.

### Concurrency and reliability review

- Idempotency: shoot creation has a unique workspace/idempotency key and handles concurrent inserts well. Redo lacks its own idempotency key.
- Atomic claims: shoot/output claims use compare-and-set. Good foundation.
- Visibility timeout: one hour is configured, but it must be derived from the actual maximum task time. Long multi-output tasks make recovery coarse.
- Heartbeat: updated only before provider attempts, not continuously through segmentation/post-processing/storage.
- Sweeper: fails/refunds stale jobs instead of resuming them and ignores stranded queued shoots and pending redos.
- Rate limits: workspace API rate limits exist; provider-wide concurrency and token/rate budgets do not.
- Database pools: every API/worker replica creates its own fixed pool; horizontal scaling can exhaust Postgres unless connection budgets or a pooler are explicit.
- Redis: cache/pub-sub and broker use separate DB numbers but the same server. Redis Pub/Sub is lossy by design; DB remains the source of truth.
- Backpressure: absent. No maximum queue age, tenant concurrency cap, or load shedding.
- Spend control: SUM(provider_calls.cost) is checked non-atomically. Concurrent calls can all pass and overshoot the daily cap.
- Autoscaling signals: should use oldest job age, ready queue depth, in-flight provider calls, p95 service time, GPU utilization, and rate-limit headroom—not raw CPU alone.

———

## E. Visual Intelligence Audit

### Technology-by-technology evaluation

#### SigLIP / SigLIP2

- Problem: semantic garment retrieval, text/image matching, coarse attribute compatibility.
- Pipeline entry: asynchronous garment artifact generation; retrieval and offline QA evaluation.
- Input/output: segmented garment crop or generated garment region → normalized global and optionally dense embedding.
- Execution: asynchronous; GPU preferred for throughput, CPU possible at low volume.
- Expected latency class: subsecond-to-seconds depending on model/device/batch; not measured in ShowPic.
- Cache/store: immutable embedding keyed by input hash, model, preprocessing, and mask version.
- Measure: Recall@K/NDCG for retrieval; Spearman/AUROC/calibration against human fidelity labels.
- Risks: semantic similarity can accept a different garment of the same kind; global embeddings may miss small logos and hardware.
- Decision: EXPERIMENT.

SigLIP2 improves image-text retrieval and localization-oriented representations over its predecessor, but that is not proof of garment identity preservation in ShowPic. SigLIP2 paper

Classic CLIP/OpenCLIP should be included as a cheap experimental baseline. Do not deploy both solely for marginal offline gains.

#### DINOv2 / DINOv2 with Registers

- Problem: visual structure, patch-level correspondence, source/generated similarity, and local feature matching.
- Pipeline entry: offline QA benchmark; potentially asynchronous QA after generation.
- Input/output: masked garment and detail crops → class token plus patch embeddings.
- Execution: GPU preferred; asynchronous.
- Expected latency: moderate vision-encoder inference, hardware-dependent.
- Cache/store: source garment patch/global features; generated features need storing only for labelled/evaluated outputs.
- Measure: correlation with structural/logo/print/silhouette human scores and failure classification.
- Risks: pose/deformation and occlusion can dominate distance; global pooling can hide missing details.
- Decision: EXPERIMENT.

Registers can improve dense feature behaviour, but must be compared against normal DINOv2 on ShowPic data rather than assumed superior. DINOv2, registers paper

DINO and SigLIP are not interchangeable: SigLIP is primarily cross-modal/semantic; DINO is a stronger candidate for visual structure and local correspondence.

#### Fashion-specific embedding models

Candidates include FashionCLIP and Marqo FashionSigLIP. Published/model-card benchmarks suggest fashion-domain retrieval gains, but those benchmarks are not ShowPic garment-fidelity QA. FashionCLIP, FashionSigLIP model card

- Decision: EXPERIMENT against SigLIP2, DINOv2, and OpenCLIP.
- Verify commercial licensing, dependency safety, preprocessing, and any trust_remote_code requirement.
- Reject adoption if it improves product retrieval but not source/generated identity correlation.

#### Garment segmentation

1. Existing u2net_cloth_seg: SHIP as baseline. It is already localized and cheap enough to operate on CPU, but masks only upper/lower/full classes.
2. Fashion-specific parsing: EXPERIMENT. Fashionpedia contains garment masks, 19 garment parts, and 294 attributes; this is better aligned than arbitrary object segmentation, though benchmark datasets do not guarantee ShowPic performance. Fashionpedia
3. SAM/SAM2: DEFER for production automation. SAM is promptable, not inherently fashion-semantic. It is useful as an annotation accelerator or after a reliable detector supplies points/boxes. SAM2
4. Grounding DINO + SAM: EXPERIMENT offline only. It adds two large models and detection errors propagate into segmentation.

Required measurement: garment IoU/Dice, boundary F-score, wrong-layer inclusion, missed-detail rate, and downstream colour/fidelity improvement on manually masked ShowPic examples.

#### Grounding DINO

- Problem: open-vocabulary proposals for logo, pocket, zipper, button, collar, sleeve, belt, hood.
- Input/output: source/generated image plus text prompts → boxes/confidences.
- Execution: asynchronous GPU, likely seconds-class when combined with SAM.
- Cache/store: source detail boxes/masks and detector version; generated proposals only where QA requires them.
- Measure: AP/recall by detail class and object size, then downstream fidelity correlation.
- Risk: public open-vocabulary benchmarks do not establish reliability on tiny buttons, text, or partially occluded zippers.
- Decision: EXPERIMENT, with a hard recall gate. Grounding DINO

#### LPIPS

Whole-image source-versus-photoshoot LPIPS is invalid because pose, scale, person, background, and perspective differ. LPIPS expects spatially corresponding reference/distortion tensors. LPIPS

Use only on:

- Homography/alignment-qualified logo or graphic-print regions.
- Corresponding texture patches with acceptable feature-match confidence.
- Same-geometry enhancement tools.

Decision: local aligned LPIPS EXPERIMENT; whole-image LPIPS REJECT.

#### SSIM

The same alignment constraint applies more strongly. SSIM is designed for reference/distortion comparisons with corresponding local structure. SSIM paper

- Useful for same-geometry enhancement or aligned text/logo patches.
- Not useful for whole source/product versus on-model photographs.

Decision: aligned-region DEFER/EXPERIMENT; whole-image REJECT.

#### Colour QA

Current localization is directionally correct, but:

- Source segmentation is weak.
- Output segmentation may include other clothing.
- The custom distance is weighted CIE76, not CIEDE2000.
- No white-balance, colour-profile, or illumination calibration exists.
- Dominant-colour “best match” can ignore an incorrect majority region.

RECOMMENDATION: retain as the baseline, benchmark CIEDE2000 and palette/area correspondence only inside validated garment masks, and calibrate thresholds against human colour scores.

#### Logo and print fidelity experiment

1. Label 150–200 pairs with logo/print/text boxes or masks.
2. Measure detector recall for Grounding DINO and fashion parsers.
3. For text-bearing regions, run OCR and compute character error rate plus presence/placement.
4. Establish DINO/SigLIP local correspondences; accept LPIPS/SSIM only after geometric alignment passes.
5. Measure missing, altered, moved, duplicated, and hallucinated graphics separately.
6. Correlate with human logo/print scores and redo reasons.

#### Texture/material fidelity

Start with cheap baselines—colour-normalized local binary patterns/Gabor or a small pretrained material classifier—then DINO patch features. Evaluate denim, canvas, leather, knit, fleece, corduroy, and wool separately.

The relevant output is not merely a material label. It must detect preservation of weave, nap, ribbing, quilting, sheen, and scale while tolerating folds and lighting.

### ML decision matrix

| Technology | Problem solved | Expected benefit | Latency cost | Compute cost | Implementation complexity | Scalability impact | Evidence needed | Decision |
|---|---|---:|---:|---:|---:|---|---|---|
| Existing localized colour QA | Gross recolouring | Moderate, already operational | Low | CPU low | Low | Good | Human calibration | SHIP |
| SigLIP2 | Semantic/cross-modal retrieval | Unknown–moderate | Medium | GPU preferred | Medium | New async workload | Retrieval and fidelity benchmark | EXPERIMENT |
| OpenCLIP | Baseline semantic retrieval | Unknown | Low–medium | CPU/GPU | Low | Manageable | Same benchmark | EXPERIMENT |
| DINOv2 + registers | Structure/local visual fidelity | Potentially high | Medium | GPU preferred | Medium–high | New vision capacity | Human correlation by attribute | EXPERIMENT |
| Fashion-specific embeddings | Fashion retrieval | Potentially moderate | Medium | GPU preferred | Medium | Model/version burden | ShowPic benchmark + licensing | EXPERIMENT |
| Existing U2Net cloth mask | Coarse garment localization | Established baseline | Medium CPU | CPU | Already built | CPU contention | Mask benchmark | SHIP |
| Fashion parser/SegFormer | Category-aware masks | Potentially high | Medium | GPU preferred | Medium | Vision pool required | IoU + downstream QA lift | EXPERIMENT |
| SAM/SAM2 alone | Promptable masks | Low for automatic pipeline | High | GPU | High | Significant | Automatic prompt/mask evidence | DEFER |
| Grounding DINO + SAM | Detail regions | Unknown | High | GPU high | High | Significant | Small-object AP/recall | EXPERIMENT |
| Whole-image LPIPS | Cross-geometry similarity | Misleading | Medium | CPU/GPU | Low | Wasted compute | Not applicable | REJECT |
| Aligned local LPIPS | Print/texture change | Potentially useful | Low–medium | CPU/GPU | Medium | Manageable | Alignment-gated correlation | EXPERIMENT |
| Whole-image SSIM | Cross-geometry similarity | Misleading | Low | CPU | Low | Wasted compute | Not applicable | REJECT |
| OCR + local feature match | Text/logo fidelity | Potentially high | Medium | CPU/GPU | Medium–high | Async QA capacity | Logo benchmark | EXPERIMENT |
| Retrieval-selected references | Better generation configuration | Unknown | Low retrieval; generation unchanged | DB/embedding | Medium | Read/query workload | Five-arm A/B test | EXPERIMENT |
| Multimodal reranker | Better top candidate | Unknown | Medium–high | GPU/API | High | New serving path | Candidate search must first work | DEFER |
| Dedicated vector DB migration | Vector search | No evidenced benefit | Operational | Operational | High | Adds system | pgvector limit evidence | REJECT |

———

## F. Retrieval/RAG Architecture

ShowPic does not currently need traditional document RAG. If proven, the correct description is:

> Multimodal nearest-neighbour retrieval + structured metadata + historical outcome ranking.

This Mermaid diagram uses features the terminal renderer doesn't support.
flowchart LR
    G[Versioned garment artifacts]
    E[Visual/text embeddings]
    P[(Postgres + pgvector)]
    F[Metadata filters]
    H[Historical outcome features]
    R[Optional reranker]
    C[Reference/config/prompt candidate]
    Gen[Generation]
    O[Keep/redo/reject outcomes]

    G --> E --> P
    P --> F
    H --> F
    F --> R --> C --> Gen --> O --> H

### Existing pgvector state

- garments.signature: Vector(64), 4×4×4 RGB histogram.
- outputs.signature: Vector(64), 8×8 ab histogram.
- Both use HNSW cosine indexes.
- No vector query exists.
- The vectors are not semantically compatible merely because both are 64-dimensional.
- Existing vectors can remain colour baselines, but must not be relabelled as embeddings.

### Proposed versioned schema

ml_embeddings
  id
  entity_type          -- garment, output, style_reference, detail_region
  entity_id
  workspace_id/null    -- null only for approved global curated assets
  embedding_type       -- siglip_global, dino_global, dino_patch_summary...
  model_name
  model_version
  preprocessing_version
  mask_version
  input_sha256
  dimensions
  vector
  created_at

UNIQUE(entity_type, entity_id, embedding_type, model_name,
       model_version, preprocessing_version, mask_version, input_sha256)

Use separate or partial HNSW indexes per active model/dimension. Never overwrite old embeddings.

### Hybrid retrieval

Initial candidate generation should combine:

- Visual distance.
- Category/subcategory.
- Material and pattern, when confirmed or high-confidence.
- Colour distribution.
- Logo/print presence.
- View and garment length.
- Style-reference scene compatibility.
- Historical keep/redo/QA outcomes.

Historical quality should rank configuration strategies, not silently reuse another customer’s image. Cross-workspace retrieval of customer artifacts requires explicit consent, tenancy enforcement, and licensing. Curated style references can be global; private garment/output pixels should remain private.

A reranker is unjustified until basic candidate retrieval produces useful top-K results.

### Offline retrieval metrics

- Recall@K and Precision@K.
- NDCG@K for graded human relevance.
- MRR only when a single best reference is meaningful.
- Per-category and difficult-garment breakdown.
- Human judgement of “useful photographic reference without changing product identity.”
- Retrieval latency and index size.

No dedicated vector database is justified. pgvector is sufficient for the proposed benchmark and early production scale.

———

## G. Scalable Target Architecture

This Mermaid diagram uses features the terminal renderer doesn't support.
flowchart TB
    W[Next.js web replicas]
    API[Stateless FastAPI replicas]
    PG[(Postgres primary/read replicas\npgvector + transaction pooler)]
    RC[(Redis cache/pub-sub)]
    RB[(Durable broker\nRedis initially)]
    OBJ[(Object storage + CDN)]
    OUT[Transactional outbox]
    GEN[Realtime generation workers\ncontrolled external concurrency]
    ANA[Garment analysis workers\nCPU]
    VIS[Vision/QA/embedding workers\nGPU only if proven]
    POST[Post-processing/export workers\nCPU]
    MAINT[Maintenance worker\nconcurrency 1]
    EXT[External AI providers]

    W --> API
    W --> OBJ
    API --> PG
    API --> RC
    API --> OBJ
    API --> OUT
    OUT --> RB
    RB --> GEN
    RB --> ANA
    RB --> VIS
    RB --> POST
    RB --> MAINT
    GEN --> EXT
    GEN --> OBJ
    GEN --> PG
    ANA --> OBJ
    ANA --> PG
    VIS --> OBJ
    VIS --> PG
    POST --> OBJ
    POST --> PG

### Justified physical pools

Start with four, not seven microservices:

1. realtime-generation: provider-bound, controlled concurrency/rate.
2. analysis-vision-qa: CPU initially; split GPU workers only if ML experiments win.
3. postprocess-exports: CPU/storage/cleaner.
4. maintenance: concurrency 1 or tightly bounded.

Keep an embedding logical queue at low priority. Give it a dedicated GPU pool only when batch volume or model memory conflicts justify it.

### Horizontal scaling

- FastAPI: horizontally scalable after blocking boto3 calls are moved to a threadpool and files go direct to object storage.
- Celery: scale each resource class independently; prefer output-level tasks and bounded fan-out over nested thread pools.
- Redis: separate broker from ephemeral cache/pub-sub at material scale; use managed HA and monitor connections/memory.
- Postgres: introduce explicit connection budgets and PgBouncer/Supavisor; fix N+1 shoot listing before read replicas.
- pgvector: retain until measured query latency, memory, or filtering limitations justify a change.
- Object storage: direct presigned uploads/downloads, lifecycle rules, CDN for protected renditions.
- Vision inference: begin inside dedicated Celery workers. Add a model-serving service only when dynamic batching, shared GPU memory, multi-client reuse, or rollout isolation produces a measured benefit.
- External providers: global and per-tenant semaphores, quota-aware retries, circuit breakers, and atomic spend reservations.

———

## H. Benchmark and Experiment Plan

### SHOWPIC_FIDELITY_BENCHMARK_V1

Use approximately 100 source garments × 4 generated variants = 400 pairs.

Stratify deliberately across:

- Tops, jackets, hoodies, jeans, trousers, dresses.
- Plain garments and difficult garments.
- Logos, typography, graphic prints, repeated patterns.
- Denim, canvas, leather, knit, fleece, corduroy, wool.
- Dark, light, saturated, neutral, and multi-colour garments.
- Buttons, zippers, pockets, unusual collars/sleeves, short/long silhouettes.

For each pair, three blinded raters score 1–5:

- Colour fidelity.
- Logo fidelity.
- Print fidelity.
- Texture/material fidelity.
- Structural/construction fidelity.
- Silhouette/fit fidelity.
- Overall garment identity.
- Overall photographic realism.
- Keep intent and redo intent.

Add:

- Expert masks for at least 100 pairs.
- Logo/print/detail annotations for at least 150 pairs.
- Inter-rater agreement.
- Per-garment grouped bootstrap confidence intervals.
- Category/material/logo strata.

Compare:

- Existing ShowPic QA.
- SigLIP2.
- DINOv2.
- Colour + SigLIP2.
- Colour + DINOv2.
- SigLIP2 + DINOv2.
- Segmentation + DINOv2.
- Segmentation + DINOv2 + colour.
- Detail detection + local embeddings/OCR.
- Cheap handcrafted texture baseline where applicable.

Report:

- Spearman and Kendall correlation with human scores.
- AUROC/AUPRC for unacceptable garment identity.
- Brier score and calibration error.
- False-accept rate on severe logo/print/construction failures.
- Latency, memory, throughput, and cost.

Choose the simplest system statistically indistinguishable from the best within a predeclared practical margin.

### Mandatory retrieval A/B benchmark

Current “A” must include ShowPic’s existing heuristic style reference, because current on-model generation already sends one.

Suggested initial design:

- 50 representative garments.
- Five arms.
- Two stochastic provider replications per arm.
- 500 outputs total.
- Same provider/model/quality/input sets where applicable.
- Randomized and blinded rating.

Arms:

- A: current heuristic reference and prompt.
- B: retrieval-selected style reference.
- C: retrieval-informed prompt/configuration.
- D: retrieval-selected reference + prompt.
- E: retrieval + reranking.

Measure:

- All benchmark fidelity dimensions.
- Human overall preference.
- Keep intent and redo intent.
- Actual keep/redo when run online.
- Retrieval and total latency.
- Provider and compute cost.
- QA failure/review rate.
- Provider error rate.

Because the current real provider offers no usable seed control in this path, analyze with garment-level mixed effects rather than claiming perfectly paired stochastic generations.

Production retrieval requires:

- Statistically significant improvement.
- A predeclared practical effect size.
- No material regression in difficult/logo garments.
- Acceptable latency and cost.
- No tenancy/privacy compromise.

If these criteria fail, do not ship it.

———

## Caching Strategy

| Artifact | Current state | Proposed cache/storage key |
|---|---|---|
| Clean garment image | Persisted | Content-address/hash plus re-encode version |
| Source garment mask | Not stored | source hash + segmentation model/version |
| Confirmed attributes | Persisted but rarely populated | garment/version; invalidate on user correction |
| Colour signature | RGB persisted; QA ab recomputed | source hash + mask version + colour algorithm version |
| SigLIP embedding | Absent | input hash + model/preprocess/mask version |
| DINO embedding/patch summary | Absent | same immutable versioned key |
| Logo/detail regions | Absent | source hash + detector/prompt/version |
| Brand-model normalized images | Recomputed per output | source hash + normalization version |
| Style-reference PNGs | Per-process memory only | built artifact/version; memory cache remains useful |
| Retrieval result | Absent | garment artifact version + corpus snapshot + filters + ranker version |
| Presets/look metadata | Short/inconsistent frontend cache | version/ETag; long-lived until changed |
| Model sessions | Per-worker process cache | Continue; warm worker health/readiness |

Never recompute an expensive embedding because a new shoot references the same unchanged garment.

———

## Data feedback loop

Current storage covers prompt, prompt version, provider/model, cost, final QA, kept timestamp, redo count/reason, and output status. It does not preserve enough attempt-level lineage.

Required lineage:

Generation request
→ attempt and exact input artifact versions
→ provider request/response metadata
→ candidate artifact
→ QA components and model versions
→ displayed/viewed
→ keep / redo / explicit reject / abandonment
→ downstream export/download

Missing fields include:

- output_id, attempt_number, provider_request_id on provider calls.
- Attempt prompt, references, actual provider settings, selected/discarded status.
- Honest provider reproducibility capability rather than an unused seed.
- Stage timestamps and queue name.
- Segmentation/embedding/QA versions.
- Candidate-specific cost and latency.
- Displayed/viewed timestamp and exposure duration.
- Explicit reject, abandonment, and user rating.
- Retrieval query, candidates, scores, filters, reranker, and selected result.
- Experiment assignment.

Do not train a keep-probability model yet. A reasonable sanity gate before experimentation is approximately:

- At least 5,000 clean, exposed outputs.
- At least 500 distinct garments.
- At least 1,000 positive keeps.
- Reliable explicit redo/reject labels.
- Adequate support per major category/configuration.
- A time-based, garment-disjoint evaluation split.

Final sample size should come from power analysis, not these round-number gates.

———

## I. Implementation Roadmap

### P0 — Instrumentation and correctness

- Add trace/stage/attempt lineage and percentile telemetry.
- Fix shoot, garment, and redo commit/enqueue gaps with an outbox.
- Repair failed → redo → keep credit transitions.
- Add redo idempotency.
- Implement lease-based stale shoot/output reclamation.
- Record permanent provider errors, moderation calls, output ID, and attempt.
- Remove misleading seed reproducibility claims.
- Make spend reservations atomic.
- Establish production load and fidelity baselines.

### P1 — Low-risk, high-value improvements

- Use direct presigned production storage.
- Disable polling while SSE is healthy; add slow fallback and event-state patching.
- Stop fetching unchanged garment data with every shoot poll.
- Cache per-garment/per-shoot input bundles, masks, and a*b* signatures.
- Generate protected preview first; defer clean display until keep.
- Separate generation, analysis/vision, exports/postprocess, and maintenance pools.
- Remove nested unbounded concurrency.
- Fix shoot-list N+1 behaviour.
- Wire garment confirmation into the frontend.
- Use all front/back/detail images where product semantics justify it.

### P2 — Experiments

- Build the fidelity benchmark.
- Compare segmentation approaches.
- Compare colour QA calibration.
- Benchmark SigLIP2, DINOv2, OpenCLIP, and fashion-specific models.
- Run logo/print/OCR and material experiments.
- Run the five-arm retrieval benchmark.
- Test provider partial-image streaming only for perceived responsiveness, accounting for extra cost and whether partials are usable.

### P3 — Proven ML productionization

Only productionize models that pass quality, latency, cost, and simplicity gates.

- Versioned artifact and embedding pipeline.
- Dedicated vision workers.
- Model warmup/readiness.
- Mixed precision and batching where validated.
- Safe fallback to baseline QA.
- Shadow evaluation before gating production results.

### P4 — Future research

- Multimodal reranking.
- Keep-probability estimation.
- Localized repair/inpainting rather than full regeneration.
- Provider routing by garment difficulty.
- Fine-tuning only after benchmarked pretrained models and sufficient clean proprietary data.

———

## J. Files Likely to Change

No files were modified during the audit. Likely implementation surfaces are:

### Backend lifecycle and performance

- [workers/pipeline.py](/Users/iamkunal_st/Downloads/rahul-work/ShowPic/backend/app/workers/pipeline.py)
- [workers/tasks.py](/Users/iamkunal_st/Downloads/rahul-work/ShowPic/backend/app/workers/tasks.py)
- [workers/celery_app.py](/Users/iamkunal_st/Downloads/rahul-work/ShowPic/backend/app/workers/celery_app.py)
- [workers/previews.py](/Users/iamkunal_st/Downloads/rahul-work/ShowPic/backend/app/workers/previews.py)
- [shoots/router.py](/Users/iamkunal_st/Downloads/rahul-work/ShowPic/backend/app/modules/shoots/router.py)
- [credits/ledger.py](/Users/iamkunal_st/Downloads/rahul-work/ShowPic/backend/app/modules/credits/ledger.py)
- [garments/router.py](/Users/iamkunal_st/Downloads/rahul-work/ShowPic/backend/app/modules/garments/router.py)
- [files/router.py](/Users/iamkunal_st/Downloads/rahul-work/ShowPic/backend/app/modules/files/router.py)
- [storage.py](/Users/iamkunal_st/Downloads/rahul-work/ShowPic/backend/app/core/storage.py)
- [redis.py](/Users/iamkunal_st/Downloads/rahul-work/ShowPic/backend/app/core/redis.py)
- [db/session.py](/Users/iamkunal_st/Downloads/rahul-work/ShowPic/backend/app/db/session.py)
- [db/models.py](/Users/iamkunal_st/Downloads/rahul-work/ShowPic/backend/app/db/models.py)

### ML and generation

- [ai/imaging.py](/Users/iamkunal_st/Downloads/rahul-work/ShowPic/backend/app/ai/imaging.py)
- [ai/qa.py](/Users/iamkunal_st/Downloads/rahul-work/ShowPic/backend/app/ai/qa.py)
- [ai/prompts.py](/Users/iamkunal_st/Downloads/rahul-work/ShowPic/backend/app/ai/prompts.py)
- [ai/router.py](/Users/iamkunal_st/Downloads/rahul-work/ShowPic/backend/app/ai/router.py)
- [openai_provider.py](/Users/iamkunal_st/Downloads/rahul-work/ShowPic/backend/app/ai/providers/openai_provider.py)
- `backend/app/ai/embeddings/` and `backend/app/ai/retrieval/` only after experiments justify them.

### Frontend

- [studio-api.ts](/Users/iamkunal_st/Downloads/rahul-work/ShowPic/apps/web/src/lib/studio-api.ts)
- [ShootFlow.tsx](/Users/iamkunal_st/Downloads/rahul-work/ShowPic/apps/web/src/app/shoot/ShootFlow.tsx)
- [OutputCard.tsx](/Users/iamkunal_st/Downloads/rahul-work/ShowPic/apps/web/src/components/OutputCard.tsx)
- Result/detail pages that configure concurrent polling and SSE.
- Garment upload/confirmation UI.

### Infrastructure and tests

- [docker-compose.yml](/Users/iamkunal_st/Downloads/rahul-work/ShowPic/docker-compose.yml)
- [backend/Dockerfile](/Users/iamkunal_st/Downloads/rahul-work/ShowPic/backend/Dockerfile)
- New Alembic migrations.
- Lifecycle/credit/recovery integration tests.
- A separate benchmark package and immutable benchmark manifest.

———

## K. Proposed Database Changes

1. `job_outbox`
   - `id`, task type, entity ID, queue, payload, created/available/published timestamps, attempts, error.
   - Enables durable post-commit dispatch.

2. `generation_attempts`
   - Output, attempt, provider/model, prompt, input artifacts, references, provider request ID, settings, candidate key, QA, cost, latency, selected/error state.

3. `stage_events` or summarized timing columns
   - Queue, claim, provider, QA, segmentation, postprocess, storage, preview, terminal timestamps.

4. `ml_artifacts`
   - Source hash, type, model/version, preprocessing/mask version, object key, metadata.

5. `ml_embeddings`
   - Versioned schema described above; no overwrites.

6. `retrieval_runs`
   - Query embedding/version, filters, candidate IDs/scores, selected candidate, reranker, latency, experiment.

7. Feedback/exposure records
   - Displayed, viewed, kept, redo, reject, abandon, download, experiment assignment.

8. Provider calls
   - Add `output_id`, `attempt_id`, `provider_request_id`, response status, price-table version.

Existing colour signatures should remain explicitly named colour features rather than generic `signature`.

———

## L. Infrastructure Changes

### Near term

- CPU worker pool for garment analysis/current segmentation.
- Separate provider-bound generation pool with conservative concurrency.
- Separate post-processing/export pool.
- One low-concurrency maintenance pool.
- Direct object-storage transfers.
- Managed Postgres connection pooler and explicit per-service connection budgets.
- Broker/cache dashboards and alerts.

### GPU adoption gate

Do not provision production GPUs until a model wins the benchmark.

If adopted:

- Begin with one dedicated vision-worker deployment.
- Warm models before readiness.
- Use FP16/BF16 where numerically validated.
- Batch embeddings; consider dynamic batching only after queue-delay measurement.
- Quantize only after fidelity regression testing.
- SDPA/FlashAttention only where the selected architecture supports it and profiling shows benefit.
- Expose liveness, readiness, model-version, memory, batch, queue-age, and inference-latency metrics.
- Use timeouts and baseline fallbacks.
- Scale from queue age and GPU utilization, with minimum warm replicas if cold starts violate SLOs.

A dedicated inference microservice becomes justified only if multiple worker types must share loaded models or dynamic batching materially improves cost/throughput. Until then, dedicated Celery GPU processes are simpler.

———

## M. What Not to Build

- Do not call nearest-neighbour image search “RAG.”
- Do not ship retrieval before the five-arm generation benchmark.
- Do not migrate away from pgvector without measured limits.
- Do not replace the existing QA with a single global embedding score.
- Do not use whole-image LPIPS or SSIM across different poses/scenes.
- Do not assume SAM or SAM2 is a fashion parser.
- Do not trust Grounding DINO on tiny garment hardware without class/size-specific recall measurements.
- Do not put large Hugging Face models in FastAPI replicas.
- Do not add a GPU inference microservice before a worker boundary proves insufficient.
- Do not fine-tune embeddings before pretrained baselines are benchmarked.
- Do not train a keep model before clean exposure and outcome data exists.
- Do not train an image-generation model with the current data volume and economics.
- Do not use customer outputs across workspaces as references without explicit privacy/licensing rules.
- Do not optimize model inference before stage-level latency exists.
- Do not retain the current colour-triggered second generation solely because it “sometimes looks better.”
- Do not treat the stored provider seed as reproducibility.
- Do not increase worker concurrency until provider, DB, CPU, and queue backpressure are controlled.

The shortest credible path to the product requirement is:

> Fix lifecycle correctness → measure every stage → establish human fidelity ground truth → eliminate duplicate work → benchmark localized colour/structure/detail signals → ship only the simplest model combination that materially lowers redo rate and raises keep rate without unacceptable latency or cost.
