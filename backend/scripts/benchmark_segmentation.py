"""Phase 2B step 17: current cloth segmentation at several resolutions (no SAM).

    python scripts/benchmark_segmentation.py --images app/ai/style_library/images --output-dir /tmp/seg-v1 [--repeats 3]

Two separate knobs are measured, because rembg's u2net_cloth_seg always resizes its input to a fixed model size
(768x768 in rembg's predict, and the ONNX graph declares 768x768):
- input size: the photo is downscaled to native / 768 / 512 / 384 px long side BEFORE segmentation. The model
  still runs at 768, so this only changes the pre-resize and the LANCZOS mask resize back to image size.
- model size: the network itself run at 768 / 512 / 384 (only if onnxruntime accepts the non-768 shape).

There is no ground-truth garment mask, so quality is reported as agreement with the production setting (native input,
768 model) at the 256-px QA mask resolution: IoU, coverage ratio, and pixels added outside / dropped inside the
reference ("leakage" and "loss" relative to production, not relative to truth). Timings are per stage, warm, median of
--repeats runs after one warm-up per image.
"""

import argparse
import json
import statistics
import sys
import time
from pathlib import Path

import numpy as np
from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.ai import imaging  # noqa: E402

EXTS = {".jpg", ".jpeg", ".png", ".webp"}
INPUT_SIZES = ("native", 768, 512, 384)
MODEL_SIZES = (768, 512, 384)
MASK_WIDTH = 256  # imaging.output_Apparel_mask resolution used by QA


def _softmax_argmax(out: np.ndarray) -> np.ndarray:
    return np.argmax(out[0], axis=0)  # (H, W) class map: 0 background, 1 upper, 2 lower, 3 full


def segment(session, img: Image.Image, model_size: int) -> tuple[dict, dict]:
    """rembg's predict, split into timed stages, returning the 3 region masks at MASK_WIDTH."""
    t = {}
    s = time.perf_counter()
    feed = session.normalize(img, (0.485, 0.456, 0.406), (0.229, 0.224, 0.225), (model_size, model_size))
    t["normalize_ms"] = (time.perf_counter() - s) * 1000
    s = time.perf_counter()
    out = session.inner_session.run(None, feed)
    t["inference_ms"] = (time.perf_counter() - s) * 1000
    s = time.perf_counter()
    classes = Image.fromarray(_softmax_argmax(out[0]).astype("uint8"), mode="L")
    # Production path: rembg resizes the class map to the full image (LANCZOS), QA then resizes to 256 wide.
    full = classes.resize(img.size, Image.Resampling.LANCZOS)
    t["mask_to_image_ms"] = (time.perf_counter() - s) * 1000
    s = time.perf_counter()
    small = np.asarray(full.resize((MASK_WIDTH, int(MASK_WIDTH * img.height / img.width))))
    masks = {region: small == idx + 1 for region, idx in imaging.CLOTH_MASK_INDEX.items()}
    t["mask_to_qa_ms"] = (time.perf_counter() - s) * 1000
    return masks, t


def compare(ref: np.ndarray, m: np.ndarray) -> dict:
    if m.shape != ref.shape:
        m = np.asarray(Image.fromarray(m.astype(np.uint8) * 255).resize(ref.shape[::-1], Image.NEAREST)) > 127
    union = (ref | m).sum()
    return {
        "iou": float((ref & m).sum() / union) if union else 1.0,
        "coverage_ratio": float(m.mean() / ref.mean()) if ref.mean() else None,
        "leakage_vs_ref": float((m & ~ref).sum() / max(1, ref.sum())),
        "loss_vs_ref": float((ref & ~m).sum() / max(1, ref.sum())),
    }


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--images", required=True, type=Path)
    ap.add_argument("--output-dir", required=True, type=Path)
    ap.add_argument("--repeats", type=int, default=3)
    args = ap.parse_args()
    if args.output_dir.exists():
        raise FileExistsError(f"Refusing to overwrite {args.output_dir}")
    args.output_dir.mkdir(parents=True)

    s = time.perf_counter()
    session = imaging._cloth_seg_session()
    load_ms = (time.perf_counter() - s) * 1000
    model_ok = {}
    probe = Image.new("RGB", (64, 64))
    for size in MODEL_SIZES:
        try:
            segment(session, probe, size)
            model_ok[size] = True
        except Exception as exc:  # static ONNX shape: record and skip
            model_ok[size] = f"{type(exc).__name__}: {str(exc)[:160]}"

    configs = [(i, 768) for i in INPUT_SIZES] + [("native", m) for m in MODEL_SIZES if m != 768 and model_ok[m] is True]
    rows = []
    for path in sorted(p for p in args.images.iterdir() if p.suffix.lower() in EXTS):
        original = imaging.load(path.read_bytes())
        original.thumbnail((imaging.MAX_SIDE, imaging.MAX_SIDE))
        reference = None
        for input_size, model_size in configs:
            img = original.copy()
            s = time.perf_counter()
            if input_size != "native":
                img.thumbnail((input_size, input_size))
            resize_ms = (time.perf_counter() - s) * 1000
            segment(session, img, model_size)  # warm-up for this shape
            runs = []
            for _ in range(args.repeats):
                masks, t = segment(session, img, model_size)
                runs.append(t)
            timing = {k: round(statistics.median(r[k] for r in runs), 1) for k in runs[0]}
            timing["input_resize_ms"] = round(resize_ms, 1)
            timing["total_ms"] = round(sum(timing.values()), 1)
            if reference is None:
                reference = masks
                best_region = max(masks, key=lambda r: masks[r].mean())
            row = {"image": path.name, "native_size": list(original.size), "input": input_size, "model": model_size,
                   "region": best_region, "coverage": round(float(masks[best_region].mean()), 4), **timing,
                   **{k: (round(v, 4) if isinstance(v, float) else v)
                      for k, v in compare(reference[best_region], masks[best_region]).items()}}
            rows.append(row)
            print(json.dumps(row))

    summary = {}
    for input_size, model_size in configs:
        sel = [r for r in rows if r["input"] == input_size and r["model"] == model_size]
        key = f"input={input_size},model={model_size}"
        summary[key] = {
            "images": len(sel),
            **{f"{m}_p50": round(statistics.median(r[m] for r in sel), 1)
               for m in ("total_ms", "inference_ms", "mask_to_image_ms", "normalize_ms")},
            "iou_p50": round(statistics.median(r["iou"] for r in sel), 4),
            "iou_min": round(min(r["iou"] for r in sel), 4),
            "leakage_p50": round(statistics.median(r["leakage_vs_ref"] for r in sel), 4),
            "loss_p50": round(statistics.median(r["loss_vs_ref"] for r in sel), 4),
        }
    report = {"session_load_ms": round(load_ms), "model_sizes_supported": model_ok, "summary": summary, "rows": rows}
    (args.output_dir / "segmentation.json").write_text(json.dumps(report, indent=2) + "\n")
    print(json.dumps({k: v for k, v in report.items() if k != "rows"}, indent=2))


if __name__ == "__main__":
    main()
