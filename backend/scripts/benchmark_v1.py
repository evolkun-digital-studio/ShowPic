"""SHOWPIC_FIDELITY_BENCHMARK_V1 workflow (Phase 2B). Run from backend/ with the app's environment.

    python scripts/benchmark_v1.py inventory [--json out.json]           # aggregate counts, safe to share
    BENCHMARK_ID_SALT=... python scripts/benchmark_v1.py collect --dir /private/bench-v1 [--max-garments 100]
    python scripts/benchmark_v1.py serve --dir /private/bench-v1         # raters: http://127.0.0.1:8765
    python scripts/benchmark_v1.py prefs --dir /private/bench-v1 --limit 40   # EXCLUSIVE A/B items (optional)
    python scripts/benchmark_v1.py status --dir /private/bench-v1        # progress + agreement (no labels shown)
    python scripts/benchmark_v1.py build --dir /private/bench-v1 --output /private/bench-v1/pairs.jsonl
    python scripts/evaluate_fidelity.py split --manifest .../pairs.jsonl --output .../pairs-split.jsonl --salt v1

Keep the benchmark directory outside Git: it holds customer garment images under consent.
"""

import argparse
import hashlib
import json
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.ai.fidelity import annotation as an  # noqa: E402
from app.ai.fidelity import collection as col  # noqa: E402

PHASH_SAME_GARMENT = 4  # hamming distance at which two source uploads are treated as the same product


def _salt() -> str:
    salt = os.environ.get("BENCHMARK_ID_SALT", "")
    if len(salt) < 16:
        raise SystemExit("BENCHMARK_ID_SALT (>= 16 chars, kept private) is required to create opaque ids")
    return salt


def cmd_inventory(args) -> None:
    from app.db.session import sync_session

    with sync_session() as db:
        report = col.inventory(db)
    text = json.dumps(report, indent=2, default=str)
    if args.json:
        Path(args.json).write_text(text + "\n", encoding="utf-8")
    print(text)


def cmd_collect(args) -> None:
    from app.ai import fingerprint, imaging
    from app.core import storage
    from app.db.models import Workspace
    from app.db.session import sync_session

    salt = _salt()
    root = Path(args.dir)
    if root.exists():
        raise SystemExit(f"Refusing to overwrite {root}")
    with sync_session() as db:
        if col.missing_tables(db):
            raise SystemExit(f"database schema too old: missing {col.missing_tables(db)}")
        cands = col.candidates(db)
        policy = {w.id: w.consent_policy_version for w in db.query(Workspace).filter(Workspace.ml_consent.is_(True))}
    picked = col.select_pairs(cands, salt=salt, max_garments=args.max_garments, per_garment=args.per_garment)
    (root / "images").mkdir(parents=True)
    rows, seen_generated, source_cache, garment_alias, phashes = [], set(), {}, {}, []
    skipped = {"duplicate_generated": 0, "missing_object": 0}
    for c in picked:
        try:
            if c.source_key not in source_cache:
                png, _ = imaging.reencode(storage.get_bytes(c.source_key))
                source_cache[c.source_key] = (png, *fingerprint.fingerprint(png))
            src_png, src_sha, src_phash = source_cache[c.source_key]
            gen_png, _ = imaging.reencode(storage.get_bytes(c.candidate_key))
        except Exception:
            skipped["missing_object"] += 1
            continue
        gen_sha = hashlib.sha256(gen_png).hexdigest()
        if gen_sha in seen_generated:
            skipped["duplicate_generated"] += 1
            continue
        seen_generated.add(gen_sha)
        # One product uploaded twice must be ONE garment identity, or it could land in two splits (leakage).
        if src_sha not in garment_alias:
            twin = next((ref for ph, ref in phashes if fingerprint.hamming(ph, src_phash) <= PHASH_SAME_GARMENT), None)
            garment_alias[src_sha] = twin or col.opaque(salt, "garment", c.garment_id)
            phashes.append((src_phash, garment_alias[src_sha]))
        garment_ref = garment_alias[src_sha]
        src_name = f"images/{col.opaque(salt, 'img', src_sha)}.png"
        gen_name = f"images/{col.opaque(salt, 'img', gen_sha)}.png"
        if not (root / src_name).exists():
            (root / src_name).write_bytes(src_png)
        (root / gen_name).write_bytes(gen_png)
        ws_ref = col.opaque(salt, "workspace", c.workspace_id)
        rows.append({
            "pair_id": col.opaque(salt, "pair", c.attempt_id), "garment_ref": garment_ref,
            "source": {"path": src_name, "sha256": src_sha}, "generated": {"path": gen_name, "sha256": gen_sha},
            "category": c.category, "tones": c.tones, "outcome": c.outcome,
            "consent": {"status": "approved", "scope": "garment_fidelity_benchmark",
                        "record_id": f"ws-ml-consent:{ws_ref}:{policy.get(c.workspace_id)}"},
            "lineage": {
                "workspace_ref": ws_ref, "garment_ref": garment_ref,
                "shoot_ref": col.opaque(salt, "shoot", c.shoot_id),
                "output_ref": col.opaque(salt, "output", c.output_id),
                "attempt_ref": col.opaque(salt, "attempt", c.attempt_id), "attempt_number": c.attempt_number,
                "source_sha256": src_sha, "source_versions": c.source_versions, "provider": c.provider,
                "provider_model": c.provider_model, "prompt_version": c.prompt_version, "qa_version": c.qa_version,
                "production_qa_score": c.qa_score, "selected": c.selected, "outcome": c.outcome,
                "redo_reason": c.redo_reason,
            },
        })
    with (root / "candidates.jsonl").open("x", encoding="utf-8") as stream:
        for row in rows:
            stream.write(json.dumps(row, sort_keys=True) + "\n")
    report = {"eligible_attempts": len(cands), "selected": len(picked), "exported": len(rows), "skipped": skipped,
              "salt_fingerprint": hashlib.sha256(salt.encode()).hexdigest()[:8],
              "composition": col.composition(rows)}
    (root / "collection.json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(report, indent=2))


def cmd_serve(args) -> None:
    from app.ai.fidelity.rater_app import serve

    server = serve(Path(args.dir), args.host, args.port, args.token)
    print(f"rating server on http://{args.host}:{args.port}/" + (f"?token={args.token}" if args.token else ""))
    server.serve_forever()


def cmd_prefs(args) -> None:
    """Pick generated images, render EXCLUSIVE, store both as opaque PNGs for the blinded A/B page."""
    from app.ai import imaging
    from app.ai.aesthetic import exclusive

    root = Path(args.dir)
    if (root / "prefs_items.jsonl").exists():
        raise SystemExit("prefs_items.jsonl exists; refusing to overwrite")
    cands = an.read_jsonl(root / "candidates.jsonl")
    picked = sorted(cands, key=lambda c: hashlib.sha256(("pref" + c["pair_id"]).encode()).hexdigest())[: args.limit]
    (root / "pref_images").mkdir(exist_ok=True)
    salt = hashlib.sha256((root / "candidates.jsonl").read_bytes()).hexdigest()
    with (root / "prefs_items.jsonl").open("x", encoding="utf-8") as stream:
        for c in picked:
            raw = imaging.load((root / c["generated"]["path"]).read_bytes())
            mask, source = imaging.output_Apparel_mask(raw, c["category"])
            done, report = exclusive.finish(raw, mask if source == "cloth_seg" else None,
                                            input_sha256=c["generated"]["sha256"])
            names = {}
            for kind, image in (("raw", raw), ("exclusive", done)):
                ref = hashlib.sha256(f"{salt}:{kind}:{c['pair_id']}".encode()).hexdigest()[:16]
                names[kind] = f"pref_images/{ref}.png"
                (root / names[kind]).write_bytes(imaging.to_png(image))
            item_id = hashlib.sha256(f"{salt}:item:{c['pair_id']}".encode()).hexdigest()[:16]
            stream.write(json.dumps({"item_id": item_id, "pair_id": c["pair_id"], **names,
                                     "preset": report["preset_version"], "params_hash": report["params_hash"],
                                     "mode": report["mode"], "within_limit": report["within_limit"]}) + "\n")
    print(f"wrote {len(picked)} preference items")


def cmd_status(args) -> None:
    root = Path(args.dir)
    ratings = an.load_ratings(root)
    per_rater = {}
    for pair in ratings.values():
        for rater in pair:
            per_rater[rater] = per_rater.get(rater, 0) + 1
    print(json.dumps({"candidates": len(an.read_jsonl(root / "candidates.jsonl")), "ratings_per_rater": per_rater,
                      "agreement": an.agreement(ratings), "exclusive_preference": an.preference_summary(root)},
                     indent=2))


def cmd_build(args) -> None:
    root = Path(args.dir)
    result = an.build(root, min_raters=args.min_raters)
    out = Path(args.output)
    if out.resolve().parent != root.resolve():
        raise SystemExit("--output must be inside --dir (image paths in the manifest are relative to it)")
    an.write_manifest(result, out)
    (out.parent / f"{out.stem}.conflicts.jsonl").write_text(
        "".join(json.dumps(c) + "\n" for c in result["conflicts"]), encoding="utf-8")
    report = {k: v for k, v in result.items() if k != "pairs"}
    (out.parent / f"{out.stem}.report.json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(report["summary"] | {"agreement": report["agreement"]}, indent=2))


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="command", required=True)
    p = sub.add_parser("inventory")
    p.add_argument("--json")
    p = sub.add_parser("collect")
    p.add_argument("--dir", required=True)
    p.add_argument("--max-garments", type=int, default=100)
    p.add_argument("--per-garment", type=int, default=4)
    p = sub.add_parser("serve")
    p.add_argument("--dir", required=True)
    p.add_argument("--host", default="127.0.0.1")
    p.add_argument("--port", type=int, default=8765)
    p.add_argument("--token")
    p = sub.add_parser("prefs")
    p.add_argument("--dir", required=True)
    p.add_argument("--limit", type=int, default=40)
    p = sub.add_parser("status")
    p.add_argument("--dir", required=True)
    p = sub.add_parser("build")
    p.add_argument("--dir", required=True)
    p.add_argument("--output", required=True)
    p.add_argument("--min-raters", type=int, default=1)
    args = ap.parse_args()
    {"inventory": cmd_inventory, "collect": cmd_collect, "serve": cmd_serve, "prefs": cmd_prefs,
     "status": cmd_status, "build": cmd_build}[args.command](args)


if __name__ == "__main__":
    main()
