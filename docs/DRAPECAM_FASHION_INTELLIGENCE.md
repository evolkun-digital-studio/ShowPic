# Drapecam fashion intelligence

What the system knows about a garment and an outfit today, and what is not installed.

## Installed

| Knowledge | Where it comes from |
|---|---|
| Category | The customer's choice |
| Main colours, colour signature, photo quality | Measured from the photo (`app/ai/imaging.py`) |
| Material, pattern, colour names | Only when the customer confirms them |
| Colour match of a result | The existing quality check |

Other clothes in the picture always stay as in the reference photo.

## Not installed

- Recognition of brand, printed text, logo, sleeve, collar, neckline, fabric or stitching. No such model is present.
- DINOv2, OpenCLIP and SigLIP2. Their code is on an unmerged branch, and the libraries they need are missing.
- Garment facts with a confidence, search for similar garments, outfit suggestions, clothing changes on request and
  A/B trials of prompt lines. A tested prototype of these exists outside the repository.

A quality dimension that nothing measures stays unknown. It is never reported as a pass.

## What is never learned

The preference model sees seven numbers from the quality check (overall, colour, palette and style scores, and whether
the last three exist). It sees no face, body, skin, gender, identity or prompt text. The physique setting stays an
independent configuration that feedback cannot change.
