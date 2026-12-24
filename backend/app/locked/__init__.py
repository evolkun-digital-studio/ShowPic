"""Reference-locked generation (owner P2, plan section 7 `backend/app/locked/**`).

The customer picks a garment and one library photograph. The library photograph is the source of truth for the
person, pose, hair, expression, background, camera, framing and light; only the garment changes.

- preflight.py  - which (garment, library photo) pairs are allowed, checked before any credit hold or provider call
- canvas.py     - fits the library master onto the provider canvas without stretching, and crops the result back
- masks.py      - reads P1's mask bundle for a library photo (editable / protected / occluder), if one is approved
- composite.py  - deterministic compositing: protected and occluder pixels are copied from the master, byte-equal
- prompt.py     - the neutral garment-only prompt (no identity, look, camera or light wording)
- verify.py     - the QualityReport (app.contracts.quality) written for every locked output

Shoots opt in with params["reference_locked"] = true. Every other shoot keeps the legacy path unchanged.
"""

PARAM = "reference_locked"


def is_locked(params: dict | None) -> bool:
    return bool((params or {}).get(PARAM))
