# Drapecam continuous learning: audit

Date: 2026-12-30. Base: branch `feat/testing`, commit `ba3ddc2`. "Verified" means that the code path was executed
(tests with the mock provider, or a read-only look at the running stack), not only read.

Classes: **1** implemented and operational · **2** implemented but disabled · **3** partially implemented ·
**4** missing · **5** unverified. "Before" is the state this audit found. "Now" is the state after this change.

## Capabilities

| Capability | Before | Now | Evidence and limits |
|---|---|---|---|
| Image generation (OpenAI, mock for tests) | 1 | 1, unchanged | `app/ai/providers`, `app/workers/pipeline.py`. No new provider and no extra provider call |
| Reference-locked prompt, wording lint | 1 | 1, unchanged | `app/locked/`. The base prompt is byte-identical when nothing is added |
| Garment analysis: main colours, photo quality, colour signature | 1 | 1 | `app/ai/imaging.py`; stored on the garment |
| Garment attributes with confidence, method, version and time | 4 | 4 | Prototype only, not in the repository |
| Brand, text, sleeve, collar, fabric recognition | 4 | 4 | No OCR, logo, fabric or fashion model is installed |
| Colour check on results | 1 | 1 | Weighted CIE76 plus an a\*b\* histogram |
| Quality gate for keep and download | 1 | 1, unchanged | `app/contracts/quality.py`. `QA_ALLOW_UNVERIFIED=true` in the local `.env` lets unknown results through |
| Protected-pixel comparison | 2 | 2 | Code exists; no reference photo has a mask bundle, so the result is UNKNOWN |
| Restoring protected pixels | 2 | 2 | `locked_restore_reference` is off |
| Style similarity check | 2 | 2 | `qa_style_weight = 0` |
| Quality record per dimension | 3 | 3 | The existing quality report only |
| Outfit suggestions | 4 | 4 | Prototype only |
| Clothing change on request (`smart_style`) | 4 | 4 | Prototype only. Other clothes stay as photographed |
| Visual memory | 3 | 3 | The colour signature is stored on the garment; no similarity search uses it |
| DINOv2 / OpenCLIP / SigLIP2 | 5 | 5 | Adapters exist only on the unmerged branch `origin/feat/front`; torch, transformers and open_clip are not installed, so nothing can run |
| Keep and redo reasons | 1 | 1 | Keep and redo are now also read as weak signals |
| Explicit feedback, correction, deletion | 4 | 1 | API plus one optional card on the result page |
| Preference model | 4 | 3 | One small model per workspace. Trains on synthetic data in tests. **Never trained on real feedback** |
| Prompt selection from failures | 4 | 1 | Fixed correction lines from reported problems. Effect with the real provider not measured |
| Training, registry, trial share, rollback | 3 | 3 | Runs are recorded and checked on held-out garments. No trial share and no manual rollback of one model |
| Dataset export | 1 | 1, unchanged | `POST /v1/admin/datasets`; see "Open points" |
| Workspace consent | 1 | 1 | Withdrawal now also deletes that workspace's learning rows and models |
| Admin settings page | 4 | 1 | Admin → Settings |
| Human-labelled benchmark | 4 | 4 | No labelled pairs and no calibrated thresholds |

## Libraries: installed is not the same as usable

| Installed and executed | Not installed |
|---|---|
| numpy, scipy, scikit-image, OpenCV (YuNet face detection), onnxruntime CPU with the rembg clothing mask, pyarrow, pgvector, mlflow client | torch, transformers, open_clip, timm, scikit-learn, LightGBM, XGBoost, lpips, Tesseract, EasyOCR, pandas, joblib |

The preference model is therefore written in numpy. No dependency was added.

## Running environment

- The local stack uses the **paid** OpenAI provider and the **Supabase** database through the session pooler, with one
  connection per process. All development and testing here used separate containers, a throwaway database and the mock
  provider.
- Migrations `0023` (switch) and `0024` (feedback and models) are applied to the Supabase database since 2026-12-30.
- "Prototype only" means built and tested in a separate copy during this work, and not installed.

## Open points

1. **Consent wording.** Settings tells customers that generated images, their settings and keep/redo may be used, and
   that uploaded photos never are. Since version 2026-12-30 it also names feedback and corrections. It has not had a
   legal review.
2. **Manual dataset export** is a separate administrator action and is not controlled by the switch.
3. **No expert benchmark.** Held-out labels come from customers. That measures preference, not garment accuracy.
4. **Frontend packages.** The installed Next.js and its lint rules are 15.5.29, `package.json` asks for 16.5.3. `npm run
   lint` cannot start until the packages are reinstalled.
