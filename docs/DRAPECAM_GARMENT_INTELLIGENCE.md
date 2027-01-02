# Garment intelligence profile

The existing pixel scanner remains authoritative: `ai/garment_analysis.py` performs independent product
classification and detail verification; `workers/garment_analysis.py` fences updates by run ID, checks
image quality and binds a VERIFIED proof to actual image hashes. Unsupported and ambiguous products
are rejected or held for review before generation. Recognition of footwear/accessories does not claim
that existing garment-generation engines support them.

`intelligence/garment.py` maps observed fields into `garment-profile-v1`: category/subcategory, colours,
fabric appearance/texture, fit, silhouette, sleeve/garment length, cuffs, construction, visible branding,
normalized logo bounds, orientation, aesthetics, seasonal/occasion/layering observations and input
quality/occlusion. Missing values and confidence stay null. Logo coordinates must be valid normalized
xyxy bounds; they are not invented physical dimensions or verified OCR measurements.

The profile is persisted on successful scans and returned through the existing upload, GET, list and SSE
DTOs. Older scanned rows receive a compatible computed view. Existing confirmation forms now show
observed length/cuffs/orientation/aesthetic details. Customer corrections remain review proposals and
cannot bypass pixel verification. Scanner cache keys include workspace, model, policy, image hashes
and the profile version. Redis failure cannot confer eligibility.

Optional garment embedding jobs are persisted in the scan transaction and consumed on the separate
intelligence queue. They require feature enablement, current consent and the separate raw-data agreement.
No weights are downloaded automatically. DINOv2/SigLIP2/FashionCLIP/OpenCLIP inference remains
unverified because reviewed local weights/dependencies are absent. The local adapter validates all
manifest file checksums, safe serialization, architecture, dimension, bounded CPU artifact size and
normalized output vectors. Model space includes the revision and manifest hash. pgvector queries filter
workspace/category/dimension/exact space; they never reuse incompatible legacy histogram signatures.

Tests: `test_intelligence_garment.py`, `test_garment_validation.py`,
`test_intelligence_embeddings.py`, existing scan frontend tests. Fixture-based scanner tests prove
workflow correctness, not garment classification accuracy on customer photos. A new human-labelled
benchmark and real neural inference measurements remain outstanding.
