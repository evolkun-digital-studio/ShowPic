"""Validate, split and evaluate consented Garment Fidelity Benchmark V1 pairs."""

import argparse
import hashlib
import json
import math
import os
import statistics
import subprocess
import sys
import time
from collections import Counter, defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.ai.fidelity.benchmark import SPLITS, Pair, load_pairs, write_splits  # noqa: E402


def percentile(values: list[float], fraction: float) -> float | None:
    if not values:
        return None
    ordered = sorted(values)
    return ordered[math.ceil(fraction * len(ordered)) - 1]


def wilson(successes: int, total: int) -> list[float] | None:
    """Descriptive 95% binomial interval; correlated garment repeats need cluster analysis later."""
    if not total:
        return None
    z = 1.96
    p = successes / total
    denom = 1 + z * z / total
    centre = (p + z * z / (2 * total)) / denom
    half = z * math.sqrt(p * (1 - p) / total + z * z / (4 * total * total)) / denom
    return [max(0.0, centre - half), min(1.0, centre + half)]


def metrics(records: list[dict]) -> dict:
    good = [row for row in records if row["acceptable"]]
    bad = [row for row in records if not row["acceptable"]]
    false_accepts = sum(row["decision"] == "PASS" for row in bad)
    good_reviewed = sum(row["decision"] == "REVIEW" for row in good)
    return {
        "pairs": len(records), "acceptable": len(good), "unacceptable": len(bad),
        "false_accepts": false_accepts,
        "false_accept_rate": false_accepts / len(bad) if bad else None,
        "false_accept_wilson95": wilson(false_accepts, len(bad)),
        "correct_sent_to_review": good_reviewed,
        "correct_review_rate": good_reviewed / len(good) if good else None,
        "correct_review_wilson95": wilson(good_reviewed, len(good)),
        "review_rate": sum(row["decision"] == "REVIEW" for row in records) / len(records) if records else None,
        "qa_latency_p50_ms": statistics.median(row["latency_ms"] for row in records) if records else None,
        "qa_latency_p95_ms": percentile([row["latency_ms"] for row in records], 0.95),
        "good_score_p50": statistics.median(row["score"] for row in good) if good else None,
        "bad_score_p50": statistics.median(row["score"] for row in bad) if bad else None,
        "mask_methods": dict(sorted(Counter(row["mask_source"] for row in records).items())),
    }


def version_info() -> dict:
    import numpy
    import onnxruntime
    import PIL
    import rembg

    root = Path(__file__).resolve().parents[2]
    try:
        revision = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=root, text=True,
                                           stderr=subprocess.DEVNULL).strip()
        dirty = bool(subprocess.check_output(["git", "status", "--porcelain"], cwd=root, text=True,
                                             stderr=subprocess.DEVNULL).strip())
    except (OSError, subprocess.CalledProcessError):
        revision, dirty = None, None
    code_files = {
        name: Path(__file__).resolve().parents[1] / relative for name, relative in {
            "qa": "app/ai/qa.py", "imaging": "app/ai/imaging.py",
            "benchmark": "app/ai/fidelity/benchmark.py", "evaluator": "scripts/evaluate_fidelity.py",
        }.items()
    }
    model_path = Path(os.environ.get("U2NET_HOME", str(Path.home() / ".u2net"))) / "u2net_cloth_seg.onnx"
    model_hash = None
    if model_path.is_file():
        with model_path.open("rb") as stream:
            model_hash = hashlib.file_digest(stream, "sha256").hexdigest()
    return {"git_revision": revision, "working_tree_dirty": dirty,
            "code_sha256": {name: hashlib.sha256(path.read_bytes()).hexdigest() for name, path in code_files.items()},
            "cloth_seg_model_sha256": model_hash,
            "python": sys.version.split()[0],
            "pillow": PIL.__version__, "numpy": numpy.__version__,
            "onnxruntime": onnxruntime.__version__, "rembg": getattr(rembg, "__version__", None)}


def evaluate(manifest: Path, split: str, *, verify_images: bool = True) -> dict:
    from app.ai import imaging, qa
    from app.core.config import settings

    pairs = load_pairs(manifest, require_splits=True, verify_images=verify_images)
    selected = [pair for pair in pairs if pair.split == split]
    if not selected:
        raise ValueError(f"No pairs in split {split}")
    records = []
    source_cache = {}
    for pair in selected:
        if pair.source.sha256 not in source_cache:
            _, source_img = imaging.reencode((manifest.parent / pair.source.path).read_bytes())
            source_cache[pair.source.sha256] = (
                {"colours": imaging.dominant_colours(source_img, k=3)}, imaging.ab_signature(source_img)
            )
        source_data, source_signature = source_cache[pair.source.sha256]
        generated_img = imaging.load((manifest.parent / pair.generated.path).read_bytes())
        started = time.perf_counter()
        result = qa.score(source_data, source_signature, generated_img,
                          preset_kind=pair.preset_kind, category=pair.category)
        records.append({
            "pair_id": pair.pair_id, "garment_id": pair.garment_id,
            "acceptable": pair.acceptable, "failure_types": pair.failure_types,
            "category": pair.category, "sampling_group": pair.sampling_group,
            "score": result["score"], "components": result["components"],
            "decision": "PASS" if result["score"] >= settings.qa_pass_threshold else "REVIEW",
            "low_confidence": result["score"] < settings.qa_review_threshold,
            "mask_source": result["mask_source"], "mask_coverage": result["mask_coverage"],
            "latency_ms": round((time.perf_counter() - started) * 1000),
        })
    slices = defaultdict(list)
    for record in records:
        keys = (f"category:{record['category']}", f"sampling:{record['sampling_group']}",
                f"mask:{record['mask_source']}")
        for key in keys:
            slices[key].append(record)
        for failure in record["failure_types"]:
            slices[f"failure:{failure}"].append(record)
    return {
        "benchmark_version": "garment-fidelity-benchmark-v1", "qa_version": "colour-palette-v1",
        "split": split, "manifest_sha256": hashlib.sha256(manifest.read_bytes()).hexdigest(),
        "versions": version_info(),
        "settings": {"pass_threshold": settings.qa_pass_threshold,
                     "review_threshold": settings.qa_review_threshold,
                     "colour_weight": qa.WEIGHTS["colour"], "palette_weight": qa.WEIGHTS["palette"]},
        "metrics": metrics(records),
        "representative_metrics": metrics([r for r in records if r["sampling_group"] == "representative"]),
        "slices": {k: metrics(v) for k, v in sorted(slices.items())},
        "predictions": records,
    }


def report_markdown(report: dict) -> str:
    m = report["representative_metrics"]

    def rate(value):
        return "N/A" if value is None else f"{value:.1%}"

    def interval(value):
        return "N/A" if value is None else f"{rate(value[0])}–{rate(value[1])}"

    lines = ["# ShowPic current-QA baseline", "", f"Split: {report['split']}",
             f"Manifest SHA-256: `{report['manifest_sha256']}`", "", "| Metric | Result |", "|---|---:|",
             "| Primary sample | Representative pairs only |",
             f"| Pairs | {m['pairs']} |", f"| Acceptable / unacceptable | {m['acceptable']} / {m['unacceptable']} |",
             f"| False accepts | {m['false_accepts']} ({rate(m['false_accept_rate'])}) |",
             f"| False accept 95% interval | {interval(m['false_accept_wilson95'])} |",
             f"| Correct images sent to review | {m['correct_sent_to_review']} "
             f"({rate(m['correct_review_rate'])}) |", f"| Review rate | {rate(m['review_rate'])} |",
             f"| Correct review 95% interval | {interval(m['correct_review_wilson95'])} |",
             f"| QA latency p50 / p95 | {m['qa_latency_p50_ms']} / {m['qa_latency_p95_ms']} ms |",
             "", "Current QA has PASS and REVIEW only. Review is not a hard rejection.",
             f"Pooled pair count (representative + challenge): {report['metrics']['pairs']}.",
             "Latency excludes source preparation, image loading, and queue time. Intervals treat pairs as "
             "independent; multiple generations per garment require garment-cluster analysis before claims.",
             "", "| Slice | Pairs | False accept | Correct review |", "|---|---:|---:|---:|"]
    for key, row in report["slices"].items():
        lines.append(f"| {key} | {row['pairs']} | {rate(row['false_accept_rate'])} | "
                     f"{rate(row['correct_review_rate'])} |")
    return "\n".join(lines) + "\n"


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("schema", help="Print the benchmark's JSON Schema")
    for command in ("validate", "split", "evaluate"):
        sub = commands.add_parser(command)
        sub.add_argument("--manifest", required=True, type=Path)
        if command == "split":
            sub.add_argument("--output", required=True, type=Path)
            sub.add_argument("--salt", required=True, help="Stable split version, e.g. showpic-v1")
        if command == "evaluate":
            sub.add_argument("--split", choices=SPLITS, default="validation")
            sub.add_argument("--output-dir", required=True, type=Path)
    args = parser.parse_args()
    if args.command == "schema":
        print(json.dumps(Pair.model_json_schema(), indent=2))
        return
    pairs = load_pairs(args.manifest, require_splits=args.command != "split")
    if args.command == "validate":
        print(json.dumps({"valid": True, "pairs": len(pairs),
                          "garments": len({pair.garment_id for pair in pairs}),
                          "splits": dict(Counter(pair.split for pair in pairs))}, indent=2))
    elif args.command == "split":
        write_splits(pairs, args.output, args.salt)
        print(f"Wrote {len(pairs)} pairs to {args.output}")
    else:
        if args.output_dir.exists():
            raise FileExistsError(f"Refusing to overwrite {args.output_dir}")
        report = evaluate(args.manifest, args.split, verify_images=False)
        args.output_dir.mkdir(parents=True)
        (args.output_dir / "baseline.json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
        (args.output_dir / "baseline.md").write_text(report_markdown(report), encoding="utf-8")
        print(f"Wrote {args.output_dir / 'baseline.md'}")


if __name__ == "__main__":
    main()
