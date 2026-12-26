# Reference-locked flow: what P1 and P3 need to deliver (2026-12-24, updated 2026-12-26)

## Update 2026-12-26: garment architecture V2 (PROPOSED - needs all three developers)

Implemented on `feat/reference-match`, uncommitted. These parts change shared semantics and are **not agreed yet**:

| Change | Where | Who should review |
| --- | --- | --- |
| Quality contract 0.2.0: `QualityCheck.code`, `QualityReport.failures()` (additive) | `app/contracts/quality.py` | all three |
| The edit area is computed from the garment's sleeve/leg length and the photo's body geometry. An approved P1 bundle's `protected` and `occluder` are still applied on top; its `editable` no longer sets the edit area on its own | `app/locked/regions.py`, `engine.py` | all three |
| Body geometry per photo: joints, limb widths, head/hands/occluder polygons, clothing label map | `app/library/regions/` | P1 |
| Garment structure record `Apparel_json.structure` (`gsi-2.0`) | `app/quality/structure.py` | P3 |
| Thresholds of the measured checks: chosen on a handful of images, **not calibrated** | `app/quality/checks.py` | P3 |
| Optional vision inspector (paid, off: `GARMENT_VISION_MODEL` is empty) | `app/quality/inspector.py` | P3, and approval of the cost |

**P1 to do.** The outlines of the seven prepared photos were placed by eye by Claude and nobody has signed them off:
`reviewed_by` is null in `regions.json`, which keeps `identity_pose_unchanged` UNKNOWN and so blocks keep and download.
Draw the overlays with `python -m app.scripts.build_reference_regions --overlay-only --overlay DIR`, correct them, then
put the reviewer's name in `reviewed_by`. The four back-view photos have no geometry and are refused. Geometry is tied
to the image file's hash, so replacing a photo disables it until it is prepared again.

**P3 to do.** Calibrate the thresholds on real accepted and rejected outputs. Texture is the weakest check: a mild blur
passes. Collar, cuffs, construction, category, external details and occlusion have no local check; they are
UNKNOWN unless the inspector is enabled.

The sections below are the 2026-12-24 text; where they disagree with this update, the update is right (for example
`PENDING_P3_CHECKS` no longer exists: see `verify.MANDATORY_GARMENT_CHECKS`).

The customer flow (`/shoot`) is now: upload garment -> analysis -> choose a compatible library photo -> generate ->
mandatory QA -> review / keep / download. Shoots carry `params.reference_locked = true`; the worker edits the
selected library photograph (`app/locked/**`, owner P2). The legacy path is unchanged for every other shoot.

Every locked output is currently **blocked from keep and download** (needs_review, `accepted: false`), on purpose:
the checks below are mandatory and nothing yet produces a PASS for them.

## P1 (library, masks, compatibility)

- **Mask bundles** (P1-03): `backend/app/library/masks/<entry_id>/editable.png`, `protected.png`, `occluder.png`,
  8-bit greyscale, white = set, exact master size (`style_library.library_png(entry)` dimensions, max 2048 px).
  Loader and validation: `app/locked/masks.py` (wrong size or empty editable = error, never ignored). With a bundle,
  `protected_pixels_unchanged` and `identity_pose_unchanged` become measurable (byte-equal by construction).
- **Compatibility engine** (P1-04): `app/locked/preflight.py` holds INTERIM rules (`RULES_VERSION
  interim-2026-12-24`) read from `tags` (front/back) and `photography.crop`. Replace `decide()` with the engine;
  callers (create_shoot, `GET /v1/reference-compatibility`, the worker) only use `decide()` and `REASONS`.
  Consequence today: the four back-view photos (garage, car_windscreen, bar_flash, street_overhead) refuse every
  garment, because the garment analysis never records a back view.
- **Rights** (P1-01): locked outputs show the library person unchanged. No `production_eligible` record exists yet.

## P3 (garment gates, acceptance)

- Mandatory UNKNOWN until gates exist (`app/locked/verify.py PENDING_P3_CHECKS`): `garment_external_details`,
  `garment_internal_label_occluded`, `garment_colour_texture`. The legacy colour score is recorded as an optional,
  uncalibrated measurement only.
- Garment analysis still stores only category + dominant colours: no sleeve, back print, label or construction
  attributes for the compatibility rules or the prompt to use.
- ICC/sRGB canonicalisation (P3-02) is not applied to masters; they are decoded and re-encoded as RGB PNG.
