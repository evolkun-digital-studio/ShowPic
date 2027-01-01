"""Offline labelled-image evaluation; paid inference requires explicit operator opt-in.

python -m app.scripts.benchmark_garments manifest.json --allow-paid-inference --output report.json
This is separate from mock-provider regression tests and never trains on unreviewed corrections.
"""
import argparse
import json
import statistics
import time
from pathlib import Path

import numpy as np

from app.ai import garment_analysis as vision


def evaluate(manifest, infer=vision.infer):
    """Manifest paths are local, consented images. This function also supports explicit test providers."""
    rows = []
    for item in manifest:
        raw = [Path(p).read_bytes() for p in item["images"]]
        start = time.perf_counter()
        try:
            first = infer([raw[0]])
            decision = vision.decide(first)
            if decision.rejection_reason == "VERIFICATION_REQUIRED":
                second = infer(raw, details=True)
                decision = vision.decide(first, second.observation, view_count=len(raw))
            row = {"id": item["id"], "expected_category": item["category"],
                   "expected_subcategory": item.get("subcategory"),
                   "expected_supported": item["supported"], **decision.model_dump()}
        except Exception as exc:
            row = {"id": item["id"], "expected_category": item["category"],
                   "expected_subcategory": item.get("subcategory"), "expected_supported": item["supported"],
                   "status": "FAILED", "category": "unknown", "subcategory": None,
                   "can_proceed": False, "error": type(exc).__name__}
        row["latency_ms"] = round((time.perf_counter() - start) * 1000, 2)
        rows.append(row)
    return metrics(rows)


def metrics(rows):
    def rate(predicate, population):
        return sum(predicate(r) for r in population) / len(population) if population else None
    valid = [r for r in rows if r["expected_supported"]]
    invalid = [r for r in rows if r["expected_category"] == "non_garment"]
    latencies = [r["latency_ms"] for r in rows]
    return {
        "count": len(rows),
        "hierarchical_classification_accuracy": rate(lambda r: r["category"] == r["expected_category"] and
             (r["expected_subcategory"] is None or r["subcategory"] == r["expected_subcategory"]), rows),
        "non_garment_false_acceptance_rate": rate(lambda r: r["can_proceed"], invalid),
        "valid_garment_false_rejection_rate": rate(lambda r: not r["can_proceed"], valid),
        "unknown_rate": rate(lambda r: r["status"] in ("NEEDS_REVIEW", "FAILED"), rows),
        "average_ms": statistics.mean(latencies) if latencies else None,
        "p50_ms": float(np.percentile(latencies, 50)) if latencies else None,
        "p95_ms": float(np.percentile(latencies, 95)) if latencies else None,
        "by_category": {cat: {"count": len(group), "accuracy": rate(
            lambda r: r["category"] == r["expected_category"] and r["subcategory"] == r["expected_subcategory"], group)}
            for cat in sorted({r["expected_category"] for r in rows})
            for group in [[r for r in rows if r["expected_category"] == cat]]},
        "rows": rows,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("manifest", type=Path)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--allow-paid-inference", action="store_true")
    args = parser.parse_args()
    if not args.allow_paid_inference:
        parser.error("Real vision evaluation requires explicit --allow-paid-inference")
    if not vision.settings.garment_vision_model or not vision.settings.openai_api_key:
        parser.error("Set GARMENT_VISION_MODEL and OPENAI_API_KEY first")
    manifest = json.loads(args.manifest.read_text(encoding="utf-8"))
    for item in manifest:
        item["images"] = [str(args.manifest.parent / p) for p in item["images"]]
        for path in item["images"]:
            if not Path(path).is_file():
                parser.error(f"Missing labelled image: {path}")
    report = evaluate(manifest)
    report.update(provider="openai_vision", model=vision.settings.garment_vision_model,
                  policy=vision.POLICY_VERSION, mock_provider=False,
                  scope="object classification and secondary verification; excludes queue, upload and image quality")
    args.output.write_text(json.dumps(report, indent=2), encoding="utf-8")


if __name__ == "__main__":
    main()
