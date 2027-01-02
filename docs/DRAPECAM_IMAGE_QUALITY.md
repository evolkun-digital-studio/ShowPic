# Image quality: measured checks and remaining gaps

Existing `contracts/quality.py`, `locked/verify.py`, identity checks and `ai/qa.py` remain authoritative.
Mandatory FAIL or UNKNOWN blocks strict acceptance. Missing measurements cannot become passing scores.
The local development QA override is not evidence of quality; tests now force it off unless a test explicitly
exercises the override. Existing garment masks, region colour/palette measures, compositing and bounded
retry behavior were preserved. No external generation provider was replaced and SAM2 was not introduced.

`intelligence/diagnostics.py` maps known **measured FAIL** checks to failure codes. It never treats UNKNOWN
or an arbitrary external claim as a verified defect. Unknown location/cause remain null. Failures persist as
event-linked records; original check measurements remain in quality snapshots. No new repair strategy is
advertised as operational. Existing fixed corrections, garment/reference composites and bounded generation
retry remain the available repair behavior.

GET `/v1/admin/intelligence/quality-analytics` summarizes up to 5,000 terminal events from 30 days: observed
P50/P95 total durations, timing sample count, quality verdict counts, failure codes and prompt versions.
Absent timings remain null. These are sampled event statistics, not controlled before/after performance.

DINOv2/SigLIP2/OpenCLIP/FashionCLIP quality inference, aligned OCR/logo readability, calibrated fabric/shape/
sleeve checks, CIEDE2000 replacement, perceptual metrics, robust hand/anatomy assessment and extended
localized repair remain unverified or unimplemented. Flat garments are not compared against whole model
photographs with new invalid pixel metrics. Human-labelled calibration sets, reviewed weights, comparable
garment regions and repair authorization are prerequisites. Garment/logo accuracy improvements have not
been measured on real customer generations in this implementation.
