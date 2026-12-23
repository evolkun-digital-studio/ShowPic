"""Create output_attempts rows for outputs generated before migration 0010 (new generations get theirs from
app.workers.pipeline).

    python -m app.scripts.backfill_output_attempts [--batch-size 200] [--limit N] [--dry-run]
    docker compose exec worker python -m app.scripts.backfill_output_attempts

Per output (with an image and no attempt rows yet):
  - one 'replaced_by_redo' attempt per redo_reasons[] entry whose previous_key still exists in storage, numbered by
    its place in the redo history (a missing old image leaves a gap in attempt_no and is counted, never invented);
    only its image, hashes and redo reason are known: prompt, seed, model, QA and cost of old attempts were
    overwritten by the redo, so they stay NULL;
  - one 'current' attempt from the output row, numbered len(redo_reasons) + 1. Its cost_usd is the output's only
    when there was no redo (outputs.cost_usd adds up every attempt).
created_at is estimated: attempt 1 at the output's creation, attempt k at the time of the redo that produced it.
timings is {"backfilled": true}.

Resumable (outputs that already have attempts are skipped) and safe next to running workers: each output is
locked FOR UPDATE and re-checked inside its own transaction, the lock the pipeline takes before it appends.
"""

import argparse
import logging
import time
import uuid
from datetime import datetime

from sqlalchemy import exists, func, select

from app.ai import fingerprint
from app.core import storage
from app.db.models import Output, OutputAttempt
from app.db.session import sync_session

log = logging.getLogger("backfill_output_attempts")


def _parse_at(value) -> datetime | None:
    try:
        return datetime.fromisoformat(value) if isinstance(value, str) else None
    except ValueError:
        return None


def _hashes(key: str) -> tuple[str | None, int | None]:
    data = storage.get_bytes(key)
    try:
        return fingerprint.fingerprint(data)
    finally:
        del data


def attempts_for(out: Output, summary: dict) -> list[OutputAttempt]:
    """The attempt rows to create for one output (reads storage, writes nothing)."""
    history = [e for e in (out.redo_reasons or []) if isinstance(e, dict)]
    created = [out.created_at] + [_parse_at(e.get("at")) for e in history]  # created[k] = when attempt k+1 began
    rows: list[OutputAttempt] = []
    for i, entry in enumerate(history):
        key = entry.get("previous_key")
        if not key:
            summary["replaced_without_image"] += 1
            continue
        if storage.head(key) is None:
            summary["replaced_missing"] += 1
            continue
        sha, phash = _hashes(key)
        rows.append(
            OutputAttempt(
                output_id=out.id,
                attempt_no=i + 1,
                image_key=key,
                image_sha256=sha,
                image_phash=phash,
                outcome="replaced_by_redo",
                redo_reason=entry.get("reason"),
                timings={"backfilled": True},
                created_at=created[i] or out.created_at,
            )
        )
        summary["replaced"] += 1

    sha, phash = out.image_sha256, out.image_phash
    if sha is None:
        try:
            sha, phash = _hashes(out.image_key)
        except Exception:
            log.warning("output %s: current image unreadable, attempt recorded without hashes", out.id)
    rows.append(
        OutputAttempt(
            output_id=out.id,
            attempt_no=len(history) + 1,
            image_key=out.image_key,
            image_sha256=sha,
            image_phash=phash,
            qa_score=out.qa_score,
            qa_details=out.qa_details or {},
            prompt=out.prompt,
            prompt_version=(out.generation_meta or {}).get("prompt_version"),
            attempt_nonce=out.attempt_nonce,
            model=out.model,
            provider=out.provider,
            cost_usd=out.cost_usd if not history else None,
            outcome="current",
            timings={"backfilled": True},
            created_at=created[len(history)] or out.created_at,
        )
    )
    summary["current"] += 1
    return rows


def run(batch_size: int = 200, limit: int | None = None, dry_run: bool = False) -> dict:
    summary = {
        "outputs": 0,
        "current": 0,
        "replaced": 0,
        "replaced_missing": 0,
        "replaced_without_image": 0,
        "skipped_raced": 0,
        "errors": 0,
    }
    has_attempts = exists().where(OutputAttempt.output_id == Output.id)
    last_id: uuid.UUID | None = None
    started = time.monotonic()
    while limit is None or summary["outputs"] < limit:
        take = batch_size if limit is None else min(batch_size, limit - summary["outputs"])
        with sync_session() as db:
            q = select(Output.id).where(Output.image_key.is_not(None), ~has_attempts)
            if last_id is not None:
                q = q.where(Output.id > last_id)
            ids = db.scalars(q.order_by(Output.id).limit(take)).all()
        if not ids:
            break
        for oid in ids:
            last_id = oid
            summary["outputs"] += 1
            try:
                with sync_session() as db:  # one transaction per output: all its attempts or none
                    out = db.scalar(select(Output).where(Output.id == oid).with_for_update())
                    already = db.scalar(
                        select(func.count()).select_from(OutputAttempt).where(OutputAttempt.output_id == oid)
                    )
                    if out is None or out.image_key is None or already:  # a worker got there first
                        summary["skipped_raced"] += 1
                        continue
                    rows = attempts_for(out, summary)
                    if dry_run:
                        db.rollback()
                    else:
                        db.add_all(rows)
            except Exception:
                log.exception("output %s: attempts not created", oid)
                summary["errors"] += 1
        rate = summary["outputs"] / max(time.monotonic() - started, 1e-6)
        log.info("progress: %s (%.1f outputs/s)%s", summary, rate, " [dry run]" if dry_run else "")
    log.info("done: %s%s", summary, " [dry run: nothing written]" if dry_run else "")
    return summary


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--batch-size", type=int, default=200, help="outputs per progress line (default 200)")
    parser.add_argument("--limit", type=int, default=None, help="stop after this many outputs")
    parser.add_argument("--dry-run", action="store_true", help="read storage and count, write nothing")
    args = parser.parse_args(argv)
    if args.batch_size < 1 or (args.limit is not None and args.limit < 1):
        parser.error("--batch-size and --limit must be positive")
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    run(batch_size=args.batch_size, limit=args.limit, dry_run=args.dry_run)


if __name__ == "__main__":
    main()
