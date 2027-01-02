"""Measure persisted worker latency without running inference or querying image contents."""
import json

from sqlalchemy import select

from app.db.models import Apparel
from app.db.session import sync_session
from app.scripts.benchmark_garments import metrics


def main():
    with sync_session() as db:
        data = db.scalars(select(Apparel.Apparel_json).where(
            Apparel.Apparel_json["timings"]["total_ms"].astext.is_not(None))).all()
    rows = [{"latency_ms": d["timings"]["total_ms"], "expected_supported": False,
             "expected_category": "unlabelled", "expected_subcategory": None,
             "category": "unlabelled", "subcategory": None, "status": "unlabelled", "can_proceed": False}
            for d in data]
    report = metrics(rows)
    classified = [{**r, "latency_ms": d["timings"]["classification_ms"]} for r, d in zip(rows, data, strict=False)
                  if "classification_ms" in d["timings"]]
    classification = metrics(classified)
    print(json.dumps({"sample_count": len(rows), **{k: report[k] for k in ("average_ms", "p50_ms", "p95_ms")},
                      "classification": {"sample_count": len(classified), **{k: classification[k]
                          for k in ("average_ms", "p50_ms", "p95_ms")}},
                      "scope": "worker time only; includes cache hits; excludes upload and queue latency"}, indent=2))


if __name__ == "__main__":
    main()
