"""Finish garments whose back photo was stored but never analysed, because a stale worker ran the analysis
(2026-12-29): more than one source_key, status ready, no "view" in garment_json.

    docker compose exec worker python -m app.scripts.backfill_back_views [--dry-run]

Runs only the missing back-photo step of the analysis (clean, moderate, store) and merges its fields into
garment_json. A full re-analysis would replace garment_json and drop the details the customer confirmed.
A back photo that is refused or cannot be read is logged and the garment left as it is (its front still works).
Safe to run again: repaired garments are no longer selected.
"""

import argparse
import logging

from sqlalchemy import func, select, update

from app.db.models import Apparel
from app.db.session import sync_session
from app.workers.pipeline import BackPhotoRejected, back_view_fields

log = logging.getLogger("backfill_back_views")

UNFINISHED = (
    Apparel.status == "ready",
    func.jsonb_array_length(Apparel.source_keys) > 1,
    ~Apparel.Apparel_json.has_key("view"),
)


def run(dry_run: bool = False) -> dict:
    summary = {"found": 0, "repaired": 0, "rejected": 0, "errors": 0, "raced": 0}
    with sync_session() as db:
        rows = db.execute(select(Apparel.id, Apparel.source_keys).where(*UNFINISHED)).all()
    for gid, keys in rows:
        summary["found"] += 1
        if dry_run:
            log.info("garment %s would be repaired", gid)
            continue
        try:
            fields = back_view_fields(keys[1])
        except BackPhotoRejected as exc:
            log.warning("garment %s: back photo rejected (%s)", gid, exc)
            summary["rejected"] += 1
            continue
        except Exception:
            log.exception("garment %s: could not process the back photo", gid)
            summary["errors"] += 1
            continue
        with sync_session() as db:  # merged in SQL and only if still unfinished
            res = db.execute(
                update(Apparel)
                .where(Apparel.id == gid, Apparel.source_keys == keys, *UNFINISHED)
                .values(Apparel_json=Apparel.Apparel_json.concat(fields))
                .execution_options(synchronize_session=False)
            )
        summary["repaired" if res.rowcount else "raced"] += 1
    log.info("done: %s%s", summary, " [dry run: nothing written]" if dry_run else "")
    return summary


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--dry-run", action="store_true", help="list the garments, write nothing")
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    run(dry_run=args.dry_run)


if __name__ == "__main__":
    main()
