# Shoot Option 2: model identity + reference photography

The customer picks a garment, a model and a library photo. The result should show the selected model's face, hair and
skin in the library photo's pose, light and framing, wearing the garment. Option 1 (`reference_locked`) is unchanged.

## What the audit found

| Existing part | Use in Option 2 |
|---|---|
| `app/locked` canvas, garment rules, preflight, grain | Imported read-only |
| Outbox, leases, credit hold and refund, idempotency keys | Same path; no second job or credit system |
| OpenAI image-edit adapter | Same provider; takes several input images already |
| Style library | Same photos, metadata and presets; managed separately from models |
| Quality gate | Same report format, with identity checks added |
| `refine.match_skin` | Not used: it moves the face towards the reference person's colour |
| Face refresh (Option 1) | Not used in this mode |

Fixed on the way: `pipeline.generate_output` crashed for every image tool (enhance, background and others) because
`base_prompt` was read before it was set. This was already in the released code.

## How one image is made

1. `create_shoot` checks model (approved, active, authorised), garment, photo and pair before any credit is held. The
   model version is stored with the shoot, so a redo uses the same photos later.
2. `scene.head_of` finds the head in the photo: visible, hidden or unclear. Unclear photos are refused.
3. The reference person's face is blurred before the photo leaves the server.
4. The provider gets: the photo, the garment, the approved portrait and, if closer to the head angle, one more approved
   view. From behind it gets the back of the model's head. Sheets, captions, detail tiles and swatches are never sent.
5. The result goes back on the photo's pixel grid. Background is restored from the photo outside garment, skin and head,
   so the old face cannot return. SAM2 is not used.
6. Identity is compared. A clearly wrong person gets one more try, then the image fails and its credit is returned.

Code: `backend/app/identity/` (faces, sheet, store, scene, prompt, protect, engine).

## Identity result

| Result | When |
|---|---|
| FAIL | Similarity below `IDENTITY_REJECT_THRESHOLD` (0.30), or closer to the reference person than to the model |
| UNKNOWN | Not measurable, or similar while no reviewed threshold is set |
| PASS | At or above `IDENTITY_MATCH_THRESHOLD`, which stays empty until set from human-reviewed images |
| NOT_APPLICABLE | The face is hidden in the photo |

**Without `IDENTITY_FACE_MODEL` no comparison happens**: every visible face is UNKNOWN, a wrong person is not caught
automatically, and views on a sheet are not compared. UNKNOWN images are shown but cannot be downloaded unless
`QA_ALLOW_UNVERIFIED` is on. Expression, eyes, hairline, hands and light are not measured. The garment checks that are
still open for Option 1 are UNKNOWN here too.

## Data and privacy

Migration `0026`: `model_identities`, `model_identity_assets`, six nullable columns on `shoots`. Row-level security is on
with no policies. No face embedding is stored. Files under `model-identities/` cannot get a browser link; admins read them
through a checked endpoint, customers only get name and approved thumbnail. Option 2 images are left out of the dataset
views, and feedback never changes a model. Withdrawn models can be archived and their photos deleted; past shoots stay.

## Admin: Models

Add model, upload one sheet (or single photos), correct the boxes, record the agreement, confirm that all views show one
person, approve. The approved version stays in use while a new one is reviewed. No views are invented or mirrored.

## Provider options looked at

| Option | Finding |
|---|---|
| Current adapter, several input images | Used. No new licence or hardware |
| InstantID | README: released checkpoints and InsightFace face models are for research only |
| IP-Adapter FaceID | Model card: research only, not for commercial use |
| PuLID-FLUX | Code Apache 2.0, but FLUX.1-dev terms are non-commercial and it uses InsightFace; needs about 12-16 GB GPU memory |
| SFace (comparison only) | Apache 2.0, runs on CPU, 37 MB; training data is not documented. Off unless configured |

None of these was enabled. Licences should be read again before any later decision.

## Test results

Local containers, test databases, mock provider, no paid call (2026-12-31):

- Option 2 (`tests/test_model_identity.py`): 30 passed.
- Migration (`tests/test_before_migration_0025.py`, `0026`): Option 1 works on the older schema; rows survive.
- Option 1 and the rest of the backend: all suites passed. Most ran with the garment segmentation replaced by the simple
  mask to save memory; the two tests of the segmentation itself ran with the real model.
- Web: 67 unit tests, type check and lint passed.
- Browser (desktop and phone): admin from sheet to approval, customer from garment to result.
- Sample sheet, scratch copy only: 7 upper views and 8 detail tiles found and named.

## Not proven yet

All generation tests use drawn faces and a mock provider. They prove the workflow, rights, credits and what is sent. They
do **not** prove that the provider reproduces a real model's face. Before customers use this:

1. Generate an approved set with real calls: several models, garments and photos (front, turned, from behind, half body).
2. Have people judge likeness, expression, hairline, skin match, hands, garment and seams.
3. Set `IDENTITY_MATCH_THRESHOLD` from those judgements, and check the rejection limit.

Known limits: unusual sheet layouts have to be cut by hand; a photo whose face cannot be found (`subway_seated`) is not
offered; exact likeness and expression depend on the provider.
