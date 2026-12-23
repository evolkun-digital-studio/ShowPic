"""Phase 2B annotation: blinded ratings -> agreement -> consensus/conflicts -> showpic-fidelity-benchmark-v1 manifest.

Benchmark directory layout (private, outside Git):
    candidates.jsonl       collector output: pair_id, garment_ref, image refs, lineage (never served to raters)
    images/<opaque>.png    re-encoded images, opaque names (reveal nothing about outcome or provider)
    ratings/<rater>.jsonl  append-only; the latest line per pair wins (a rater may correct themselves)
    tags/<rater>.jsonl     garment tags (material, logo/text/print, construction), latest per garment wins
    adjudications.jsonl    optional: final decisions for conflicting pairs
    prefs/<rater>.jsonl    EXCLUSIVE before/after preference (independent of fidelity)

Consensus rules (documented, deterministic, never a silent average of a real disagreement):
- conflict: overall_identity range >= 3, OR one rater says KEEP while another says REDO. Conflicting pairs are left
  OUT of the manifest until adjudications.jsonl decides them.
- acceptable (garment faithfully represented): median overall_identity >= 4 (x.5 medians round down: a tie between
  "faithful" and "changed" counts as changed). KEEP/REDO are separate targets, not part of acceptability.
- severity: median overall 4-5 none, 3 minor, 2 major, 1 critical.
- per-dimension label: median >= 4 pass, 3 uncertain, <= 2 fail, all N/A -> not_applicable.
- failure_types (unacceptable pairs only): reasons ticked by at least half of the raters.
"""

from __future__ import annotations

import json
import math
import re
import statistics
from collections import Counter, defaultdict
from datetime import UTC, datetime
from pathlib import Path

from pydantic import Field

from app.ai.fidelity import metrics as fm
from app.ai.fidelity.benchmark import FAILURE_REASONS, RATING_DIMENSIONS, Pair, Rating, StrictModel

RATER_ID = re.compile(r"^[a-z0-9][a-z0-9_-]{0,31}$")
OPTIONAL_DIMENSIONS = ("logo", "print")  # N/A allowed in the tool; others are always rated
MATERIALS = ("cotton", "denim", "canvas", "leather", "fleece", "wool", "knit", "corduroy", "synthetic", "linen",
             "silk", "other")
CONSTRUCTION = ("pockets", "buttons", "zipper", "collar", "hood", "unusual_silhouette")
BENCHMARK_VERSION = "showpic-fidelity-benchmark-v1"


class RatingInput(StrictModel):
    """What the rating form submits. Everything else (time, rater) is added server-side."""

    pair_id: str = Field(pattern=r"^[0-9a-f]{16}$")
    colour: int = Field(ge=1, le=5)
    logo: int | None = Field(None, ge=1, le=5)
    print: int | None = Field(None, ge=1, le=5)
    material: int = Field(ge=1, le=5)
    construction: int = Field(ge=1, le=5)
    silhouette: int = Field(ge=1, le=5)
    overall_identity: int = Field(ge=1, le=5)
    realism: int = Field(ge=1, le=5)
    keep: bool = Field(strict=True)
    redo: bool = Field(strict=True)
    failure_reasons: list[str] = Field(default_factory=list)

    def to_rating(self, rater_id: str) -> Rating:
        return Rating(rater_id=rater_id, blinded=True, colour=self.colour, logo=self.logo, print=self.print,
                      material=self.material, construction=self.construction, silhouette=self.silhouette,
                      overall_identity=self.overall_identity, realism=self.realism, keep_intent=self.keep,
                      redo_intent=self.redo, failure_reasons=self.failure_reasons)


class TagInput(StrictModel):
    garment_ref: str = Field(pattern=r"^[0-9a-f]{16}$")
    material: str
    logo: bool = Field(strict=True)
    text: bool = Field(strict=True)
    print: bool = Field(strict=True)
    construction: list[str] = Field(default_factory=list)

    def model_post_init(self, _):
        if self.material not in MATERIALS or set(self.construction) - set(CONSTRUCTION):
            raise ValueError("unknown material or construction feature")


class PrefInput(StrictModel):
    item_id: str = Field(pattern=r"^[0-9a-f]{16}$")
    choice: str = Field(pattern=r"^(left|right|same)$")


def check_rater(rater_id: str) -> str:
    if not RATER_ID.match(rater_id or ""):
        raise ValueError("rater id must be 1-32 chars of a-z, 0-9, _ or -")
    return rater_id


# ---------------------------------------------------------------- storage
def read_jsonl(path: Path) -> list[dict]:
    if not path.is_file():
        return []
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


def append_jsonl(path: Path, row: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as stream:  # one write per line: concurrent raters use separate files
        stream.write(json.dumps(row, sort_keys=True) + "\n")


def now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


def latest_by(rows: list[dict], key: str) -> dict[str, dict]:
    out = {}
    for row in rows:  # file order = submission order
        out[row[key]] = row
    return out


def load_ratings(root: Path) -> dict[str, dict[str, Rating]]:
    """pair_id -> rater_id -> Rating (latest submission per rater)."""
    out: dict[str, dict[str, Rating]] = defaultdict(dict)
    for path in sorted((root / "ratings").glob("*.jsonl")):
        rater = check_rater(path.stem)
        for pair_id, row in latest_by(read_jsonl(path), "pair_id").items():
            out[pair_id][rater] = RatingInput.model_validate(
                {k: v for k, v in row.items() if k not in ("rater_id", "submitted_at")}).to_rating(rater)
    return out


def load_tags(root: Path) -> dict[str, dict]:
    """garment_ref -> consensus tags (majority per field across taggers; ties -> first tagger alphabetically)."""
    per = defaultdict(list)
    for path in sorted((root / "tags").glob("*.jsonl")):
        check_rater(path.stem)
        for ref, row in latest_by(read_jsonl(path), "garment_ref").items():
            per[ref].append(row)
    out = {}
    for ref, rows in per.items():
        def vote(field, rows=rows):
            return Counter(json.dumps(r[field], sort_keys=True) for r in rows).most_common(1)[0][0]

        out[ref] = {f: json.loads(vote(f)) for f in ("material", "logo", "text", "print", "construction")}
        out[ref]["taggers"] = len(rows)
    return out


# ---------------------------------------------------------------- consensus
def _median_floor(values: list[float]) -> int:
    return math.floor(statistics.median(values))


def is_conflict(ratings: list[Rating]) -> str | None:
    overall = [r.overall_identity for r in ratings]
    if len(ratings) >= 2 and max(overall) - min(overall) >= 3:
        return "overall_identity_range"
    if any(r.keep_intent for r in ratings) and any(r.redo_intent for r in ratings):
        return "keep_vs_redo"
    return None


def _label(values: list[int | None]) -> str:
    vals = [v for v in values if v is not None]
    if not vals:
        return "not_applicable"
    m = _median_floor(vals)
    return "pass" if m >= 4 else "fail" if m <= 2 else "uncertain"


def consensus(ratings: list[Rating], adjudication: dict | None = None) -> dict:
    overall = _median_floor([r.overall_identity for r in ratings])
    if adjudication is not None:
        acceptable, severity = bool(adjudication["acceptable"]), adjudication["severity"]
        failures = list(adjudication.get("failure_types") or [])
    else:
        acceptable = overall >= 4
        severity = "none" if acceptable else {3: "minor", 2: "major", 1: "critical"}[overall]
        counts = Counter(x for r in ratings for x in r.failure_reasons)
        failures = sorted({FAILURE_REASONS[x] for x, n in counts.items()
                           if FAILURE_REASONS[x] and n * 2 >= len(ratings)})
    labels = {
        "colour": _label([r.colour for r in ratings]),
        "category": "uncertain",  # not asked: honest unknown rather than an invented pass
        "logo": _label([r.logo for r in ratings]),
        "print": _label([r.print for r in ratings]),
        "text": "uncertain",
        "components": _label([r.construction for r in ratings]),
        "texture": _label([r.material for r in ratings]),
        "silhouette": _label([r.silhouette for r in ratings]),
    }
    return {"acceptable": acceptable, "severity": severity, "labels": labels,
            "failure_types": [] if acceptable else failures}


def agreement(ratings_by_pair: dict[str, dict[str, Rating]]) -> dict:
    """Krippendorff's alpha per dimension (interval) and for KEEP/REDO (nominal), plus coverage counts."""
    multi = {p: r for p, r in ratings_by_pair.items() if len(r) >= 2}
    out = {"pairs_rated": len(ratings_by_pair), "pairs_multi_rated": len(multi),
           "raters": len({rater for r in ratings_by_pair.values() for rater in r})}
    for dim in RATING_DIMENSIONS:
        units = [[getattr(x, dim) for x in r.values() if getattr(x, dim) is not None] for r in multi.values()]
        out[f"alpha_{dim}"] = fm.krippendorff_alpha(units, "interval")
    for intent in ("keep_intent", "redo_intent"):
        units = [[float(getattr(x, intent)) for x in r.values()] for r in multi.values()]
        out[f"alpha_{intent}"] = fm.krippendorff_alpha(units, "nominal")
    out["overall_within_1"] = (sum(max(x.overall_identity for x in r.values()) -
                                   min(x.overall_identity for x in r.values()) <= 1 for r in multi.values())
                               / len(multi)) if multi else None
    return out


# ---------------------------------------------------------------- manifest
def build(root: Path, *, min_raters: int = 1) -> dict:
    """Validated pairs (unsplit) + conflicts + agreement + composition. Raises on any lineage/integrity problem."""
    from app.ai.fidelity.collection import composition

    cands = {c["pair_id"]: c for c in read_jsonl(root / "candidates.jsonl")}
    if not cands:
        raise ValueError(f"no candidates.jsonl in {root}")
    ratings = load_ratings(root)
    unknown = set(ratings) - set(cands)
    if unknown:
        raise ValueError(f"ratings for unknown pairs: {sorted(unknown)[:5]}")
    tags = load_tags(root)
    adjudications = latest_by(read_jsonl(root / "adjudications.jsonl"), "pair_id")
    pairs, conflicts, under_rated = [], [], 0
    for pair_id, c in cands.items():
        rated = list(ratings.get(pair_id, {}).values())
        if len(rated) < max(1, min_raters):
            under_rated += bool(rated)
            continue
        reason = is_conflict(rated)
        adj = adjudications.get(pair_id)
        if reason and adj is None:
            conflicts.append({"pair_id": pair_id, "reason": reason,
                              "overall": sorted(r.overall_identity for r in rated)})
            continue
        decided = consensus(rated, adj)
        tag = tags.get(c["garment_ref"], {})
        attributes = sorted(set(c.get("tones", []))
                            | {k for k in ("logo", "text", "print") if tag.get(k)}
                            | set(tag.get("construction", []))
                            | ({"plain"} if tag and not any(tag.get(k) for k in ("logo", "text", "print")) else set()))
        reviewers = sorted({r.rater_id for r in rated} | ({adj["adjudicator_id"]} if adj else set()))
        row = {
            "benchmark_version": BENCHMARK_VERSION, "pair_id": pair_id, "garment_id": c["garment_ref"],
            "split": None, "source": c["source"], "generated": c["generated"], "category": c["category"],
            "preset_kind": c.get("preset_kind", "studio"), "sampling_group": c.get("sampling_group", "representative"),
            "consent": c["consent"], "adjudication": {"status": "final", "reviewer_ids": reviewers},
            **decided, "ratings": [r.model_dump() for r in rated], "material": tag.get("material"),
            "attributes": attributes, "lineage": c["lineage"],
        }
        pairs.append(Pair.model_validate(row))  # full schema validation per row
    comp_rows = [{**cands[p.pair_id], "material": p.material, "attributes": p.attributes} for p in pairs]
    return {
        "pairs": pairs, "conflicts": conflicts,
        "agreement": agreement(ratings),
        "summary": {"candidates": len(cands), "rated_pairs": len(ratings), "manifest_pairs": len(pairs),
                    "conflicts": len(conflicts), "below_min_raters": under_rated,
                    "single_rated": sum(len(p.ratings) == 1 for p in pairs),
                    "acceptable": sum(p.acceptable for p in pairs),
                    "unacceptable": sum(not p.acceptable for p in pairs)},
        "composition": composition(comp_rows),
    }


def write_manifest(result: dict, path: Path) -> None:
    if path.exists():
        raise FileExistsError(f"Refusing to overwrite {path}")
    with path.open("x", encoding="utf-8", newline="\n") as stream:
        for pair in result["pairs"]:
            stream.write(pair.model_dump_json() + "\n")


def preference_summary(root: Path) -> dict:
    """EXCLUSIVE before/after: share of decided votes preferring EXCLUSIVE, with a Wilson 95% interval."""
    items = {i["item_id"]: i for i in read_jsonl(root / "prefs_items.jsonl")}
    votes = Counter()
    raters = set()
    for path in sorted((root / "prefs").glob("*.jsonl")):
        rater = check_rater(path.stem)
        for row in latest_by(read_jsonl(path), "item_id").values():
            if row["item_id"] in items:
                votes[row["preferred"]] += 1
                raters.add(rater)
    decided = votes["exclusive"] + votes["raw"]
    p = votes["exclusive"] / decided if decided else None
    ci = None
    if decided:
        z = 1.96
        centre = (p + z * z / (2 * decided)) / (1 + z * z / decided)
        half = z * math.sqrt(p * (1 - p) / decided + z * z / (4 * decided**2)) / (1 + z * z / decided)
        ci = [round(max(0.0, centre - half), 3), round(min(1.0, centre + half), 3)]
    return {"items": len(items), "raters": len(raters), "votes": dict(votes),
            "exclusive_preferred_share": round(p, 3) if p is not None else None, "wilson95": ci}
