"""Tag the model reference library with a vision model and rebuild the scenarios.

Run with scripts/index_model_library.py (see README, "Model library"). Safe to run again: unchanged files
(same sha256) keep their tags, new files are tagged, deleted files are removed, scenarios are rebuilt.
"""

import argparse
import base64
import hashlib
import io
import json
import logging
import sys
from collections import Counter
from pathlib import Path

from PIL import Image
from pydantic import ValidationError
from sqlalchemy import delete, func, select

from app.ai import imaging
from app.core import storage
from app.core.config import settings
from app.db.models import ModelReference, Scenario, ScenarioReference
from app.db.session import sync_session

from .library import RANDOM, SCENARIOS, CameraAngle, Framing, Gender, ReferenceTags, Setting, TimeOfDay, get_args

log = logging.getLogger("index_model_library")
IMAGE_TYPES = {".jpg", ".jpeg", ".png", ".webp"}
TAG_FIELDS = [f for f in ReferenceTags.model_fields if f != "file"]
STORAGE_PREFIX = "library/models/"

PROMPT = f"""You are tagging a fashion model reference photo for a photoshoot generator.
Return ONLY a JSON object with exactly these keys:
  "file": the file name given below,
  "gender": one of {list(get_args(Gender))},
  "setting": one of {list(get_args(Setting))},
  "time_of_day": one of {list(get_args(TimeOfDay))}  (use "studio_light" for studio flash/softbox lighting),
  "camera_angle": one of {list(get_args(CameraAngle))},
  "framing": one of {list(get_args(Framing))},
  "pose": short description, e.g. "walking", "leaning on wall", "sitting on stairs", "hands in pockets",
  "background": short description of the background and its colours,
  "lighting": short description, e.g. "soft natural daylight", "warm sunset backlight", "neon night",
  "mood": short description,
  "quality_score": integer 1-10, how good this photo is as a reference for a professional fashion shoot
Use only the listed values for the enum keys. No markdown, no extra keys."""


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _jpeg_data_url(path: Path, max_side: int = 1024) -> str:
    with Image.open(path) as im:
        im = im.convert("RGB")
        im.thumbnail((max_side, max_side))
        buf = io.BytesIO()
        im.save(buf, "JPEG", quality=88)
    return "data:image/jpeg;base64," + base64.b64encode(buf.getvalue()).decode()


def tag_with_vision(path: Path, client=None) -> ReferenceTags:
    """Ask the vision model for tags; retry once when the JSON is missing or invalid."""
    import openai

    client = client or openai.OpenAI(api_key=settings.openai_api_key, timeout=120)
    messages = [
        {"role": "system", "content": PROMPT},
        {
            "role": "user",
            "content": [
                {"type": "text", "text": f"File name: {path.name}"},
                {"type": "image_url", "image_url": {"url": _jpeg_data_url(path)}},
            ],
        },
    ]
    error = None
    for _attempt in range(2):
        if error:
            messages.append({"role": "user", "content": f"That JSON was invalid: {error}. Return corrected JSON only."})
        resp = client.chat.completions.create(
            model=settings.vision_model, messages=messages, response_format={"type": "json_object"}, temperature=0
        )
        text = resp.choices[0].message.content or ""
        try:
            data = json.loads(text)
            data["file"] = path.name  # the model must not rename files
            return ReferenceTags.model_validate(data)
        except (json.JSONDecodeError, ValidationError, TypeError) as exc:
            error = str(exc)[:500]
            messages.append({"role": "assistant", "content": text})
    raise ValueError(f"invalid tags after retry: {error}")


def _upload(path: Path, digest: str) -> str:
    png, _ = imaging.reencode(path.read_bytes())  # strips metadata, bounded size
    key = f"{STORAGE_PREFIX}{digest[:24]}.png"
    if not storage.head(key):
        storage.put_bytes(key, png)
    return key


def rebuild_scenarios(db) -> None:
    refs = db.scalars(select(ModelReference)).all()
    existing = {s.slug: s for s in db.scalars(select(Scenario)).all()}
    for slug in set(existing) - {d.slug for d in SCENARIOS}:
        db.delete(existing.pop(slug))
    db.execute(delete(ScenarioReference))
    for position, d in enumerate(SCENARIOS):
        s = existing.get(d.slug) or Scenario(slug=d.slug)
        s.title, s.description, s.position = d.title, d.description, position
        db.add(s)
        db.flush()
        members = refs if d.slug == RANDOM else [r for r in refs if d.matches(r)]
        db.add_all(ScenarioReference(scenario_id=s.id, reference_id=r.id) for r in members)
        s.cover_reference_id = max(members, key=lambda r: r.quality_score).id if members else None


def summary(db) -> str:
    rows = db.execute(
        select(Scenario.slug, ModelReference.gender, ModelReference.time_of_day, ModelReference.camera_angle)
        .join(ScenarioReference, ScenarioReference.scenario_id == Scenario.id)
        .join(ModelReference, ModelReference.id == ScenarioReference.reference_id)
        .order_by(Scenario.position)
    ).all()
    order = {d.slug: i for i, d in enumerate(SCENARIOS)}
    counts = Counter((g, slug, t, a) for slug, g, t, a in rows)
    total = db.scalar(select(func.count()).select_from(ModelReference))
    lines = [f"References in library: {total}", ""]
    head = f"{'gender':<8}{'scenario':<18}{'time_of_day':<20}{'camera_angle':<15}{'count':>5}"
    lines += [head, "-" * len(head)]
    for (g, slug, t, a), n in sorted(counts.items(), key=lambda kv: (kv[0][0], order[kv[0][1]], kv[0][2], kv[0][3])):
        lines.append(f"{g:<8}{slug:<18}{t:<20}{a:<15}{n:>5}")
    per = Counter((g, slug) for slug, g, _, _ in rows)
    lines += ["", f"{'scenario':<18}" + "".join(f"{g:>8}" for g in ("male", "female"))]
    for d in SCENARIOS:
        lines.append(f"{d.slug:<18}" + "".join(f"{per.get((g, d.slug), 0):>8}" for g in ("male", "female")))
    return "\n".join(lines)


def run(library: Path, force=False, from_json: Path | None = None, tagger=tag_with_vision) -> dict:
    library = library.resolve()
    if not library.is_dir():
        raise SystemExit(f"Model library folder not found: {library}")
    files = sorted(p for p in library.rglob("*") if p.suffix.lower() in IMAGE_TYPES and p.is_file())
    restored = {}
    if from_json:
        restored = {e["file_path"]: e for e in json.loads(from_json.read_text())}
    elif settings.use_mock_ai and tagger is tag_with_vision:
        raise SystemExit("OPENAI_API_KEY is not set: the vision model cannot tag images (or pass --from-json).")
    stats = Counter()
    with sync_session() as db:
        known = {r.file_path: r for r in db.scalars(select(ModelReference)).all()}
        seen = set()
        for path in files:
            rel = path.relative_to(library).as_posix()
            seen.add(rel)
            digest = _sha256(path)
            row = known.get(rel)
            if row and row.file_hash == digest and not force:
                stats["unchanged"] += 1
                continue
            try:
                if rel in restored:
                    tags = ReferenceTags.model_validate(
                        {"file": path.name, **{k: restored[rel][k] for k in TAG_FIELDS}}
                    )
                else:
                    tags = tagger(path)
                key = _upload(path, digest)
            except Exception as exc:  # one bad image never stops the run
                log.warning("skipped %s: %s", rel, exc)
                stats["skipped"] += 1
                continue
            row = row or ModelReference(file_path=rel)
            row.file_hash, row.storage_key = digest, key
            for k in TAG_FIELDS:
                setattr(row, k, getattr(tags, k))
            db.add(row)
            db.commit()  # keep progress if a later image crashes the run
            stats["tagged"] += 1
            log.info("tagged %s: %s", rel, tags.model_dump(exclude={"file"}))
        for rel in set(known) - seen:
            db.delete(known[rel])
            stats["removed"] += 1
        db.flush()
        rebuild_scenarios(db)
        db.commit()
        backup = [
            {"file_path": r.file_path, "storage_key": r.storage_key, **{k: getattr(r, k) for k in TAG_FIELDS}}
            for r in db.scalars(select(ModelReference).order_by(ModelReference.file_path)).all()
        ]
        (library / "model_library.json").write_text(json.dumps(backup, indent=2))
        report = summary(db)
    print(", ".join(f"{k} {stats[k]}" for k in ("tagged", "unchanged", "skipped", "removed")))
    print(report)
    return dict(stats)


def main(argv=None) -> None:
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--library", type=Path, default=Path(settings.model_library_dir), help="folder of model photos")
    p.add_argument("--force", action="store_true", help="re-tag every image, even unchanged ones")
    p.add_argument("--from-json", type=Path, help="restore tags from a model_library.json backup (no vision calls)")
    a = p.parse_args(argv)
    run(a.library, force=a.force, from_json=a.from_json)


if __name__ == "__main__":
    main(sys.argv[1:])
