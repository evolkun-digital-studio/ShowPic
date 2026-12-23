"""Measure EXCLUSIVE V1 on a folder of photographs: garment colour shift, protection effect, latency.

    python scripts/measure_exclusive.py --images app/ai/style_library/images --output-dir /tmp/exclusive-v1

For each image: cloth mask (imaging.output_Apparel_mask, upper/lower/full region chosen by largest coverage),
EXCLUSIVE garment-aware vs the same grade unprotected (protect=False), garment shift on the dominant colours, and
processing time. Writes report.json and a before / unprotected / EXCLUSIVE contact sheet per image for human review.
This is NOT a human aesthetic evaluation: it measures only what the brief's stop condition needs (garment colour).
"""

import argparse
import json
import statistics
import sys
import time
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.ai import imaging  # noqa: E402
from app.ai.aesthetic import exclusive  # noqa: E402
from app.workers.artifacts import digest  # noqa: E402

EXTS = {".jpg", ".jpeg", ".png", ".webp"}


def best_mask(img: Image.Image) -> tuple[np.ndarray | None, str, float]:
    """One cloth-seg prediction (the session returns upper/lower/full masks together); keep the largest region."""
    started = time.perf_counter()
    masks = imaging._cloth_seg_session().predict(img.convert("RGB"))
    best = (None, "none", 0.0)
    for region, index in imaging.CLOTH_MASK_INDEX.items():
        m = np.asarray(masks[index].resize((256, int(256 * img.height / img.width)))) > 127
        if m.mean() >= imaging.MIN_MASK_COVERAGE and m.mean() > best[2]:
            best = (m, region, float(m.mean()))
    return best[0], best[1], (time.perf_counter() - started) * 1000


def sheet(images: list[Image.Image], labels: list[str], height: int = 640) -> Image.Image:
    scaled = [im.resize((int(im.width * height / im.height), height)) for im in images]
    out = Image.new("RGB", (sum(s.width for s in scaled), height + 28), "white")
    x = 0
    draw = ImageDraw.Draw(out)
    for s, label in zip(scaled, labels, strict=True):
        out.paste(s, (x, 28))
        draw.text((x + 8, 8), label, fill="black")
        x += s.width
    return out


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--images", required=True, type=Path)
    ap.add_argument("--output-dir", required=True, type=Path)
    ap.add_argument("--max-delta-e", type=float, default=3.0)
    args = ap.parse_args()
    if args.output_dir.exists():
        raise FileExistsError(f"Refusing to overwrite {args.output_dir}")
    args.output_dir.mkdir(parents=True)
    rows = []
    for path in sorted(p for p in args.images.iterdir() if p.suffix.lower() in EXTS):
        data = path.read_bytes()
        img = imaging.load(data)
        img.thumbnail((1536, 1536))  # production candidates are 1024x1536
        mask, region, seg_ms = best_mask(img)
        sha = digest(data)
        finished, rep = exclusive.finish(img, mask, input_sha256=sha, max_garment_delta_e=args.max_delta_e)
        unprot, rep_u = exclusive.finish(img, mask, input_sha256=sha, protect=False, max_garment_delta_e=999)
        sheet([img, unprot, finished], ["raw", "unprotected grade", f"EXCLUSIVE ({rep['mode']})"]).save(
            args.output_dir / f"{path.stem}.jpg", quality=88)
        rows.append({
            "image": path.name, "size": list(img.size), "mask_region": region,
            "mask_coverage": round(float(mask.mean()), 4) if mask is not None else 0.0,
            "mode": rep["mode"], "segmentation_ms": round(seg_ms), "finish_ms": rep["processing_ms"],
            "exposure_gain": rep["exposure_gain"], "wb_gains": rep["white_balance_gains"],
            "garment_grade_strength": rep["garment_grade_strength"],
            "protected_max_weighted_de": rep["garment_shift"]["max_weighted_delta_e"],
            "protected_max_de76": rep["garment_shift"]["max_delta_e76"],
            "protected_max_hue_deg": rep["garment_shift"]["max_hue_shift_deg"],
            "unprotected_max_weighted_de": rep_u["garment_shift"]["max_weighted_delta_e"],
            "unprotected_max_hue_deg": rep_u["garment_shift"]["max_hue_shift_deg"],
            "within_limit": rep["within_limit"],
        })
        print(json.dumps(rows[-1]))
    summary = {
        "preset": exclusive.PRESET_VERSION, "processing": exclusive.PROCESSING_VERSION,
        "params_hash": exclusive.params_hash(exclusive.DEFAULT), "max_delta_e": args.max_delta_e,
        "images": len(rows), "garment_aware": sum(r["mode"] == "garment_aware" for r in rows),
        "within_limit": sum(r["within_limit"] for r in rows),
        "finish_ms_p50": statistics.median(r["finish_ms"] for r in rows) if rows else None,
        "finish_ms_max": max((r["finish_ms"] for r in rows), default=None),
        "segmentation_ms_p50": statistics.median(r["segmentation_ms"] for r in rows) if rows else None,
        "protected_weighted_de_p50": statistics.median(r["protected_max_weighted_de"] for r in rows) if rows else None,
        "unprotected_weighted_de_p50": statistics.median(r["unprotected_max_weighted_de"] for r in rows)
        if rows else None,
    }
    (args.output_dir / "report.json").write_text(json.dumps({"summary": summary, "rows": rows}, indent=2) + "\n")
    print(json.dumps(summary, indent=2))


if __name__ == "__main__":
    main()
