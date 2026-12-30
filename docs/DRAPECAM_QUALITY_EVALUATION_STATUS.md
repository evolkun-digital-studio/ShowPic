# Drapecam reference-locked quality: evaluation status

Updated 2026-12-28. Evidence is from the 10 reference-locked outputs in the local database on that date and from
the regression tests named below. Nothing in this file comes from a new provider call.

## Changes made on 2026-12-28

| Change | Where | Regression check |
|---|---|---|
| The reference restore never runs when a mask bundle exists (it ran only on the garment there) | `backend/app/locked/engine.py` `finish()` | `test_finish_with_a_mask_bundle_keeps_the_customer_garment_colour_close_to_the_old_one` |
| The reference restore is off without a mask bundle (`locked_restore_reference=False`); the report records `restore.reason = "no_mask_bundle"` | `backend/app/core/config.py`, `engine.py` | `test_finish_without_a_mask_bundle_never_restores_over_the_customer_garment` |
| The garment type is a required choice in `/shoot`, with no "Top" default | `apps/web/src/app/shoot/ShootFlow.tsx`, `src/config/studio.ts` (`toBackendCategory`), `src/lib/studio-api.ts` | `apps/web/tests/garment-category.test.ts` |
| The API rejects a garment with no category (422) instead of storing "top" | `backend/app/modules/garments/router.py` `ApparelIn` | `test_a_garment_without_a_category_is_refused_not_made_a_top`, `test_each_chosen_category_is_stored_and_reaches_the_prompt_unchanged` |

### Trade-off while there are no mask bundles

With the restore off, the scene outside the garment keeps the provider's rendering. That means the provider's
colour grade (measured earlier on lift_mirror as chroma 7.9 -> 11.6 and luma contrast 18.2 -> 23.0), its
resolution (the provider renders at 1024x1536 or less, and the result is scaled up to the library photo's size)
and its texture. The library photo's own camera detail and grade no longer come back, and the small detail
sharpening that ran inside the restore (real gains of 0.00-0.17) is gone. What still runs: the face skin-colour
match (face area only) and the film-grain match, which adds zero-mean monochrome grain and does not move mean
colour.

No background correction was kept. Without a mask, nothing separates garment pixels from scene pixels. The grade
fit is a single colour transform, and it pulled a customer garment within about 10 CIE76 of the library garment
back to the library colour (controlled test on green_seamless: about 5% of a b* +10 shift survived). The library
photo is fully restored, pixel for pixel, only once an approved mask bundle exists, through the compositor.

## Still UNKNOWN

| Check | Why it is UNKNOWN | What closes it |
|---|---|---|
| Protected pixels unchanged (every output) | `backend/app/library/masks/` does not exist: no approved bundles | P1-03 mask bundles with sign-off |
| Pose, hair and head unchanged | The same; seen by eye only. c0ed4124 changed the hair (buzz cut to curls) | Mask bundles plus human review |
| Face (expression, skin continuity, natural look) | No human review is recorded. The skin-colour metric (ΔE 0.31-0.84) is face-to-original-face, not face-to-body (`verify.py` note text is misleading) | Human review of each face |
| Garment colour on dim or tinted scenes: lift_mirror cream jacket (ΔE00 19.6 / 20.4), green_seamless jeans (ΔE00 22.1) | The scene's lighting and the provider's shift cannot be separated without a reference inside the scene | Human review; retest on a neutral scene |
| Lighting naturalness | Visual only, no human sign-off | Human review |
| Logo, print and texture fidelity (P3 gates) | Not implemented; recorded as mandatory UNKNOWN by `verify.py` | P3-03..06 |
| The double-hoodie fix (`SINGLE_UPPER_GARMENT_RULE`) | No output has been generated with prompt `locked-2026-12-28.3` and a hooded product | A paid retest: not run, needs authorisation |

The legacy colour score is not evidence. Its cloth-segmentation mask landed on the wall, the phone or the lining
on 4 of 5 checked outputs, and it scored the jeans-as-jacket output 0.909.

## Library photos to retest or replace

- **lift_mirror: replace or retest.** At 864x1200 it is the smallest master. It has dim, reflective light, and a
  hand and phone in front of the garment, and its visible hoodie underlayer leads to double garments. All 3 of its
  outputs failed a check (hair change, grey wash on a cream jacket, old hoodie below the new hem).
- **green_seamless: retest.** The subject is small in the frame (the garment is 5-8% of the pixels), so detail is
  limited, and the green-tinted light shifts neutral garments (the jeans measured C* 1.3 -> 8.6).
- sofa_flash and ledge_seated: no failure attributed to the photo.

## Uploads limited by their source

Processing cannot recover detail these photos never captured:

- double-knee jeans and the Beyond-Workwear cream jacket: 660x880, flagged `low_resolution`
- the Carhartt hooded jacket: 1600x1600 but flagged `blurry` (sharpness 16.1), which limits logo and texture detail

## Not supported yet

- **Shoes / footwear.** There is no shoe category in the API (`garments/router.py` `CATEGORIES`), no locked slot
  (`preflight.py` `CATEGORY_RULES`) and no prompt text, so the UI does not offer it.
- **"Set"** is sent as `other`, and the locked flow refuses it (`category_unsupported`) before any provider call.
- `/model-shoot/[tool]` keeps its own tool-specific default ("dress" for dress try-on). That flow was not part of
  this change.

## Export quality and resolution (2026-12-28)

### Image path: where resolution or clarity is lost

| Step | What happens | Loss |
|---|---|---|
| Garment upload | Sent as-is (no browser re-encode); `imaging.reencode` decodes it once, ICC -> sRGB, at most 2048 px, stored as PNG | Only for uploads over 2048 px. The source's own JPEG/WebP compression and blur stay (2 of 3 garments were flagged low-res or blurry) |
| Library master | Library originals are JPEG q80-84 with 4:2:0 chroma, 864-1440 px wide; re-encoded to PNG (lossless) at the same size | Source-limited: the originals' compression is baked in |
| Provider input | `canvas.place`: the master is scaled to fit 1024x1024, 1024x1536 or 1536x1024, padded, sent as PNG | ledge_seated x0.711, green_seamless x0.853, sofa_flash x0.948; lift_mirror is enlarged x1.185 (no loss) |
| Provider output | PNG at the canvas size, quality `high` | The render holds no detail finer than the canvas |
| Back to the master grid | `from_canvas`: crop, then Lanczos to the master size | ledge_seated x1.41: about a third of the photo's finest detail does not come back (fe86a9a2: 95% of the output's fine detail survives a round trip through 1024 px, against 66% for the real photo) |
| Finishing and composite | float maths, lossless PNG, sRGB tag; restore is off since 2026-12-28 | Backgrounds are now provider-resolution too |
| Stored master (`image_key`) | PNG, master size, sRGB | none |
| Preview (unkept) | at most 1024 px, JPEG q80 4:2:0, watermarked | Deliberate (anti-reuse). On a 2x screen the main view enlarges it about 1.6x |
| Display (kept) | at most 1600 px, JPEG q90: **was 4:2:0, now 4:4:4** | Chroma edges: mean dE 1.8-2.8 before, 1.4-2.0 after |
| Download | the cleaner strips metadata from the master PNG (exiftool, no re-encode; ICC kept, AI label added). **New: `?format=jpeg`** gives q95 4:4:4 at full size | PNG: none (pixel-identical, verified). JPEG: p99 dE 2.2-3.4 against the master |
| Look page | the main image was drawn `cover` in a 4:5 box (crops 2:3 and 3:4 frames); **now `contain`** | The scene is no longer cropped on screen |

### Upscaling (Real-ESRGAN x4plus, Qualcomm AI Hub ONNX) - evaluated, rejected

Ground truth test: library photos shrunk to the provider's render size and enlarged back. Real-ESRGAN scored 1.4-1.9
dB lower PSNR than Lanczos on all 3 crops, while adding fine detail (HF 13.5-21.9 vs Lanczos 10.2-13.2, truth
11.5-18.4). It looks sharper and is further from the real photo. Visually it smoothed away jersey knit and print
cracking, redrew small sticker text, turned beads into facets and replaced denim twill with painterly scratches.
That breaks the logo rule (it invents lettering), so it is not used. SwinIR was not tested: no weights were available
without an account.

### Native-size provider canvas (opt-in, unverified)

`settings.locked_canvas = "native"` sends the master at its own size (padded to a multiple of 16) and takes it back
without any resampling. It applies only where the standard canvas would shrink the photo. The SDK documents such sizes
for gpt-image-2 / 2.5; for the configured `gpt-image-2.6-sunburst` this needs one authorised call. Cost and latency
rise with the pixel count (a 1440x1920 canvas is 1.76x the pixels of the standard 1024x1536 one).
