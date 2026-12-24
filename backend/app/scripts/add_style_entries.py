"""Add reference photos to the ShowPic style library (backend/app/ai/style_library).

    python -m app.scripts.add_style_entries --src <folder> --group studio|street|indoor [--dry-run]

Each image is re-encoded (metadata stripped, long side capped at imaging.MAX_SIDE), copied into
style_library/images as NN-slug.ext and appended to library.json as a skeleton entry: the id, file, group tags and
the fields the script can measure (the grade, from imaging.grade_stats). Everything that has to be seen by eye -
framing, angle, setting, light, pose, lens, crop, subject_gender and the whole `subject` block (hair, expression,
gaze, hands, accessories, ...) - is written as null.

Null fields do not validate: style_library.load_library() raises until a person fills them in, so a half-described
entry can never reach a customer's shoot. Run `--check` to list what is still missing.

The photos stay here. They are served only to site admins through the API and sent to the image provider as the
STYLE REFERENCE; they are never copied into apps/web/public (see backend/tests/test_style_library_private.py).
"""

import argparse
import json
import logging
import re
import shutil
import sys
from pathlib import Path

from app.ai import imaging
from app.ai.style_library import (
    IMAGES_DIR,
    LIBRARY_DIR,
    PHOTOGRAPHY_BOOL,
    PHOTOGRAPHY_CHOICES,
    PHOTOGRAPHY_KEYS,
    SUBJECT_KEYS,
    LibraryError,
)

log = logging.getLogger("add_style_entries")
LIBRARY_JSON = LIBRARY_DIR / "library.json"
GROUPS = {
    "studio": ["studio", "front", "full_body"],
    "street": ["outdoor", "front", "full_body"],
    "indoor": ["indoor", "front", "full_body"],
}
SUFFIXES = {".jpg", ".jpeg", ".png", ".webp"}
# Written as null for a person to fill in; everything else the skeleton can set itself.
BY_EYE = ("framing", "angle", "setting", "light", "subject_gender")
PHOTOGRAPHY_BY_EYE = ("lens_mm", "aperture", "subject_distance", "shutter_feel", "film_stock", "pose", "crop")


def slugify(name: str) -> str:
    return re.sub(r"[^a-z0-9]+", "_", Path(name).stem.lower()).strip("_") or "entry"


def _grade_from_photo(data: bytes) -> dict:
    """The measurable half of the photography block, from imaging.grade_stats. A person still checks it."""
    stats = imaging.grade_stats(imaging.load(data))
    contrast = stats["contrast"]
    black = stats["black_point"]
    warmth_b = stats["warmth_b"]  # + = warm/yellow, - = cool/blue
    return {
        "contrast": "low, flat" if contrast < 45 else ("high, punchy" if contrast > 75 else "medium"),
        "fade": "strong matte fade" if black > 18 else ("slight lifted blacks" if black > 8 else "none"),
        "saturation": "muted" if stats["mean_saturation"] < 14 else
                      ("saturated" if stats["mean_saturation"] > 32 else "natural"),  # fmt: skip
        "white_balance": f"measured b* {warmth_b:+.1f} - name the light source by eye",
        "tint": "neutral",
        "vignette": "soft" if stats["vignette_ratio"] < 0.92 else "none",
        "grain": "fine",
    }


def skeleton(entry_id: str, filename: str, group: str, data: bytes) -> dict:
    grade = _grade_from_photo(data)
    photography = {k: None for k in PHOTOGRAPHY_KEYS}
    photography.update(grade)
    for key in PHOTOGRAPHY_BY_EYE:
        photography[key] = None
    for key in PHOTOGRAPHY_BOOL:
        photography[key] = None  # pose_gendered: decided with the pose
    return {
        "id": entry_id,
        "file": filename,
        **{k: None for k in BY_EYE},
        "tags": list(GROUPS[group]),
        "photography": photography,
        "subject": {k: None for k in SUBJECT_KEYS},  # all by eye: how the subject is presented
        "match_strict": True,
    }


def missing_fields(entry: dict) -> list[str]:
    out = [k for k in BY_EYE if entry.get(k) is None]
    ph = entry.get("photography") or {}
    out += [f"photography.{k}" for k in sorted(PHOTOGRAPHY_KEYS) if ph.get(k) is None]
    sub = entry.get("subject") or {}
    out += [f"subject.{k}" for k in SUBJECT_KEYS if not (isinstance(sub.get(k), str) and sub[k].strip())]
    # a value outside its vocabulary is as unusable as a missing one
    out += [
        f"photography.{k} ({ph[k]!r})"
        for k, allowed in PHOTOGRAPHY_CHOICES.items()
        if ph.get(k) is not None and ph[k] not in allowed
    ]
    return out


def load_json() -> dict:
    return json.loads(LIBRARY_JSON.read_text(encoding="utf-8"))


def check() -> int:
    """List every entry that is not ready. Returns a process exit code."""
    data = load_json()
    incomplete = {e.get("id", "?"): missing_fields(e) for e in data["entries"]}
    incomplete = {k: v for k, v in incomplete.items() if v}
    for entry_id, fields in incomplete.items():
        print(f"{entry_id}: needs {', '.join(fields)}")
    if not incomplete:
        print(f"all {len(data['entries'])} entries are complete")
        return 0
    print(f"\n{len(incomplete)} of {len(data['entries'])} entries still need a human; the library will not load.")
    return 1


def add(src: Path, group: str, dry_run: bool) -> int:
    if group not in GROUPS:
        raise SystemExit(f"--group must be one of {sorted(GROUPS)}")
    if not src.is_dir():
        raise SystemExit(f"{src} is not a folder")
    photos = sorted(f for f in src.iterdir() if f.is_file() and f.suffix.lower() in SUFFIXES)
    if not photos:
        raise SystemExit(f"no {'/'.join(sorted(SUFFIXES))} images in {src}")

    data = load_json()
    existing = {e["id"] for e in data["entries"]}
    next_no = len(data["entries"]) + 1
    added = []
    for photo in photos:
        entry_id = slugify(photo.name)
        while entry_id in existing:
            entry_id += "_2"
        existing.add(entry_id)
        png, _ = imaging.reencode(photo.read_bytes())  # strips metadata, caps the long side
        filename = f"{next_no:02d}-{entry_id}.png"
        entry = skeleton(entry_id, filename, group, png)
        added.append((entry, filename, png))
        next_no += 1

    print(f"{'would add' if dry_run else 'adding'} {len(added)} entries to {LIBRARY_JSON.name} (group {group}):")
    for entry, filename, _ in added:
        print(f"  {entry['id']:<28} {filename}  needs {len(missing_fields(entry))} fields filled in")
    if dry_run:
        return 0

    for _entry, filename, png in added:
        (IMAGES_DIR / filename).write_bytes(png)
    data["entries"].extend(e for e, _, _ in added)
    backup = LIBRARY_JSON.with_suffix(".json.bak")
    shutil.copyfile(LIBRARY_JSON, backup)
    LIBRARY_JSON.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(f"\nwrote {LIBRARY_JSON} (previous copy at {backup.name})")
    print("The library will NOT load until every field above is filled in. Check with:")
    print("  python -m app.scripts.add_style_entries --check")
    return check()


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--src", type=Path, help="folder of reference photos to add")
    ap.add_argument("--group", choices=sorted(GROUPS), help="which tag group the photos belong to")
    ap.add_argument("--dry-run", action="store_true", help="list what would be added and change nothing")
    ap.add_argument("--check", action="store_true", help="list entries that still need fields filled in")
    args = ap.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    if args.check:
        return check()
    if not (args.src and args.group):
        ap.error("--src and --group are required (or use --check)")
    return add(args.src, args.group, args.dry_run)


if __name__ == "__main__":
    try:
        sys.exit(main())
    except LibraryError as exc:  # a pre-existing entry is broken: say so rather than adding to a broken file
        raise SystemExit(f"library.json is not valid: {exc}") from exc
