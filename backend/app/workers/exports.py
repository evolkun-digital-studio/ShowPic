"""exports.build_dataset: a dataset export (app.scripts.export_dataset) run by a worker for POST /v1/admin/datasets.

Runs on the "exports" queue. The exporter itself refuses an existing version directory and writes through a temp
directory, so a redelivered or duplicate task can never overwrite or half-write a version.
"""

import logging

from app.core.redis import sync_redis
from app.workers.celery_app import app

log = logging.getLogger(__name__)


def build_lock_key(version: str, unit: str) -> str:
    """Set by POST /v1/admin/datasets while a build is queued or running; cleared by the task."""
    return f"dataset-build:{version}:{unit}"


def export_argv(version: str, unit: str, since: str, until: str, flags: dict, out: str) -> list[str]:
    argv = ["--version", version, "--unit", unit, "--since", since, "--until", until, "--out", out]
    argv += ["--format", flags.get("format", "parquet"), "--dedup", flags.get("dedup", "phash")]
    if flags.get("include_generated_tool_inputs"):
        argv.append("--include-generated-tool-inputs")
    if flags.get("finalized_only"):
        argv.append("--finalized-only")
    for note in flags.get("notes") or []:
        argv += ["--note", note]
    return argv


@app.task(name="exports.build_dataset")
def build_dataset(version: str, unit: str, since: str, until: str, flags: dict | None = None) -> dict:
    from app.core.config import settings
    from app.scripts import export_dataset as ex

    try:
        args = ex.parse_args(export_argv(version, unit, since, until, flags or {}, settings.dataset_dir))
        manifest = ex.run_export(args)
        result = {"status": "done", "version": version, "unit": unit, "row_count": manifest["row_count"]}
    except ex.ExportError as exc:  # e.g. the version already exists, or a leak check failed: nothing was written
        log.error("dataset build %s/%s refused: %s", version, unit, exc)
        result = {"status": "refused", "version": version, "unit": unit, "error": str(exc)}
    except SystemExit:  # argparse rejected the arguments (the endpoint validates them, so this is a bug)
        log.error("dataset build %s/%s: invalid arguments %s", version, unit, flags)
        result = {"status": "refused", "version": version, "unit": unit, "error": "invalid arguments"}
    finally:
        sync_redis.delete(build_lock_key(version, unit))
    log.info("dataset build %s", result)
    return result
