"""MLflow runs tied to an exact dataset export (SHOWPIC_DATASET_V1.md, "Experiment tracking").

    with start_run("qa-predictor-baseline", dataset_version="0.1.0", params={"model": "lightgbm"}) as run:
        ...train, mlflow.log_metric(...)...

Every run records which dataset it used, in a way that cannot drift: the dataset version and unit, the SHA-256 of
that export's manifest.json (the manifest holds the row counts, dedup and split stats, alembic revision and the git
sha of the exporter), the exporter's git sha, the git sha of the code running the experiment and the prompt version.
A run refuses to start when the export is not on disk, so a run can never point at a dataset that does not exist.

Only metadata goes to MLflow (tags, params, metrics, manifest.json and bias_report.json as artifacts): never records,
images or anything that identifies a workspace.

Log an export by itself (a metadata-only run, e.g. to register a new dataset version):

    python -m app.ml.tracking --dataset-version 0.1.0 [--unit output|attempt] [--name dataset-0.1.0]
"""

import argparse
import hashlib
import json
import logging
import sys
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

from app.core.config import settings
from app.scripts.export_dataset import UNITS, _git_sha, version_dir

log = logging.getLogger(__name__)

EXPERIMENT = "showpic"


class DatasetNotFound(Exception):
    pass


def dataset_info(dataset_version: str, unit: str = "output", root: str | Path | None = None) -> dict:
    """The export's manifest and the SHA-256 of its exact bytes. Raises DatasetNotFound if it is not on disk or the
    manifest does not describe that version and unit."""
    if unit not in UNITS:
        raise ValueError(f"unknown unit {unit!r}")
    target = version_dir(Path(root or settings.dataset_dir), dataset_version, unit)
    path = target / "manifest.json"
    if not path.is_file():
        raise DatasetNotFound(f"no export at {target} (run app.scripts.export_dataset or POST /v1/admin/datasets)")
    raw = path.read_bytes()
    manifest = json.loads(raw)
    if manifest.get("dataset_version") != dataset_version or manifest.get("unit") != unit:
        raise DatasetNotFound(f"{path} describes {manifest.get('dataset_version')}/{manifest.get('unit')}")
    return {"dir": target, "manifest": manifest, "manifest_sha256": hashlib.sha256(raw).hexdigest()}


def dataset_tags(info: dict, prompt_version: str) -> dict[str, str]:
    m = info["manifest"]
    return {
        "dataset.version": m["dataset_version"],
        "dataset.unit": m["unit"],
        "dataset.schema_version": str(m.get("schema_version")),
        "dataset.manifest_sha256": info["manifest_sha256"],
        "dataset.git_sha": m.get("git_sha") or "unknown",  # the exporter's code
        "dataset.alembic_revision": str(m.get("alembic_revision")),
        "dataset.source_view": str(m.get("source_view")),
        "dataset.notes": "; ".join(m.get("notes") or []),
        "code.git_sha": _git_sha() or "unknown",  # the code running this experiment
        "prompt_version": prompt_version,
    }


@contextmanager
def start_run(
    name: str,
    dataset_version: str,
    prompt_version: str | None = None,
    params: dict | None = None,
    *,
    unit: str = "output",
    experiment: str = EXPERIMENT,
    root: str | Path | None = None,
) -> Iterator["object"]:
    """An MLflow run tied to the export dataset_version/unit. prompt_version defaults to the current
    app.ai.prompts.PROMPT_VERSION; params are logged next to the dataset params (they may not reuse their names)."""
    import mlflow

    from app.ai import prompts

    info = dataset_info(dataset_version, unit, root)
    prompt_version = prompt_version or prompts.PROMPT_VERSION
    tags = dataset_tags(info, prompt_version)
    if tags["dataset.git_sha"] == "unknown":
        log.warning("dataset %s/%s has no git sha in its manifest", dataset_version, unit)
    m = info["manifest"]
    dataset_params = {
        "dataset_version": m["dataset_version"],
        "dataset_unit": m["unit"],
        "dataset_manifest_sha256": info["manifest_sha256"],
        "dataset_git_sha": tags["dataset.git_sha"],
        "prompt_version": prompt_version,
    }
    clash = set(dataset_params) & set(params or {})
    if clash:
        raise ValueError(f"params may not override dataset params: {sorted(clash)}")

    if settings.mlflow_tracking_uri:
        mlflow.set_tracking_uri(settings.mlflow_tracking_uri)
    mlflow.set_experiment(experiment)
    with mlflow.start_run(run_name=name, tags=tags) as run:
        mlflow.log_params({**dataset_params, **(params or {})})
        mlflow.log_metrics(
            {
                "dataset_row_count": m["row_count"],
                **{f"dataset_split_{k}": v for k, v in (m.get("split_sizes") or {}).items()},
            }
        )
        mlflow.log_dict(m, "dataset/manifest.json")
        bias = info["dir"] / "bias_report.json"
        if bias.is_file():
            mlflow.log_dict(json.loads(bias.read_text(encoding="utf-8")), "dataset/bias_report.json")
        yield run


def hardware_tags() -> dict[str, str]:
    import os
    import platform

    tags = {"hw.platform": platform.platform(), "hw.machine": platform.machine(), "hw.cpus": str(os.cpu_count())}
    try:  # only when torch is already installed (vision environment); never imported just for this
        import torch

        tags["hw.torch"] = torch.__version__
        tags["hw.cuda"] = torch.cuda.get_device_name(0) if torch.cuda.is_available() else "none"
    except ImportError:
        tags["hw.torch"] = "absent"
    return tags


@contextmanager
def start_benchmark_run(
    experiment: str, name: str, *, benchmark_version: str, manifest_sha256: str, split: str,
    params: dict | None = None, tags: dict | None = None,
) -> Iterator["object"]:
    """An MLflow run tied to an exact fidelity-benchmark manifest (Phase 2 experiments, e.g. fidelity/dinov2-v1).

    The benchmark is not a dataset export, so this does not go through start_run(); it records the manifest hash,
    split, git sha and hardware instead. Only metrics/metadata are logged: never images or pair identifiers."""
    import mlflow

    if settings.mlflow_tracking_uri:
        mlflow.set_tracking_uri(settings.mlflow_tracking_uri)
    mlflow.set_experiment(experiment)
    run_tags = {
        "benchmark.version": benchmark_version,
        "benchmark.manifest_sha256": manifest_sha256,
        "benchmark.split": split,
        "code.git_sha": _git_sha() or "unknown",
        **hardware_tags(),
        **(tags or {}),
    }
    with mlflow.start_run(run_name=name, tags=run_tags) as run:
        if params:
            mlflow.log_params(params)
        yield run


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description="Log a dataset export as a metadata-only MLflow run.")
    p.add_argument("--dataset-version", required=True)
    p.add_argument("--unit", choices=tuple(UNITS), default="output")
    p.add_argument("--name", help="run name (default dataset-{version}[-attempts])")
    p.add_argument("--experiment", default=EXPERIMENT)
    args = p.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    name = args.name or f"dataset-{args.dataset_version}{UNITS[args.unit].dir_suffix}"
    try:
        with start_run(name, args.dataset_version, unit=args.unit, experiment=args.experiment) as run:
            print(json.dumps({"run_id": run.info.run_id, "experiment_id": run.info.experiment_id, "name": name}))
    except DatasetNotFound as exc:
        log.error("%s", exc)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
