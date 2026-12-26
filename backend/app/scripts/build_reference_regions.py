"""Prepare the body geometry of the library photographs (app/library/regions), once, offline.

    python -m app.scripts.build_reference_regions [--entry ID ...] [--overlay DIR]

Segments each annotated photo (clothing and person models baked into the worker image), writes the label map PNG and
records the hash of the exact pixels it belongs to in regions.json. --overlay writes review images: green = editable
for a full-sleeve garment, red = protected, blue = foreground objects, dots = joints. A person has to look at those
and set "reviewed_by" in regions.json; until then QA keeps identity_pose_unchanged at UNKNOWN.
"""

import argparse
import io
import json
from pathlib import Path

import numpy as np
from PIL import Image

from app.ai import imaging, style_library
from app.locked import regions


def _person_mask(img: Image.Image) -> np.ndarray:
    from onnxruntime import SessionOptions
    from rembg.sessions.u2net_human_seg import U2netHumanSegSession

    opts = SessionOptions()
    opts.enable_cpu_mem_arena = False
    opts.enable_mem_pattern = False
    return np.asarray(U2netHumanSegSession("u2net_human_seg", opts).predict(img)[0]) > 127


def _main_parts(mask: np.ndarray, person: np.ndarray) -> np.ndarray:
    """Drops specks and clothing found off the person (a poster, a shadow), and fills pinholes."""
    import cv2

    near = cv2.dilate(person.astype(np.uint8), np.ones((9, 9), np.uint8)) > 0
    n, labels, stats, _ = cv2.connectedComponentsWithStats((mask & near).astype(np.uint8), 8)
    if n < 2:
        return np.zeros_like(mask)
    areas = stats[:, cv2.CC_STAT_AREA].copy()
    areas[0] = 0
    kept = np.isin(labels, np.nonzero(areas >= 0.05 * areas.max())[0])
    closed = cv2.morphologyEx(kept.astype(np.uint8), cv2.MORPH_CLOSE, np.ones((9, 9), np.uint8))
    return closed > 0


def label_map(img: Image.Image) -> np.ndarray:
    person = _person_mask(img)
    masks = imaging._cloth_seg_session().predict(img)
    upper = _main_parts(np.asarray(masks[0]) > 127, person)
    lower = _main_parts(np.asarray(masks[1]) > 127, person) & ~upper
    return (upper * regions.UPPER + lower * regions.LOWER + person * regions.PERSON).astype(np.uint8)


def overlay(img: Image.Image, entry_id: str) -> Image.Image:
    import cv2

    body = regions.load_body(entry_id)
    t = regions.target(body, "upper", sleeve="full", leg=None, category="jacket")
    a = np.asarray(img).astype(float)
    for mask, colour in ((t.bundle.editable, (0, 255, 0)), (t.bundle.protected, (255, 0, 0)),
                         (t.bundle.occluder, (0, 80, 255))):  # fmt: skip
        a[mask] = a[mask] * 0.6 + np.array(colour) * 0.4
    a = np.ascontiguousarray(a.astype(np.uint8))
    for limb in (*body.arms, *body.legs):
        for x, y in limb.points:
            cv2.circle(a, (round(x), round(y)), 9, (255, 255, 0), -1)
    return Image.fromarray(a)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--entry", action="append")
    ap.add_argument("--overlay", type=Path)
    ap.add_argument("--overlay-only", action="store_true", help="joints changed, segmentation did not")
    args = ap.parse_args()
    path = regions.REGIONS_DIR / "regions.json"
    data = json.loads(path.read_text(encoding="utf-8"))
    for entry_id in args.entry or list(data["entries"]):
        img = Image.open(io.BytesIO(style_library.library_png(entry_id))).convert("RGB")
        if not args.overlay_only:
            out = regions.REGIONS_DIR / f"{entry_id}.png"
            Image.fromarray(label_map(img)).save(out, optimize=True)
            data["entries"][entry_id]["source_sha256"] = regions.source_sha256(entry_id)
            path.write_text(json.dumps(data, indent=1) + "\n", encoding="utf-8", newline="\n")
            regions.annotations.cache_clear()
        regions.load_body.cache_clear()
        if args.overlay:
            args.overlay.mkdir(parents=True, exist_ok=True)
            overlay(img, entry_id).save(args.overlay / f"{entry_id}.png")
        body = regions.load_body(entry_id)
        print(entry_id, "sleeves end at", [round(x.covered_to, 2) for x in body.arms], flush=True)


if __name__ == "__main__":
    main()
