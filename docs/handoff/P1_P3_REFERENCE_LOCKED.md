# Reference-locked flow: what P1 and P3 need to deliver (2026-12-24)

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
