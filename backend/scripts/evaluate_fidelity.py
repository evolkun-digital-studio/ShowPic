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
        "benchmark_version": selected[0].benchmark_version, "qa_version": "colour-palette-v1",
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


def _peak_rss_mb() -> float:
    try:
        import resource
    except ImportError:
        return _rss_mb() or 0.0

    peak = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    return round(peak / (1024 * 1024) if sys.platform == "darwin" else peak / 1024, 1)


def _rss_mb() -> float | None:
    """Resident process memory, including native model allocations, where observable."""
    statm = Path("/proc/self/statm")
    if statm.is_file():
        pages = int(statm.read_text().split()[1])
        return round(pages * os.sysconf("SC_PAGE_SIZE") / (1024 * 1024), 1)
    try:
        import psutil

        return round(psutil.Process(os.getpid()).memory_info().rss / (1024 * 1024), 1)
    except ImportError:
        return None


def signal_rows(manifest: Path, splits: tuple[str, ...], names: list[str], *, registry=None) -> list[dict]:
    """Component scores for every pair in `splits`. Sources are prepared once per image hash (cached features)."""
    from app.ai import imaging
    from app.ai.fidelity import signals
    from app.ai.fidelity.benchmark import RATING_DIMENSIONS, intent_rate, mean_rating

    if registry is None:
        from app.vision import registry
    pairs = [p for p in load_pairs(manifest, require_splits=True) if p.split in splits]
    if not pairs:
        raise ValueError(f"No pairs in splits {splits}")
    sources, rows = {}, []
    for pair in pairs:
        if pair.source.sha256 not in sources:
            _, src_img = imaging.reencode((manifest.parent / pair.source.path).read_bytes())
            sources[pair.source.sha256] = (
                signals.prepare_source(src_img),
                ({"colours": imaging.dominant_colours(src_img, k=3)}, imaging.ab_signature(src_img)),
            )
        src_view, source_qa = sources[pair.source.sha256]
        gen_img = imaging.load((manifest.parent / pair.generated.path).read_bytes())
        prep_started = time.perf_counter()
        gen_view = signals.prepare_generated(gen_img, pair.category)
        prep_ms = round((time.perf_counter() - prep_started) * 1000, 1)
        ctx = {"registry": registry, "source_qa": source_qa, "preset_kind": pair.preset_kind,
               "category": pair.category}
        components, latency, errors, memory = {}, {}, {}, {}
        for name in names:
            before, peak_before = _rss_mb(), _peak_rss_mb()
            scored, timing, failed = signals.run_signals([name], src_view, gen_view, ctx)
            components.update(scored)
            latency.update(timing)
            errors.update(failed)
            after = _rss_mb()
            memory[name] = {"rss_before_mb": before, "rss_after_mb": after,
                            "rss_delta_mb": round(after - before, 1) if before is not None and after is not None else None,
                            "peak_rss_delta_mb": round(max(0, _peak_rss_mb() - peak_before), 1)}
        rows.append({
            "pair_id": pair.pair_id, "garment_id": pair.garment_id, "split": pair.split,
            "acceptable": pair.acceptable, "severity": pair.severity, "category": pair.category,
            "material": pair.material, "attributes": pair.attributes, "failure_types": pair.failure_types,
            "sampling_group": pair.sampling_group,
            "overall_identity": mean_rating(pair, "overall_identity") if pair.ratings else None,
            "dimensions": {d: mean_rating(pair, d) for d in RATING_DIMENSIONS} if pair.ratings else {},
            "keep_rate": intent_rate(pair, "keep_intent"),
            "redo_rate": intent_rate(pair, "redo_intent"),
            "reasons": sorted({x for r in pair.ratings or [] for x in r.failure_reasons}),
            "ratings": [(r.rater_id, r.overall_identity) for r in pair.ratings or []],
            "components": components, "latency_ms": {"segmentation_prep": prep_ms, **latency},
            "memory_mb": memory, "errors": errors,
            "mask_source": gen_view.mask_source,
        })
    return rows


def component_metrics(rows: list[dict], fit_rows: list[dict], name: str, baseline: str | None) -> dict:
    import numpy as np

    from app.ai.fidelity import metrics as fm

    usable = [r for r in rows if r["components"].get(name) is not None]
    if len(usable) < 2:
        return {"pairs": len(usable), "error": "not enough scored pairs"}
    scores = [r["components"][name] for r in usable]
    good = [r["acceptable"] for r in usable]
    clusters = [r["garment_id"] for r in usable]
    rated = [r for r in usable if r["overall_identity"] is not None]
    bad_arr = ~np.asarray(good)
    neg = -np.asarray(scores)
    out = {
        "pairs": len(usable), "missing": len(rows) - len(usable),
        **fm.detection(scores, good),
        "auroc_unacceptable_ci95": fm.cluster_bootstrap(lambda idx: fm.auroc(neg[idx], bad_arr[idx]), clusters),
        "spearman_identity": fm.spearman([r["components"][name] for r in rated],
                                         [r["overall_identity"] for r in rated]),
        "kendall_identity": fm.kendall_tau_b([r["components"][name] for r in rated],
                                             [r["overall_identity"] for r in rated]),
    }
    for intent, key in (("keep_rate", "auroc_keep"), ("redo_rate", "auroc_redo")):
        have = [r for r in usable if r[intent] is not None]
        if have:  # KEEP: higher score should mean kept; REDO: lower score should mean redone
            target = [r[intent] >= 0.5 for r in have]
            sc = [r["components"][name] for r in have]
            out[key] = fm.auroc(sc if intent == "keep_rate" else [-x for x in sc], target)
    out["by_dimension_spearman"] = {
        d: fm.spearman(*zip(*[(r["components"][name], r["dimensions"][d]) for r in usable
                              if r["dimensions"].get(d) is not None], strict=True))
        if sum(r["dimensions"].get(d) is not None for r in usable) >= 3 else None
        for d in ("colour", "logo", "print", "material", "construction", "silhouette", "overall_identity")
    }
    fit_usable = [r for r in fit_rows if r["components"].get(name) is not None]
    threshold = fm.threshold_for_max_severe_fa([r["components"][name] for r in fit_usable],
                                               [r["severity"] for r in fit_usable]) if fit_usable else None
    if threshold is not None:  # chosen on the fit split, reported on the evaluation split
        out["operating_point"] = fm.operating_point(scores, good, [r["severity"] for r in usable], threshold)
        out["failure_analysis"] = failure_analysis(usable, name, threshold)
    if baseline and name != baseline:
        both = [r for r in usable if r["components"].get(baseline) is not None]
        if both:
            out["vs_baseline"] = fm.paired_auroc_delta(
                [r["components"][baseline] for r in both], [r["components"][name] for r in both],
                [r["acceptable"] for r in both], [r["garment_id"] for r in both])
    return out


def failure_analysis(rows: list[dict], name: str, threshold: float) -> dict:
    """Severe false accepts (score passes, humans say major/critical) and false rejects (score fails a faithful
    garment), grouped so the WHY is visible. Automatic flags only cover what the data can show (segmentation
    fallback, tiny masks); pose/lighting/model-limitation calls need a human looking at the listed pairs."""
    def describe(r):
        flags = []
        if r["mask_source"] != "cloth_seg":
            flags.append("segmentation_fallback")
        if r["components"].get("mask_coverage", 1) < 0.05:
            flags.append("tiny_mask_or_crop")
        return {"pair_id": r["pair_id"], "score": round(r["components"][name], 4), "severity": r["severity"],
                "failure_types": r["failure_types"], "reasons": r["reasons"], "category": r["category"],
                "material": r["material"], "mask_source": r["mask_source"], "flags": flags}

    def group(items):
        return {
            "count": len(items),
            "by_failure_type": dict(Counter(f for i in items for f in i["failure_types"])),
            "by_reason": dict(Counter(x for i in items for x in i["reasons"])),
            "by_category": dict(Counter(i["category"] for i in items)),
            "by_material": dict(Counter(i["material"] for i in items if i["material"])),
            "by_flag": dict(Counter(f for i in items for f in i["flags"])),
            "pairs": items,
        }

    severe_fa = [describe(r) for r in rows if r["components"][name] >= threshold
                 and r["severity"] in ("major", "critical")]
    false_rej = [describe(r) for r in rows if r["components"][name] < threshold and r["acceptable"]]
    return {"threshold": threshold, "severe_false_accepts": group(severe_fa), "false_rejects": group(false_rej)}


def combination_metrics(rows: list[dict], fit_rows: list[dict], features: tuple[str, ...]) -> dict:
    import numpy as np

    from app.ai.fidelity import metrics as fm

    def complete(rs):
        return [r for r in rs if all(r["components"].get(f) is not None for f in features)]

    train, test = complete(fit_rows), complete(rows)
    if len(train) < 20 or len({r["acceptable"] for r in train}) < 2 or len(test) < 2:
        return {"error": "not enough complete pairs to fit", "train": len(train), "test": len(test)}
    X = np.array([[r["components"][f] for f in features] for r in train])
    model = fm.fit_logistic(X, np.array([r["acceptable"] for r in train], float))
    prob = fm.predict_logistic(model, np.array([[r["components"][f] for f in features] for r in test]))
    for r, p in zip(test, prob, strict=True):
        r["components"]["_combined"] = float(p)
    out = component_metrics(test, [], "_combined", "qa_score")
    for r in test:
        r["components"].pop("_combined")
    out.update({"features": list(features), "model": model, "train_pairs": len(train),
                "ece": fm.expected_calibration_error(prob, [r["acceptable"] for r in test])})
    return out


def benchmark_decisions(rows: list[dict], fit_rows: list[dict], names: list[str]) -> dict:
    """Apply development-only thresholds to the same held-out labelled pairs.

    The current QA keeps its production threshold. An experimental signal with
    no usable development threshold is unavailable, not silently marked correct.
    """
    from app.ai.fidelity import metrics as fm
    from app.core.config import settings

    thresholds = {}
    summaries = {}
    for name in names:
        fit = [r for r in fit_rows if r["components"].get(name) is not None]
        threshold = (settings.qa_pass_threshold if name == "qa_score" else
                     fm.threshold_for_max_severe_fa([r["components"][name] for r in fit],
                                                    [r["severity"] for r in fit]) if fit else None)
        thresholds[name] = threshold
        scored = 0
        correct = 0
        for row in rows:
            score = row["components"].get(name)
            if score is None or threshold is None:
                decision, is_correct = None, None
            else:
                decision = "PASS" if score >= threshold else "REVIEW"
                is_correct = (decision == "PASS") == row["acceptable"]
                scored += 1
                correct += is_correct
            row.setdefault("decisions", {})[name] = {"score": score, "threshold": threshold,
                                                      "decision": decision, "correct": is_correct}
        summaries[name] = {"threshold": threshold,
                           "threshold_source": "production" if name == "qa_score" else "development",
                           "scored_pairs": scored, "correct": correct,
                           "incorrect": scored - correct,
                           "accuracy": correct / scored if scored else None}
    return summaries


def evaluate_signals(manifest: Path, names: list[str], split: str, fit_split: str = "development") -> dict:
    import statistics as st

    from app.ai.fidelity import metrics as fm
    from app.ai.fidelity import signals
    from app.vision import registry

    unknown = set(names) - set(signals.SIGNALS)
    if unknown:
        raise ValueError(f"Unknown signals {sorted(unknown)}; known: {sorted(signals.SIGNALS)}")
    if split == fit_split:
        raise ValueError("Evaluation split must differ from the split used to fit thresholds/combinations")
    rows = signal_rows(manifest, (fit_split, split), names)
    fit_rows = [r for r in rows if r["split"] == fit_split]
    eval_rows = [r for r in rows if r["split"] == split]
    expected = {"current_qa": {"qa_score", "qa_colour", "qa_palette"},
                "openclip": {"openclip"}, "siglip2": {"siglip2"},
                "dinov2": {"dinov2_global", "dinov2_local"},
                "dinov2reg": {"dinov2reg_global", "dinov2reg_local"}}
    component_names = sorted({k for r in eval_rows for k in r["components"]} |
                             set().union(*(expected.get(n, set()) for n in names)))
    baseline = "qa_score" if "current_qa" in names else None
    latency = {}
    for name in ["segmentation_prep", *names]:
        values = [r["latency_ms"][name] for r in eval_rows if name in r["latency_ms"]]
        if values:
            latency[name] = {"p50_ms": st.median(values), "p95_ms": percentile(values, 0.95)}
    available = set().union(*(set(r["components"]) for r in eval_rows))
    decision_names = sorted((set(component_names) - {"mask_coverage"}) &
                            {"qa_score", "qa_colour", "qa_palette", "openclip", "siglip2", "dinov2_global",
                             "dinov2_local", "dinov2reg_global", "dinov2reg_local"})
    decisions = benchmark_decisions(eval_rows, fit_rows, decision_names)
    memory = {}
    for name in names:
        values = [r["memory_mb"][name]["rss_delta_mb"] for r in eval_rows
                  if r["memory_mb"][name]["rss_delta_mb"] is not None]
        peaks = [r["memory_mb"][name]["peak_rss_delta_mb"] for r in eval_rows]
        memory[name] = {"rss_delta_p50_mb": st.median(values) if values else None,
                        "peak_rss_delta_max_mb": max(peaks) if peaks else None}
    return {
        "benchmark_version": load_pairs(manifest, require_splits=True, verify_images=False)[0].benchmark_version,
        "manifest_sha256": hashlib.sha256(manifest.read_bytes()).hexdigest(),
        "split": split, "fit_split": fit_split, "signals": names,
        "crop_version": signals.CROP_VERSION, "texture_version": signals.TEXTURE_VERSION,
        "local_version": signals.LOCAL_VERSION,
        "pairs": len(eval_rows), "fit_pairs": len(fit_rows),
        "rater_agreement_spearman": fm.rater_agreement([r["ratings"] for r in eval_rows]),
        "components": {c: component_metrics(eval_rows, fit_rows, c, baseline) for c in component_names
                       if c != "mask_coverage"},
        "combinations": {k: combination_metrics(eval_rows, fit_rows, v)
                         for k, v in signals.COMBINATIONS.items() if set(v) <= available},
        "decisions": decisions, "latency": latency, "memory_mb": memory,
        "peak_rss_mb": _peak_rss_mb(), "models": registry.status(),
        "errors": {n: sum(n in r["errors"] for r in eval_rows) for n in names},
        "versions": version_info(),
        "predictions": [{k: v for k, v in r.items() if k != "ratings"} for r in eval_rows],
    }


def log_signals_to_mlflow(report: dict, experiment: str) -> str:
    import mlflow

    from app.ml.tracking import start_benchmark_run

    params = {"signals": ",".join(report["signals"]), "fit_split": report["fit_split"],
              "crop_version": report["crop_version"], "pairs": report["pairs"],
              "dataset_version": report["benchmark_version"], "manifest_sha256": report["manifest_sha256"]}
    for model in report["models"]:
        if model.get("metadata"):
            params[f"model.{model['key']}"] = f"{model['metadata']['model_id']}@{model['metadata']['revision']}"
            params[f"prep.{model['key']}"] = model["metadata"]["preprocessing_version"]
    with start_benchmark_run(experiment, "+".join(report["signals"]), benchmark_version=report["benchmark_version"],
                             manifest_sha256=report["manifest_sha256"], split=report["split"],
                             params=params) as run:
        flat = {"peak_rss_mb": report["peak_rss_mb"]}
        for name, m in {**report["components"], **{f"combo.{k}": v for k, v in report["combinations"].items()}}.items():
            for key in ("auroc_unacceptable", "auprc_unacceptable", "spearman_identity", "kendall_identity", "ece"):
                if m.get(key) is not None:
                    flat[f"{name}.{key}"] = m[key]
            if m.get("operating_point"):
                flat[f"{name}.severe_false_accepts"] = m["operating_point"]["severe_false_accepts"]
                flat[f"{name}.false_rejects"] = m["operating_point"]["false_rejects"]
        for name, lat in report["latency"].items():
            flat[f"latency.{name}.p50_ms"] = lat["p50_ms"]
            flat[f"latency.{name}.p95_ms"] = lat["p95_ms"]
        for name, decision in report["decisions"].items():
            if decision["threshold"] is not None:
                params[f"threshold.{name}"] = decision["threshold"]
            if decision["accuracy"] is not None:
                flat[f"decision.{name}.accuracy"] = decision["accuracy"]
        for name, mem in report["memory_mb"].items():
            if mem["peak_rss_delta_max_mb"] is not None:
                flat[f"memory.{name}.peak_rss_delta_max_mb"] = mem["peak_rss_delta_max_mb"]
        mlflow.log_params({k: v for k, v in params.items() if k.startswith("threshold.")})
        mlflow.log_metrics({k.replace("+", "_"): float(v) for k, v in flat.items()})
        mlflow.log_dict({k: v for k, v in report.items() if k != "predictions"}, "signals_report.json")
        return run.info.run_id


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
    sig = commands.add_parser("signals", help="Score Phase 2 signals on a split (fit thresholds on development)")
    sig.add_argument("--manifest", required=True, type=Path)
    sig.add_argument("--signals", required=True,
                     help="comma list, e.g. current_qa,texture,openclip,siglip2,dinov2,dinov2reg,fashion")
    sig.add_argument("--split", choices=SPLITS, default="validation")
    sig.add_argument("--output-dir", required=True, type=Path)
    sig.add_argument("--mlflow-experiment", help="log to MLflow, e.g. fidelity/dinov2-v1")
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
    if args.command == "signals":
        if args.output_dir.exists():
            raise FileExistsError(f"Refusing to overwrite {args.output_dir}")
        report = evaluate_signals(args.manifest, [n.strip() for n in args.signals.split(",") if n.strip()],
                                  args.split)
        args.output_dir.mkdir(parents=True)
        if args.mlflow_experiment:
            report["mlflow_run_id"] = log_signals_to_mlflow(report, args.mlflow_experiment)
        (args.output_dir / "signals.json").write_text(json.dumps(report, indent=2, default=str) + "\n",
                                                      encoding="utf-8")
        print(f"Wrote {args.output_dir / 'signals.json'}")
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
