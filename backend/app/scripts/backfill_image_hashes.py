"""Fill outputs.image_sha256 / image_phash for outputs stored before migration 0009 (new outputs get both at write time
in app.workers.pipeline).

    python -m app.scripts.backfill_image_hashes [--batch-size 200] [--limit N] [--dry-run]
    docker compose exec worker python -m app.scripts.backfill_image_hashes

Resumable: it only ever selects rows whose image_sha256 is still NULL, so stopping it and starting again carries on
where it stopped. Within a run it walks ids in order (keyset), so an object that cannot be read is logged, skipped and
left NULL for the next run instead of being retried forever. One image is held in memory at a time. The update is a
compare-and-set on image_key: if a redo replaced the image meanwhile, the stale hash is not written.
"""

import argparse
import logging
import time
import uuid

from sqlalchemy import select, update

from app.ai import fingerprint
from app.core import storage
from app.db.models import Output
from app.db.session import sync_session

log = logging.getLogger("backfill_image_hashes")


def run(batch_size: int = 200, limit: int | None = None, dry_run: bool = False) -> dict:
    summary = {"seen": 0, "hashed": 0, "missing": 0, "errors": 0, "raced": 0}
    last_id: uuid.UUID | None = None
    started = time.monotonic()
    while limit is None or summary["seen"] < limit:
        take = batch_size if limit is None else min(batch_size, limit - summary["seen"])
        with sync_session() as db:
            q = select(Output.id, Output.image_key).where(Output.image_sha256.is_(None), Output.image_key.is_not(None))
            if last_id is not None:
                q = q.where(Output.id > last_id)
            batch = db.execute(q.order_by(Output.id).limit(take)).all()
        if not batch:
            break
        hashed: list[tuple[uuid.UUID, str, str, int]] = []
        for oid, key in batch:
            summary["seen"] += 1
            last_id = oid
            try:
                data = storage.get_bytes(key)
            except storage.internal.exceptions.NoSuchKey:
                log.warning("output %s: object missing in storage", oid)
                summary["missing"] += 1
                continue
            except Exception:
                log.exception("output %s: could not read object", oid)
                summary["errors"] += 1
                continue
            try:
                sha, phash = fingerprint.fingerprint(data)
            except Exception:
                log.exception("output %s: could not hash image", oid)
                summary["errors"] += 1
                continue
            finally:
                del data
            hashed.append((oid, key, sha, phash))
        if not dry_run and hashed:
            with sync_session() as db:  # one commit per batch
                for oid, key, sha, phash in hashed:
                    res = db.execute(
                        update(Output)
                        .where(Output.id == oid, Output.image_key == key, Output.image_sha256.is_(None))
                        .values(image_sha256=sha, image_phash=phash)
                        .execution_options(synchronize_session=False)
                    )
                    summary["raced"] += 1 - res.rowcount
                    summary["hashed"] += res.rowcount
        elif dry_run:
            summary["hashed"] += len(hashed)
        rate = summary["seen"] / max(time.monotonic() - started, 1e-6)
        log.info("progress: %s (%.1f outputs/s)%s", summary, rate, " [dry run]" if dry_run else "")
    log.info("done: %s%s", summary, " [dry run: nothing written]" if dry_run else "")
    return summary


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--batch-size", type=int, default=200, help="rows per commit (default 200)")
    parser.add_argument("--limit", type=int, default=None, help="stop after this many outputs")
    parser.add_argument("--dry-run", action="store_true", help="read and hash, write nothing")
    args = parser.parse_args(argv)
    if args.batch_size < 1 or (args.limit is not None and args.limit < 1):
        parser.error("--batch-size and --limit must be positive")
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    run(batch_size=args.batch_size, limit=args.limit, dry_run=args.dry_run)


if __name__ == "__main__":
    main()
