"""Shoot Option 2: the customer picks a model identity and, separately, a reference photograph.

The reference photograph sets the scene, pose, light and framing; the selected model sets who is in it; the uploaded
garment is the product. Option 1 (app.locked, the person in the library photograph stays) is a different mode with its
own code path: nothing in this package runs for it.

- faces.py   - finds a face, measures it, compares two faces; prepares faces for the image model
- sheet.py   - proposes the views on an uploaded model sheet, crops them
- store.py   - model identities in the database: drafts, versions, approval, what customers may see
- scene.py   - what the reference photograph shows of the head; which of the model's photos suit it; picker filters
- prompt.py  - the instructions sent with the images
- engine.py  - plan / finish / verify, called by the worker (app.workers.pipeline)
- protect.py - puts the reference photograph's own background back
"""

REFERENCE_LOCKED = "REFERENCE_LOCKED"
MODEL_IDENTITY_REFERENCE = "MODEL_IDENTITY_REFERENCE"
MODES = (REFERENCE_LOCKED, MODEL_IDENTITY_REFERENCE)
PIPELINE_VERSION = "identity-2027-01-02.1"


def is_identity(params: dict | None) -> bool:
    return (params or {}).get("generation_mode") == MODEL_IDENTITY_REFERENCE
