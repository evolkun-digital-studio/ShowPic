# ShowPic: built-in style library prompt (paste into Claude Code / Codex)

Customers should no longer upload their own reference photos. Instead, ShowPic ships with its own **style library**: 11 editorial streetwear photos that the AI uses as references for pose, camera angle, location, lighting and film look. Customers only upload their apparel. ShowPic picks the right library photo for each shoot.

First read these files, then make the changes below:
`backend/app/ai/prompts.py`, `backend/app/workers/pipeline.py`, `backend/app/ai/tools/base.py`, `backend/app/ai/tools/generation.py`, `backend/app/modules/shoots/router.py`, `apps/web/src/app/(app)/shoots/new/page.tsx`, `apps/web/src/app/model-shoot/[tool]/Forms.tsx`, `apps/web/src/app/model-shoot/[tool]/params.ts`, `apps/web/src/app/model-shoot/[tool]/page.tsx`, `apps/web/src/lib/api.ts`, `backend/tests/test_references.py`.

> **Important:** we are not training or fine-tuning a model. The image model "learns" from the library because, on every generation, we send 1 library photo as an extra input image and add a written style guide to the prompt. Do not add any training or fine-tuning code.

---

## 1. The library (already in the repo)

The images are in `backend/app/ai/style_library/images/`. Create `backend/app/ai/style_library/library.json` with one entry per image, exactly as below:

| id | file | framing / pose | angle | setting | light / look | tags |
|---|---|---|---|---|---|---|
| garage | 01-garage-back-over-shoulder.jpg | full body, back view, looking over shoulder, hand in pocket | eye level | vaulted brick garage, stacked tyres, car parts | fluorescent tube, warm film tone | back, indoor, gritty, full_body |
| car_windscreen | 02-car-windscreen-back-sun.jpg | 3/4 body, back view, head turned to profile | low, shot through a vintage car windscreen | Mediterranean courtyard, olive trees | hard sun, blue sky, lens flare | back, outdoor, sunny, car |
| red_studio | 03-red-studio-high-angle.png | full body, front, hands in pockets, looking up at camera | high angle from above | red seamless studio | dramatic red gel light, deep vignette | front, studio, high_angle, bold |
| fence | 04-fence-low-angle-sky.jpg | 3/4 body, front, one arm holding a fence post | low angle | chain-link fence, open sky | bright midday sun, clean colour | front, outdoor, sunny, low_angle |
| bar_flash | 05-bar-flash-back.jpg | 3/4 body, back view, drink in hand | eye level | dim bar, motion-blurred people behind | direct on-camera flash, night | back, indoor, night, flash |
| street_overhead | 06-street-overhead-back.jpg | full body, back view, on a phone call | high angle from above | city street, yellow road lines, bollard | hard sun, strong shadows, muted tones | back, outdoor, street, high_angle |
| ledge_seated | 07-ledge-seated-low-angle.jpg | full body, seated on a stone ledge, arms behind head | low angle | sticker-covered pole, granite wall | soft flash, cool film tone | front, outdoor, street, seated |
| street_walk | 08-street-walk-film.jpg | 3/4 body, front, walking | eye level | city pavement, blurred car behind | 35mm film, natural daylight, grain | front, outdoor, street, film |
| car_golden | 09-car-golden-hour-seated.jpg | full body, seated on asphalt leaning on a car, laughing | slightly high | parking lot, red vintage car | golden hour, long shadows, warm film | front, outdoor, golden_hour, car, seated |
| sofa_flash | 10-sofa-lying-flash.webp | 3/4 body, lying on a sofa, retro phone | high angle | retro living room, green sofa | direct flash, saturated interior | front, indoor, flash, lying |
| court_fisheye | 11-court-fisheye-film.jpg | 3/4 body, front, head tilted | low, fisheye lens | basketball court, apartment blocks, graffiti | sunny, heavy film grain, vignette | front, outdoor, fisheye, film |

Also add a short `style_guide` string to the JSON, used in every prompt:

> "Candid editorial streetwear photography. Real locations, not a plain studio, except the red studio look. Shot on 35mm film or with direct flash: natural grain, true-to-life skin, slightly imperfect framing. Relaxed, confident, unposed body language. Oversized fits. The garment's print or graphic is the hero of the frame: fully visible, flat, sharp and readable. Back-print garments are shot from behind or over the shoulder."

Create `backend/app/ai/style_library/__init__.py` with:
- `load_library()`: reads the JSON once (cache it) and returns the entries.
- `pick_reference(preset, garment_meta, seed) -> entry`: chooses one entry.
  - If the garment has a back print (the garment's `view`/`side` is "back", or the preset pose is back view), pick from entries tagged `back`. Otherwise pick from `front`.
  - If the preset or look has a setting (studio / outdoor / indoor / night), prefer entries with that tag.
  - Between equal matches, choose by `seed`, so a redo with the same seed gets the same reference and a new seed gets a different one.
- `library_png(entry) -> bytes`: loads the file and passes it through `imaging.reencode` (strips metadata, max 2048 px). Cache the result in memory.

Make sure the images are included in the backend Docker image (check `backend/Dockerfile` and `backend/.dockerignore`).

## 2. Backend: use the library in generation

1. **`prompts.py`**: add a new label `STYLE_REFERENCE = "STYLE REFERENCE"` and this rule. Add it whenever a style reference is in the inputs:

   > "STYLE REFERENCE: Copy only the photography from the style reference: pose, framing, camera angle, lens, location type, lighting, colour grade and film grain. Do NOT copy the person: generate a different adult model with a different face. Do NOT copy any clothing, logo, text or print from the style reference: the only garment graphics in the result come from the PRODUCT image. PRODUCT fidelity always wins over the style reference."

   Then add the library's `style_guide` text and the chosen entry's description (framing, angle, setting, light) as a `SCENE:` line. When the customer chose their own scene or pose in the realistic/custom options, use theirs and only take light and film look from the reference.
2. **`pipeline.py`**: in `provider_inputs`, put the library image right after the brand-model photos and label it `STYLE_REFERENCE`, still keeping the total under `MAX_INPUT_IMAGES`. Do this for every on-model shoot. Skip it for flat lays (`preset.kind == "flatlay"`). Save the chosen library `id` in the output's reproducibility metadata (where `"references"` is stored today), so a redo uses the same entry.
3. **Remove customer reference uploads:**
   - `tools/base.py`: remove `"reference"` from `prompt_mode` (keep `"realistic"` and `"custom"`), and remove the `references` and `reference_note` fields from `ShootIn`.
   - `tools/generation.py`: remove `pose_reference_key` (change pose), `model_reference_key` / `model_ref_mode` (model changer), and `scene_reference_key` (change scene), with their validators and their `reference = ...` attributes. Each tool keeps its preset options; when no preset is chosen, the style library supplies pose or scene.
   - `shoots/router.py`: delete `validate_references`, `_moderate_references`, and the reference-mode branches in create shoot. Return a clear 400 `reference_mode_removed` if an old client still sends `prompt_mode: "reference"` or `references`.
   - **Keep the `shoots.references` DB column and `ShootOut.references`** so old shoots still show their photos. No migration that drops data.
   - **Do not touch brand models.** Brands can still upload photos of their own model in `/brand-models`; that is a different feature.

## 3. Frontend: remove the reference options

- `shoots/new/page.tsx`: remove the "Use references" mode card, `ReferencesSection`, `ReferenceBox`, `REF_BOXES`, the upload state, the consent checkbox for model references, the note field and every "Add at least one reference image" / "Waiting for reference uploads" message. Only "Realistic" and "Custom" modes remain. Add one small line under the mode picker: "Each shoot is styled from the ShowPic editorial library." The credit estimate no longer adds anything for references.
- `model-shoot/[tool]/Forms.tsx`, `params.ts`, `page.tsx`: remove the `"reference"` option from every `Choice` (prompt mode, pose mode, model mode, scene mode), remove `RefUpload` and the "Remove reference" button, and remove the reference checks (`invalidRef`, the consent rule for `model_reference_key`). Delete `RefUpload` if nothing else uses it.
- `lib/api.ts`: `PromptMode` becomes `"realistic" | "custom"`. Remove `references` and `reference_note` from the create-shoot body. Keep `ReferenceOut` and `Shoot.references` for reading old shoots.
- `shoots/[id]/page.tsx`: keep the read-only `References` block for old shoots. Don't add anything new.
- **Optional:** on `/shoot` or the new-shoot page, show the 11 library images in a small read-only "Our look" strip (thumbnails only, no selection). To do that, serve them from `apps/web/public/images/style-library/`, resized to 600 px wide WebP.

## 4. Tests

- Rewrite `backend/tests/test_references.py`: sending `prompt_mode: "reference"` or `references` returns 400 `reference_mode_removed`; old shoots with stored references still list correctly.
- Add `backend/tests/test_style_library.py`:
  - all 11 files exist and load;
  - `pick_reference` returns a `back` entry for a back-print garment and a `front` one otherwise;
  - the same seed gives the same entry;
  - on-model shoots send exactly one `STYLE REFERENCE` input, and flat lays send none;
  - the prompt contains the "do not copy the person / logos" rule.
- Update `test_tool_change_pose.py`, `test_tool_model_changer.py` and `test_tool_change_scene.py` for the removed reference fields.
- Run `pytest` in `backend/` and `npm run lint && npm run build` in `apps/web/`. Fix everything until it's green.

## Done when
- No screen lets a customer upload a reference photo (brand models excepted).
- Every on-model generation is styled from a library photo, and the result never copies the library person's face or the library garment's logos or text.
- Old shoots still open with their photos, and all tests and the web build pass.
