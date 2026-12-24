"""SHOWPIC_FIDELITY_BENCHMARK_V1 collection: inventory, candidate pairs with lineage, stratified selection.

A candidate pair is (garment clean image that was sent to the provider, one generation attempt's candidate image).
Every succeeded attempt with a stored candidate is eligible, not only the delivered one: QA retries that lost
(discarded) and images replaced by a redo are where the BAD generations are, and a benchmark of mostly successful
outputs cannot measure false accepts.

Privacy: only workspaces with ml_consent are eligible. Every id leaves as an opaque ref (HMAC-SHA256 with a private
salt), so a benchmark export never contains names, emails, prompts or raw UUIDs. Images are re-encoded PNG (no
metadata). Outcome / QA / provider stay in the private lineage and are never sent to raters.
"""

from __future__ import annotations

import hashlib
import hmac
import math
from collections import Counter, defaultdict
from dataclasses import dataclass, field

from sqlalchemy import inspect as sa_inspect
from sqlalchemy import select

from app.db.models import Apparel, GenerationAttempt, Output, OutputAttempt, Shoot, Workspace

REQUIRED_TABLES = ("garments", "shoots", "outputs", "generation_attempts", "output_attempts", "workspaces")
# Coverage the brief asks V1 to represent; categories map to ShowPic garment categories.
TARGET_CATEGORIES = ("jacket", "shirt", "tshirt", "top", "hoodie", "trousers", "jeans", "knitwear")
TARGET_MATERIALS = ("denim", "canvas", "leather", "fleece", "wool", "knit", "cotton", "corduroy")
TARGET_ATTRIBUTES = ("plain", "printed", "logo", "text", "light", "dark", "saturated", "subtle", "pockets",
                     "buttons", "zipper", "collar", "hood", "unusual_silhouette")
OUTCOME_PRIORITY = ("redone", "discarded_qa", "needs_review", "kept", "delivered")  # likely-bad first


def opaque(salt: str, kind: str, value) -> str:
    return hmac.new(salt.encode(), f"{kind}:{value}".encode(), hashlib.sha256).hexdigest()[:16]


def colour_tones(garment_json: dict) -> list[str]:
    """light / dark / saturated / subtle from the dominant source colour (garment analysis Lab)."""
    colours = (garment_json or {}).get("colours") or []
    if not colours:
        return []
    L, a, b = colours[0]["lab"]
    chroma = math.hypot(a, b)
    tones = []
    if L >= 75:
        tones.append("light")
    if L <= 30:
        tones.append("dark")
    if chroma >= 40:
        tones.append("saturated")
    elif chroma <= 15:
        tones.append("subtle")
    return tones


def missing_tables(db) -> list[str]:
    names = set(sa_inspect(db.get_bind()).get_table_names())
    return [t for t in REQUIRED_TABLES if t not in names]


# ---------------------------------------------------------------- inventory (aggregates only)
def inventory(db) -> dict:
    """What usable source/generated material exists. Counts only: safe to share."""
    missing = missing_tables(db)
    if missing:
        return {"usable": False, "error": f"schema too old for lineage: missing tables {missing}"}
    garments = list(db.scalars(select(Apparel)))
    consented = {w.id for w in db.scalars(select(Workspace).where(Workspace.ml_consent.is_(True)))}
    outputs = list(db.scalars(select(Output)))
    attempts = list(db.scalars(select(GenerationAttempt)))
    out_attempts = list(db.scalars(select(OutputAttempt)))
    tones, confirmed_material, confirmed_pattern, must_keep = Counter(), Counter(), Counter(), 0
    for g in garments:
        tones.update(colour_tones(g.Apparel_json))
        conf = (g.Apparel_json or {}).get("confirmed") or {}
        if conf.get("material"):
            confirmed_material[str(conf["material"]).lower()] += 1
        if conf.get("pattern"):
            confirmed_pattern[str(conf["pattern"]).lower()] += 1
        must_keep += bool(conf.get("must_keep"))
    qa = sorted(float(o.qa_score) for o in outputs if o.qa_score is not None)
    redo_reasons = Counter(a.redo_reason for a in out_attempts if a.redo_reason)  # per replaced image
    usable = [a for a in attempts if a.provider_status == "succeeded" and a.candidate_key and a.garment_id
              and a.workspace_id in consented]
    return {
        "usable": True,
        "workspaces": {"total": db.query(Workspace).count(), "ml_consent": len(consented)},
        "garments": {
            "total": len(garments),
            "by_status": dict(Counter(g.status for g in garments)),
            "by_category": dict(Counter(g.category for g in garments)),
            "colour_tones": dict(tones),
            "confirmed_material": dict(confirmed_material),
            "confirmed_pattern": dict(confirmed_pattern),
            "with_must_keep_details": must_keep,
            "in_consented_workspaces": sum(g.workspace_id in consented for g in garments),
        },
        "shoots": db.query(Shoot).count(),
        "outputs": {
            "total": len(outputs),
            "by_status": dict(Counter(o.status for o in outputs)),
            "kept": sum(o.kept_at is not None for o in outputs),
            "redone": sum(o.redo_count > 0 for o in outputs),
            "qa_score_quartiles": [qa[int(q * (len(qa) - 1))] for q in (0, 0.25, 0.5, 0.75, 1)] if qa else None,
        },
        "redo_reasons": dict(redo_reasons),
        "generation_attempts": {
            "total": len(attempts),
            "by_status": dict(Counter(a.provider_status for a in attempts)),
            "selected": sum(a.selected for a in attempts),
            "discarded": sum(a.discarded for a in attempts),
            "with_candidate_image": sum(bool(a.candidate_key) for a in attempts),
            "with_garment_lineage": sum(a.garment_id is not None for a in attempts),
            "by_provider_model": dict(Counter(f"{a.provider}/{a.provider_model}" for a in attempts)),
        },
        "eligible_pairs": len(usable),
        "eligible_garments": len({a.garment_id for a in usable}),
    }


# ---------------------------------------------------------------- candidates with lineage
@dataclass
class Candidate:
    attempt_id: object
    garment_id: object
    workspace_id: object
    shoot_id: object
    output_id: object
    attempt_number: int
    source_key: str
    candidate_key: str
    category: str
    tones: list[str]
    provider: str
    provider_model: str
    prompt_version: str | None
    source_versions: dict
    qa_version: str | None
    qa_score: float | None
    selected: bool
    outcome: str
    redo_reason: str | None
    extra: dict = field(default_factory=dict)


def candidates(db) -> list[Candidate]:
    """Every eligible attempt, with its outcome derived from the output and the redo history."""
    consented = {w.id for w in db.scalars(select(Workspace).where(Workspace.ml_consent.is_(True)))}
    garments = {g.id: g for g in db.scalars(select(Apparel))}
    outputs = {o.id: o for o in db.scalars(select(Output))}
    # output_attempts.timings.generation_attempt_id links a delivered/replaced image to its generation attempt
    replaced = {}
    for oa in db.scalars(select(OutputAttempt)):
        gid = (oa.timings or {}).get("generation_attempt_id")
        if gid:
            replaced[str(gid)] = oa
    out = []
    for a in db.scalars(select(GenerationAttempt).order_by(GenerationAttempt.started_at)):
        g = garments.get(a.garment_id)
        o = outputs.get(a.output_id)
        if (a.provider_status != "succeeded" or not a.candidate_key or g is None or o is None or not g.clean_key
                or a.workspace_id not in consented):
            continue
        oa = replaced.get(str(a.id))
        if not a.selected:
            outcome = "discarded_qa"
        elif oa is not None and oa.outcome == "replaced_by_redo":
            outcome = "redone"
        elif o.kept_at is not None and o.image_key == a.candidate_key:
            outcome = "kept"
        elif o.status == "needs_review":
            outcome = "needs_review"
        else:
            outcome = "delivered"
        qa = a.qa_result or {}
        out.append(Candidate(
            attempt_id=a.id, garment_id=g.id, workspace_id=a.workspace_id, shoot_id=a.shoot_id, output_id=o.id,
            attempt_number=a.attempt_number, source_key=g.clean_key, candidate_key=a.candidate_key,
            category=g.category, tones=colour_tones(g.Apparel_json), provider=a.provider,
            provider_model=a.provider_model, prompt_version=a.prompt_version,
            source_versions=a.input_artifact_versions or {}, qa_version=(o.qa_details or {}).get("qa_version"),
            qa_score=qa.get("score"), selected=a.selected, outcome=outcome,
            redo_reason=oa.redo_reason if oa is not None else None,
        ))
    return out


def select_pairs(
    cands: list[Candidate], *, salt: str, max_garments: int = 100, per_garment: int = 4
) -> list[Candidate]:
    """Deterministic stratified sample.

    Garments: round-robin over (category, first colour tone) strata so rare categories/tones are not crowded out;
    within a stratum, garments with any likely-bad attempt come first. Attempts per garment: round-robin over
    outcome groups in OUTCOME_PRIORITY order (redone, discarded, needs_review, kept, delivered), so each garment
    contributes its likely-bad AND likely-good generations. Ties break on an HMAC of the id (stable, unguessable)."""
    by_garment: dict = defaultdict(list)
    for c in cands:
        by_garment[c.garment_id].append(c)

    def has_bad(gid):
        return any(c.outcome in ("redone", "discarded_qa", "needs_review") for c in by_garment[gid])

    strata: dict = defaultdict(list)
    for gid, items in by_garment.items():
        strata[(items[0].category, (items[0].tones or ["mid"])[0])].append(gid)
    for key in strata:
        strata[key].sort(key=lambda gid: (not has_bad(gid), opaque(salt, "g", gid)))
    chosen, keys = [], sorted(strata)
    while len(chosen) < max_garments and any(strata[k] for k in keys):
        for k in keys:
            if strata[k] and len(chosen) < max_garments:
                chosen.append(strata[k].pop(0))

    picked = []
    for gid in chosen:
        groups = defaultdict(list)
        for c in sorted(by_garment[gid], key=lambda c: opaque(salt, "a", c.attempt_id)):
            groups[c.outcome].append(c)
        order = [o for o in OUTCOME_PRIORITY if groups[o]]
        taken = []
        while len(taken) < per_garment and any(groups[o] for o in order):
            for o in order:
                if groups[o] and len(taken) < per_garment:
                    taken.append(groups[o].pop(0))
        picked.extend(taken)
    return picked


def composition(rows: list[dict]) -> dict:
    """Coverage of the brief's required strata. rows: candidate dicts with category/tones/outcome and, after
    tagging, material/attributes. Missing strata are listed explicitly so a gap is visible, never silent."""
    cats = Counter(r["category"] for r in rows)
    tones = Counter(t for r in rows for t in r.get("tones", []))
    outcomes = Counter(r["outcome"] for r in rows)
    materials = Counter(r.get("material") for r in rows if r.get("material"))
    attrs = Counter(a for r in rows for a in r.get("attributes", []))
    attrs.update(tones)
    garments = len({r["garment_ref"] for r in rows})
    likely_bad = sum(outcomes[o] for o in ("redone", "discarded_qa", "needs_review"))
    return {
        "pairs": len(rows), "garments": garments, "by_category": dict(cats), "by_outcome": dict(outcomes),
        "likely_bad_share": round(likely_bad / len(rows), 3) if rows else None,
        "by_material": dict(materials), "by_attribute": dict(attrs),
        "missing_categories": [c for c in TARGET_CATEGORIES if not cats[c]],
        "missing_materials": [m for m in TARGET_MATERIALS if not materials[m]],
        "missing_attributes": [a for a in TARGET_ATTRIBUTES if not attrs[a]],
        "untagged_garments": len({r["garment_ref"] for r in rows if not r.get("material")}),
    }
