"""Export ShowPic Dataset v1 (SHOWPIC_DATASET_V1.md at the repo root) from the v_generation_record_v1 view
(--unit output, default) or the v_generation_attempt_v1 view (--unit attempt).

    python -m app.scripts.export_dataset --version 1.0.0 --since 2026-01-01 --until 2026-12-31 --out ./datasets \
        [--format parquet|jsonl] [--dedup off|exact|phash|semantic] [--stats-only | --dry-run] \
        [--unit output|attempt] [--include-generated-tool-inputs]

Writes datasets/showpic_v{VERSION}/ (attempts: showpic_v{VERSION}-attempts/) with records.parquet|records.jsonl,
manifest.json, bias_report.json and README.md, and refuses to touch an existing version directory. No image bytes
and no storage keys are exported: an image is referenced by output_id (and attempt_id), which resolve to the stored
image only inside ShowPic. Requires DATASET_EXPORT_SALT.
"""

import argparse
import hashlib
import json
import logging
import os
import re
import shutil
import stat
import subprocess
import sys
import uuid
from collections import Counter, defaultdict
from dataclasses import dataclass
from datetime import UTC, date, datetime, time, timedelta
from decimal import Decimal
from pathlib import Path

from sqlalchemy import text
from sqlalchemy.orm import Session

from app.core.config import get_dataset_settings
from app.db.session import sync_session

log = logging.getLogger("export_dataset")

SCHEMA_VERSION = "v1"
VIEW = "v_generation_record_v1"
DOC = "SHOWPIC_DATASET_V1.md"
PHASH_MAX_BITS = 8  # near-duplicate: Hamming distance <= 8 of 64 bits
SEMANTIC_MIN_COSINE = 0.97  # near-duplicate: cosine similarity > 0.97 of the output signatures
SEMANTIC_K = 32  # nearest neighbours checked per record (pgvector HNSW)
SPLIT_BOUNDS = (("train", 70), ("val", 85), ("test", 100))  # bucket < bound, bucket = md5(group + salt) % 100
DEDUP_TIERS = {"off": (), "exact": ("exact",), "phash": ("exact", "phash"), "semantic": ("exact", "phash", "semantic")}

# Every exported column, in file order, with its storage kind (drives the SELECT, parquet schema and null counts).
COLUMNS: list[tuple[str, str]] = [
    ("output_id", "uuid"),
    ("shoot_id", "uuid"),
    ("garment_id", "uuid"),
    ("brand_model_id", "uuid"),
    ("preset_id", "uuid"),
    ("workspace_hash", "str"),
    ("created_at", "ts"),
    ("position", "int"),
    ("tool", "str"),
    ("tool_params", "json"),
    ("root_shoot_id", "uuid"),
    ("root_garment_id", "uuid"),
    ("garment_category", "str"),
    ("garment_attributes", "json"),
    ("garment_confirmed", "bool"),
    ("garment_input_quality", "json"),
    ("model_attributes", "json"),
    ("model_is_house", "bool"),
    ("model_ref_mode", "str"),
    ("model_consent_confirmed", "bool"),
    ("preset_slug", "str"),
    ("preset_kind", "str"),
    ("preset_version", "int"),
    ("preset_snapshot", "json"),
    ("look", "json"),
    ("resolved_look", "json"),
    ("look_source", "str"),
    ("reference_roles", "str_list"),
    ("reference_count", "int"),
    ("prompt_mode", "str"),
    ("prompt_text", "str"),
    ("has_custom_prompt", "bool"),
    ("seed", "bigint"),
    ("provider", "str"),
    ("model_name", "str"),
    ("generation_meta", "json"),
    ("output_status", "str"),
    ("qa_score", "float"),
    ("qa_details", "json"),
    ("redo_count", "int"),
    ("redo_reasons", "json"),
    ("kept_at", "ts"),
    ("label", "str"),
    ("cost_usd", "float"),
    ("shoot_cost_usd", "float"),
    ("shoot_latency_ms_p50", "float"),
    ("provider_call_count", "bigint"),
    ("shoot_attempts", "int"),
    ("image_sha256", "str"),
    ("image_phash", "bigint"),
    ("signature", "float_list"),
    ("split", "str"),
]
VIEW_COLUMNS = [name for name, _ in COLUMNS if name != "split"]

# --unit attempt: one record per stored image of an output slot, including those a redo replaced
ATTEMPT_COLUMNS: list[tuple[str, str]] = [
    ("attempt_id", "uuid"),
    ("attempt_no", "int"),
    ("outcome", "str"),
    *[c for c in COLUMNS[: COLUMNS.index(("prompt_text", "str")) + 1]],
    ("prompt_version", "str"),
    ("has_custom_prompt", "bool"),
    ("seed", "bigint"),
    ("provider", "str"),
    ("model_name", "str"),
    ("output_status", "str"),
    ("qa_score", "float"),
    ("qa_details", "json"),
    ("redo_reason", "str"),
    ("kept_at", "ts"),
    ("label", "str"),
    ("cost_usd", "float"),
    ("timings", "json"),
    ("shoot_cost_usd", "float"),
    ("shoot_latency_ms_p50", "float"),
    ("provider_call_count", "bigint"),
    ("shoot_attempts", "int"),
    ("image_sha256", "str"),
    ("image_phash", "bigint"),
    ("split", "str"),
]


# --unit correction: one record per corrected regeneration (before, feedback, after, was it better)
CORRECTION_COLUMNS: list[tuple[str, str]] = [
    ("correction_id", "uuid"),
    *[(n, "uuid") for n in ("output_id", "shoot_id", "garment_id", "root_shoot_id", "root_garment_id")],
    ("workspace_hash", "str"),
    ("created_at", "ts"),
    *[(n, "str") for n in ("tool", "preset_slug", "prompt_mode", "garment_category", "reference_id")],
    ("before_attempt_id", "uuid"),
    ("after_attempt_id", "uuid"),
    ("before_image_sha256", "str"),
    ("image_sha256", "str"),
    ("image_phash", "bigint"),
    *[(n, "str") for n in ("before_prompt", "after_prompt", "provider", "model_name")],
    ("signals", "json"),
    ("feedback_text", "str"),
    ("issues", "json"),
    ("checks", "json"),
    ("customer_answer", "str"),
    ("preferred", "str"),
    ("verified_improvement", "bool"),
    ("label", "str"),
    ("split", "str"),
]


@dataclass(frozen=True)
class Unit:
    name: str
    view: str
    id_col: str
    columns: list[tuple[str, str]]
    dir_suffix: str
    dedup_modes: tuple[str, ...]

    @property
    def view_columns(self) -> list[str]:
        return [n for n, _ in self.columns if n != "split"]


UNITS = {
    "output": Unit("output", VIEW, "output_id", COLUMNS, "", tuple(DEDUP_TIERS)),
    # attempts carry no signature (only the current image has one), so no semantic tier
    "attempt": Unit(
        "attempt", "v_generation_attempt_v1", "attempt_id", ATTEMPT_COLUMNS, "-attempts", ("off", "exact", "phash")
    ),  # fmt: skip
    # Needs the separate training consent. Two versions of one image are meant to look alike: no near-duplicate tier
    "correction": Unit(
        "correction", "v_correction_pair_v1", "correction_id", CORRECTION_COLUMNS, "-corrections", ("off", "exact")
    ),  # fmt: skip
}

_UUID_RE = re.compile(r"[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}")
_STORAGE_KEY_RE = re.compile(r"\bws/[^/\s\"]+/")


class ExportError(RuntimeError):
    pass


# ---------------------------------------------------------------- query
def set_salt(db: Session, salt: str) -> None:
    """The view hashes workspace ids with this transaction-local setting; selecting without it is an error."""
    db.execute(text("SELECT set_config('showpic.dataset_salt', :salt, true)"), {"salt": salt})


def _window(since: date, until: date) -> dict:
    start = datetime.combine(since, time.min, tzinfo=UTC)
    end = datetime.combine(until + timedelta(days=1), time.min, tzinfo=UTC)  # --until is inclusive
    return {"start": start, "end": end}


def fetch_records(
    db: Session,
    since: date,
    until: date,
    salt: str,
    output_ids: list[uuid.UUID] | None = None,
    *,
    unit: str = "output",
    include_tools: bool = True,
) -> list[dict]:
    """Records in the window, oldest first (dedup keeps the earliest of each group). include_tools=False keeps
    photoshoot rows only (the export default; the views already hold no tool run on an uploaded photo)."""
    u = UNITS[unit]
    set_salt(db, salt)
    cols = ", ".join("signature::real[] AS signature" if c == "signature" else c for c in u.view_columns)
    sql = f"SELECT {cols} FROM {u.view} WHERE created_at >= :start AND created_at < :end"
    params = _window(since, until)
    if not include_tools:
        sql += " AND tool = 'photoshoot'"
    if output_ids is not None:
        sql += " AND output_id = ANY(:ids)"
        params["ids"] = list(output_ids)
    rows = db.execute(text(sql + f" ORDER BY created_at, {u.id_col}"), params).mappings().all()
    return [_normalise(dict(r), u.columns) for r in rows]


def count_privacy_excluded(db: Session, since: date, until: date, unit: str = "output") -> dict:
    """Records that pass every other filter of the view but are dropped by its privacy gates (same rules,
    inverted): the consent gates, and tool runs whose input is not a ShowPic-generated, consented image."""
    if unit == "correction":
        row = db.execute(
            text("""
            SELECT count(*) FILTER (WHERE NOT w.ml_consent) AS ml,
                   count(*) FILTER (WHERE w.ml_consent AND (t.granted_at IS NULL OR t.granted_at < w.ml_consent_at)) AS tr
            FROM correction_outcomes c
            JOIN workspaces w ON w.id = c.workspace_id
            LEFT JOIN training_consents t ON t.workspace_id = c.workspace_id
            WHERE c.created_at >= :start AND c.created_at < :end
            """),
            _window(since, until),
        ).one()
        return {"ml_consent_gate": row.ml, "training_consent_gate": row.tr, "total": row.ml + row.tr}
    attempts = "JOIN output_attempts a ON a.output_id = o.id AND a.image_key IS NOT NULL" if unit == "attempt" else ""
    created = "a.created_at" if unit == "attempt" else "o.created_at"
    row = db.execute(
        text(f"""
        WITH base AS (
            SELECT s.tool,
                   NOT w.ml_consent AS ml_blocked,
                   (s.model_ref_mode = 'same_person' AND COALESCE(bm.consent_confirmed, false) = false)
                   OR (s.brand_model_id IS NOT NULL AND bm.is_house = false AND bm.consent_confirmed = false)
                       AS consent_blocked,
                   CASE WHEN s.tool <> 'photoshoot' THEN showpic_lineage_root(s.id) IS NULL ELSE false END
                       AS tool_blocked
            FROM outputs o
            {attempts}
            JOIN shoots s ON s.id = o.shoot_id
            JOIN presets p ON p.id = s.preset_id
            JOIN workspaces w ON w.id = o.workspace_id
            LEFT JOIN brand_models bm ON bm.id = s.brand_model_id
            WHERE s.status = 'done' AND o.status IN ('ready', 'needs_review', 'failed') AND o.image_key IS NOT NULL
              AND {created} >= :start AND {created} < :end
        )
        SELECT count(*) FILTER (WHERE ml_blocked)                                        AS ml_consent_gate,
               count(*) FILTER (WHERE NOT ml_blocked AND consent_blocked)                AS consent_gate,
               count(*) FILTER (WHERE NOT ml_blocked AND NOT consent_blocked AND tool_blocked) AS tool_gate
        FROM base
        """),
        _window(since, until),
    ).one()
    return {
        "ml_consent_gate": row.ml_consent_gate,  # workspace did not opt in (counted first; each row counted once)
        "consent_gate": row.consent_gate,
        "tool_gate": row.tool_gate,
        "total": row.ml_consent_gate + row.consent_gate + row.tool_gate,
    }


def finalized_shoot_ids(db: Session, shoot_ids: set[str]) -> set[str]:
    """Shoots whose keep/redo decisions are final (finalized_at set: by the brand, or auto-finalised later)."""
    if not shoot_ids:
        return set()
    q = text("SELECT id::text FROM shoots WHERE finalized_at IS NOT NULL AND id = ANY(CAST(:ids AS uuid[]))")
    return set(db.scalars(q, {"ids": sorted(shoot_ids)}))


def _workspace_ids(db: Session) -> set[str]:
    """Every raw workspace id, only to prove none of them appears in the export. Never written anywhere."""
    return {w.lower() for w in db.scalars(text("SELECT id::text FROM workspaces"))}


def drop_conflicting_tool_rows(rows: list[dict]) -> tuple[list[dict], int]:
    """A tool run given a different garment than the one its source image shows would belong to two split groups;
    such rows are dropped (and counted) rather than risk leakage."""

    def conflicting(r: dict) -> bool:
        return bool(r["garment_id"] and r["root_garment_id"] and r["garment_id"] != r["root_garment_id"])

    kept = [r for r in rows if not conflicting(r)]
    return kept, len(rows) - len(kept)


_SOURCE_PROOF_FIELDS = frozenset({'verification', 'garment_verification', 'source_keys', 'clean_key',
                                'back_source_key', 'uploaded_by', 'retired_source_hashes'})


def _without_source_proofs(value):
    """Proofs bind operational uploads, not training features. Keep the final raw-ID/key guard strict."""
    if isinstance(value, dict):
        return {key: _without_source_proofs(item) for key, item in value.items() if key not in _SOURCE_PROOF_FIELDS}
    if isinstance(value, list):
        return [_without_source_proofs(item) for item in value]
    return value


def _normalise(row: dict, columns: list[tuple[str, str]] = COLUMNS) -> dict:
    for name, kind in columns:
        v = row.get(name)
        if v is None:
            continue
        if kind == "uuid":
            row[name] = str(v)
        elif isinstance(v, Decimal):  # numerics stay NULL when NULL; never coerced to 0
            row[name] = float(v)
        elif kind == "float_list":
            row[name] = [float(x) for x in v]
        elif kind == 'json':
            row[name] = _without_source_proofs(v)
    return row


# ---------------------------------------------------------------- dedup
_BLOCKS = (8, 7, 7, 7, 7, 7, 7, 7, 7)  # 9 disjoint blocks of the 64 bits: within 8 bits => one block is identical


def _phash_blocks(h: int):
    u, shift = h & 0xFFFFFFFFFFFFFFFF, 0
    for i, width in enumerate(_BLOCKS):
        yield i, (u >> shift) & ((1 << width) - 1)
        shift += width


def dedup(rows: list[dict], mode: str, db: Session | None = None, id_col: str = "output_id") -> tuple[list[dict], dict]:
    """Greedy in created_at order: a record is dropped when it duplicates one already kept, so each group keeps its
    earliest record. Records without the hash a tier needs are never dropped by that tier (counted in the stats)."""
    tiers = DEDUP_TIERS[mode]
    rows = sorted(rows, key=lambda r: (r["created_at"], r[id_col]))
    stats = {
        "mode": mode,
        "tiers": list(tiers),
        "scope": {"exact": "all rows", "phash": "within one garment (split group)", "semantic": "all rows"},
        "input_rows": len(rows),
        "dropped": {},
        "unhashed": {},
    }

    if "exact" in tiers:
        seen: set[str] = set()
        kept = []
        for r in rows:
            sha = r["image_sha256"]
            if sha is not None and sha in seen:
                continue
            if sha is not None:
                seen.add(sha)
            kept.append(r)
        stats["dropped"]["exact"] = len(rows) - len(kept)
        stats["unhashed"]["exact"] = sum(r["image_sha256"] is None for r in rows)
        rows = kept

    if "phash" in tiers:
        # Near-duplicates only count within one garment (the split group): two different garments shot in the same
        # pose and scene can be a few bits apart and are not duplicates. Exact SHA-256 dedup above stays global.
        index: dict[tuple[str, tuple[int, int]], list[int]] = defaultdict(list)
        kept = []
        for r in rows:
            h, group = r["image_phash"], group_key(r)
            if h is not None:
                candidates = {k for blk in _phash_blocks(h) for k in index[(group, blk)]}
                if any(((h ^ k) & 0xFFFFFFFFFFFFFFFF).bit_count() <= PHASH_MAX_BITS for k in candidates):
                    continue
                for blk in _phash_blocks(h):
                    index[(group, blk)].append(h)
            kept.append(r)
        stats["dropped"]["phash"] = len(rows) - len(kept)
        stats["unhashed"]["phash"] = sum(r["image_phash"] is None for r in rows)
        rows = kept

    if "semantic" in tiers:
        if db is None:
            raise ExportError("semantic dedup needs a database session")
        if id_col != "output_id":
            raise ExportError("semantic dedup works on output records only (attempts have no signature)")
        kept_ids: set[str] = set()
        kept = []
        q = text("""
            SELECT id::text AS id, signature <=> CAST(:sig AS vector) AS distance
            FROM outputs WHERE signature IS NOT NULL AND id <> :id
            ORDER BY signature <=> CAST(:sig AS vector) LIMIT :k
        """)
        for r in rows:
            sig = r["signature"]
            if sig is not None and any(x != 0 for x in sig):
                vec = "[" + ",".join(repr(x) for x in sig) + "]"
                near = db.execute(q, {"sig": vec, "id": r["output_id"], "k": SEMANTIC_K}).all()
                if any(n.id in kept_ids and n.distance < 1 - SEMANTIC_MIN_COSINE for n in near):
                    continue
            kept_ids.add(r["output_id"])
            kept.append(r)
        stats["dropped"]["semantic"] = len(rows) - len(kept)
        stats["unhashed"]["semantic"] = sum(r["signature"] is None for r in rows)
        rows = kept

    stats["output_rows"] = len(rows)
    return rows, stats


# ---------------------------------------------------------------- splits
def group_key(row: dict) -> str:
    """COALESCE(garment_id, 'nogarment:' || shoot_id), taken at the root photoshoot of the image's lineage: for a
    photoshoot row the root is its own shoot (so this is exactly that rule); a tool run's image stays with the
    garment and shoot it was derived from."""
    garment = row.get("root_garment_id") or row["garment_id"]
    return garment if garment else f"nogarment:{row.get('root_shoot_id') or row['shoot_id']}"


def split_for(key: str, salt: str) -> str:
    bucket = int(hashlib.md5((key + salt).encode()).hexdigest()[:8], 16) % 100
    return next(name for name, bound in SPLIT_BOUNDS if bucket < bound)


def assign_splits(rows: list[dict], salt: str) -> None:
    for r in rows:
        r["split"] = split_for(group_key(r), salt)


def check_split_integrity(rows: list[dict]) -> None:
    """Every garment, shoot and lineage root lies in exactly one split. Raises ExportError otherwise."""
    for col in ("garment_id", "shoot_id", "root_garment_id", "root_shoot_id"):
        splits: dict[str, set[str]] = defaultdict(set)
        for r in rows:
            if r.get(col) is not None:
                splits[r[col]].add(r["split"])
        leaked = [k for k, s in splits.items() if len(s) > 1]
        if leaked:
            raise ExportError(f"split leakage: {len(leaked)} {col} value(s) span several splits, e.g. {leaked[0]}")


# ---------------------------------------------------------------- privacy guard
def check_no_raw_ids(rows: list[dict], workspace_ids: set[str], id_col: str = "output_id") -> None:
    """Fail the export if any value holds a storage key or a raw workspace id (belt and braces over the view)."""
    for r in rows:
        blob = json.dumps(r, default=str)
        if _STORAGE_KEY_RE.search(blob):
            raise ExportError(f"record {r[id_col]} contains a storage key; refusing to export")
        if any(u.lower() in workspace_ids for u in _UUID_RE.findall(blob)):
            raise ExportError(f"record {r[id_col]} contains a raw workspace id; refusing to export")


# ---------------------------------------------------------------- stats + manifest
def _dist(rows: list[dict], key) -> dict:
    c = Counter(key(r) for r in rows)
    return {str(k): v for k, v in sorted(c.items(), key=lambda kv: (-kv[1], str(kv[0])))}


def build_stats(rows: list[dict], dedup_stats: dict, privacy: dict, columns: list[tuple[str, str]] = COLUMNS) -> dict:
    ws = Counter(r["workspace_hash"] for r in rows)
    return {
        "row_count": len(rows),
        "dedup": dedup_stats,
        "split_sizes": {name: sum(r["split"] == name for r in rows) for name, _ in SPLIT_BOUNDS},
        "label_distribution": _dist(rows, lambda r: r["label"]),
        "category_distribution": _dist(rows, lambda r: r["garment_category"]),
        "provider_model_distribution": _dist(rows, lambda r: f"{r['provider']}/{r['model_name']}"),
        "preset_distribution": _dist(rows, lambda r: r["preset_slug"]),
        "tool_distribution": _dist(rows, lambda r: r["tool"]),
        "privacy_gate_excluded_rows": privacy,
        "workspaces": {
            "count": len(ws),
            "largest_share": round(max(ws.values()) / len(rows), 4) if rows else None,
        },
        "null_counts": {name: sum(r.get(name) is None for r in rows) for name, _ in columns},
    }


# ---------------------------------------------------------------- bias report
BIAS_FLAG_SHARE = 0.05  # a category below 5 % of its rows is flagged as under-represented


def _look(key: str):
    """The look used for the image (resolved_look: generation_meta.resolved_look, else the shoot's look)."""
    return lambda r: (r.get("resolved_look") or r.get("look") or {}).get(key)


def _model_source(r: dict) -> str:
    if r.get("brand_model_id") is None:
        return "generated"  # no brand/house model: a new face from the look options
    return "house" if r.get("model_is_house") else "brand"


BIAS_DIMENSIONS = {
    "label": lambda r: r["label"],
    "garment_category": lambda r: r["garment_category"],
    "preset": lambda r: r["preset_slug"],
    "tool": lambda r: r["tool"],
    "prompt_mode": lambda r: r["prompt_mode"],
    "region": _look("region"),
    "skin_tone": _look("skin_tone"),
    "gender": _look("gender"),
    "body_type": _look("body_type"),
    "model_source": _model_source,
    "look_source": lambda r: r.get("look_source"),
    "provider_model": lambda r: f"{r['provider']}/{r['model_name']}",
}


def _shares(rows: list[dict], key) -> tuple[dict, list[str]]:
    counts = Counter("(none)" if key(r) is None else str(key(r)) for r in rows)
    total = len(rows)
    table = {
        k: {"count": v, "pct": round(100 * v / total, 2)}
        for k, v in sorted(counts.items(), key=lambda kv: (-kv[1], kv[0]))
    }
    flagged = [k for k, v in counts.items() if v / total < BIAS_FLAG_SHARE] if total else []
    return table, sorted(flagged, key=lambda k: (counts[k], k))


def build_bias_report(rows: list[dict], manifest: dict) -> dict:
    """Counts and percentages per dimension, overall and per split; categories under 5 % are flagged.

    Region, skin tone, gender and body type come from resolved_look (the look recorded per image, else the shoot's
    look; look_source says which): what was asked for, not attributes read from the generated person."""
    splits = {name: [r for r in rows if r["split"] == name] for name, _ in SPLIT_BOUNDS}
    dims = {}
    for dim, key in BIAS_DIMENSIONS.items():
        overall, flagged = _shares(rows, key)
        per_split = {name: _shares(part, key) for name, part in splits.items()}
        dims[dim] = {
            "overall": overall,
            "by_split": {name: t for name, (t, _) in per_split.items()},
            "under_5pct": {"overall": flagged, **{name: f for name, (_, f) in per_split.items()}},
        }
    return {
        "dataset_version": manifest["dataset_version"],
        "unit": manifest["unit"],
        "created_at": manifest["created_at"],
        "row_count": len(rows),
        "split_sizes": {name: len(part) for name, part in splits.items()},
        "flag_threshold_pct": BIAS_FLAG_SHARE * 100,
        "look_source_rows": {
            "image": sum(r.get("look_source") == "image" for r in rows),
            "shoot_fallback": sum(r.get("look_source") != "image" for r in rows),
        },
        "notes": [
            "Percentages are of the rows in that scope (overall or one split); '(none)' is a missing value.",
            "region/skin_tone/gender/body_type come from resolved_look: the look recorded for the image after "
            "vary_model ('image' in look_source), or, for rows generated before it was recorded, the look chosen "
            "for the shoot ('shoot'; see look_source_rows). They are what the prompt asked for, not attributes "
            "inferred from images. 'any' = left open, 'brand_model' = a brand model's photos set the person, "
            "'no_model' = flat lay. Shoot-level rows of brand-model shoots show the look whatever the model is.",
            "model_source: generated = no brand model, house = curated house model, brand = the brand's own model.",
            "Workspace skew is in manifest.json (workspaces.largest_share).",
        ],
        "dimensions": dims,
    }


def _git_sha() -> str | None:
    try:
        repo = Path(__file__).resolve().parents[3]
        return subprocess.check_output(
            ["git", "rev-parse", "HEAD"], cwd=repo, text=True, stderr=subprocess.DEVNULL
        ).strip()
    except (OSError, subprocess.CalledProcessError):
        sha = os.environ.get("GIT_SHA")
        if not sha:
            log.warning("git sha unavailable (no git checkout and no GIT_SHA); manifest records null")
        return sha or None


def _alembic_revision(db: Session) -> str | None:
    return db.scalar(text("SELECT version_num FROM alembic_version"))


# ---------------------------------------------------------------- writing
def version_dir(out: Path, version: str, unit: str = "output") -> Path:
    return out / f"showpic_v{version}{UNITS[unit].dir_suffix}"


def refuse_existing(target: Path) -> None:
    if target.exists():
        raise ExportError(
            f"{target} already exists. Dataset versions are immutable: bump --version (minor for additive columns, "
            f"major for label/filter/split changes) instead of overwriting."
        )


def _jsonable(v):
    if isinstance(v, datetime):
        return v.isoformat()
    raise TypeError(f"not JSON serialisable: {type(v)}")


def write_jsonl(path: Path, rows: list[dict], columns: list[tuple[str, str]] = COLUMNS) -> None:
    names = [n for n, _ in columns]
    with path.open("w", encoding="utf-8") as f:
        for r in rows:
            f.write(json.dumps({n: r.get(n) for n in names}, default=_jsonable, ensure_ascii=False) + "\n")


def write_parquet(path: Path, rows: list[dict], columns: list[tuple[str, str]] = COLUMNS) -> None:
    try:
        import pyarrow as pa
        import pyarrow.parquet as pq
    except ImportError as exc:
        raise ExportError("--format parquet needs pyarrow (requirements.txt); or use --format jsonl") from exc
    types = {
        "uuid": pa.string(),
        "str": pa.string(),
        "json": pa.string(),  # JSON text: JSONB documents have no fixed struct
        "ts": pa.timestamp("us", tz="UTC"),
        "int": pa.int32(),
        "bigint": pa.int64(),
        "bool": pa.bool_(),
        "float": pa.float64(),
        "str_list": pa.list_(pa.string()),
        "float_list": pa.list_(pa.float32()),
    }
    schema = pa.schema([pa.field(n, types[k], nullable=True) for n, k in columns], metadata={"schema_version": "v1"})
    data = {
        n: [
            (json.dumps(r.get(n), ensure_ascii=False) if k == "json" and r.get(n) is not None else r.get(n))
            for r in rows
        ]
        for n, k in columns
    }
    pq.write_table(pa.Table.from_pydict(data, schema=schema), path, compression="zstd")


README = """# ShowPic Dataset v{version}{suffix}

One record per {what} (schema {schema}), derived from the {view} view of the ShowPic
production database on {created}: the columns, label definition, consent policy, deduplication, garment-grouped
train/val/test splits, known biases and versioning rules are documented in `{doc}` at the root of the fashion-studio
repository, the exact export arguments, counts and null rates of this version are in `manifest.json`, and the
distributions per split with under-represented categories flagged are in `bias_report.json`; the export
holds no image bytes, no storage keys and no raw workspace ids, and images are referenced by `output_id` only.
"""


def _make_read_only(directory: Path) -> None:
    for p in directory.iterdir():
        p.chmod(stat.S_IRUSR | stat.S_IRGRP | stat.S_IROTH)


# ---------------------------------------------------------------- main
def run_export(args: argparse.Namespace) -> dict:
    unit = UNITS[args.unit]
    target = version_dir(Path(args.out), args.version, unit.name)
    if not args.stats_only:
        refuse_existing(target)  # before any query: a wasted export is worse than an early error
    salt = get_dataset_settings().dataset_export_salt
    created = datetime.now(UTC)
    include_tools = args.include_generated_tool_inputs

    with sync_session() as db:
        rows = fetch_records(db, args.since, args.until, salt, unit=unit.name)
        privacy = count_privacy_excluded(db, args.since, args.until, unit.name)
        tool_rows = sum(r["tool"] != "photoshoot" for r in rows)
        if not include_tools:  # generated-input tool runs are opt-in
            rows = [r for r in rows if r["tool"] == "photoshoot"]
        rows, conflicting = drop_conflicting_tool_rows(rows)
        finalized = finalized_shoot_ids(db, {r["shoot_id"] for r in rows})
        not_finalized = sum(r["shoot_id"] not in finalized for r in rows)
        if args.finalized_only:  # keep/redo labels are complete only once the shoot is finalised
            rows = [r for r in rows if r["shoot_id"] in finalized]
        privacy["generated_tool_rows_not_requested"] = 0 if include_tools else tool_rows
        privacy["tool_rows_dropped_conflicting_garment"] = conflicting
        ws_ids = _workspace_ids(db)
        rows, dedup_stats = dedup(rows, args.dedup, db, unit.id_col)
        revision = _alembic_revision(db)
    assign_splits(rows, salt)
    check_split_integrity(rows)
    check_no_raw_ids(rows, ws_ids, unit.id_col)

    manifest = {
        "dataset_version": args.version,
        "schema_version": SCHEMA_VERSION,
        "unit": unit.name,
        "created_at": created.isoformat(),
        "git_sha": _git_sha(),
        "alembic_revision": revision,
        "source_view": unit.view,
        "include_generated_tool_inputs": include_tools,
        "notes": list(args.note or []),
        "finalized_only": args.finalized_only,
        "rows_from_unfinalized_shoots": not_finalized,  # before --finalized-only; their labels may still change
        "window": {"since": args.since.isoformat(), "until": args.until.isoformat(), "inclusive": True},
        "args": {k: (v.isoformat() if isinstance(v, date) else v) for k, v in vars(args).items()},
        "thresholds": {
            "phash_max_hamming_bits": PHASH_MAX_BITS,
            "semantic_min_cosine": SEMANTIC_MIN_COSINE,
            "semantic_k": SEMANTIC_K,
        },
        "split_function": "md5(COALESCE(garment_id, 'nogarment:' || shoot_id) || salt)[:8] as hex int % 100, "
        "garment and shoot taken at the lineage root (a photoshoot row is its own root); "
        "<70 train, <85 val, else test",
        **build_stats(rows, dedup_stats, privacy, unit.columns),
    }
    bias = build_bias_report(rows, manifest)
    if args.stats_only:  # --dry-run
        print(json.dumps({**manifest, "bias_report": bias}, indent=2, default=str))
        return manifest

    tmp = target.parent / f".{target.name}.tmp-{os.getpid()}"
    tmp.mkdir(parents=True)
    try:
        records = tmp / f"records.{args.format}"
        (write_parquet if args.format == "parquet" else write_jsonl)(records, rows, unit.columns)
        (tmp / "manifest.json").write_text(json.dumps(manifest, indent=2, default=str) + "\n", encoding="utf-8")
        (tmp / "bias_report.json").write_text(json.dumps(bias, indent=2, default=str) + "\n", encoding="utf-8")
        what = {
            "output": "generated image",
            "attempt": "generation attempt (incl. images replaced by a redo)",
            "correction": "corrected regeneration: the version before, the feedback, the version after and the answer",
        }[unit.name]
        (tmp / "README.md").write_text(
            README.format(
                version=args.version,
                suffix=unit.dir_suffix,
                what=what,
                view=unit.view,
                schema=SCHEMA_VERSION,
                created=created.date(),
                doc=DOC,
            ),  # fmt: skip
            encoding="utf-8",
        )
        _make_read_only(tmp)
        refuse_existing(target)  # another export may have claimed the version meanwhile
        tmp.rename(target)
    except BaseException:
        shutil.rmtree(tmp, onexc=lambda f, p, e: (os.chmod(p, stat.S_IWRITE), f(p)))  # files are read-only
        raise
    log.info("wrote %s: %d records, splits %s", target, len(rows), manifest["split_sizes"])
    return manifest


def _version(v: str) -> str:
    if not re.fullmatch(r"\d+\.\d+\.\d+", v):
        raise argparse.ArgumentTypeError("use MAJOR.MINOR.PATCH, e.g. 1.0.0")
    return v


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    p = argparse.ArgumentParser(description="Export ShowPic Dataset v1 (see SHOWPIC_DATASET_V1.md).")
    p.add_argument("--version", required=True, type=_version, help="dataset version, MAJOR.MINOR.PATCH")
    p.add_argument("--since", required=True, type=date.fromisoformat, help="first day (UTC, inclusive)")
    p.add_argument("--until", required=True, type=date.fromisoformat, help="last day (UTC, inclusive)")
    p.add_argument("--out", default="./datasets", help="parent directory of showpic_v{VERSION}/")
    p.add_argument("--format", choices=("parquet", "jsonl"), default="parquet")
    p.add_argument("--dedup", choices=tuple(DEDUP_TIERS), default="phash", help="tiers are cumulative (default phash)")
    p.add_argument(
        "--stats-only",
        "--dry-run",
        dest="stats_only",
        action="store_true",
        help="print the manifest and bias report, write nothing",
    )
    p.add_argument(
        "--unit",
        choices=tuple(UNITS),
        default="output",
        help="output: one record per output slot (default); attempt: one per stored image, incl. redo-replaced ones; "
        "correction: one per corrected regeneration (use --dedup exact or off)",
    )
    p.add_argument(
        "--include-generated-tool-inputs",
        action="store_true",
        help="also export tool runs (change pose, enhance, ...) whose input is a ShowPic-generated, consented image; "
        "tool runs on uploaded photos are never exported",
    )
    p.add_argument(
        "--finalized-only",
        action="store_true",
        help="only records of finalised shoots, whose keep/redo labels are complete (default off)",
    )
    p.add_argument(
        "--note",
        action="append",
        help="a note for manifest.json (repeatable), e.g. 'pilot dataset, pipeline validation only, not for training'",
    )
    args = p.parse_args(argv)
    if args.since > args.until:
        p.error("--since is after --until")
    if args.dedup not in UNITS[args.unit].dedup_modes:
        p.error(f"--dedup {args.dedup} is not available for --unit {args.unit}")
    return args


def main(argv: list[str] | None = None) -> int:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    try:
        run_export(parse_args(argv))
    except ExportError as exc:
        log.error("%s", exc)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
