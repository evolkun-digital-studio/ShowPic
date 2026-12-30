"""Bounded read-only latency probe; no capacity flood and no dashboard writes."""
import json
import os
import time

import psycopg
from sqlalchemy import create_engine, text


def stats(values):
    values = sorted(values)
    return {"n": len(values), **{key: round(values[min(int(len(values)*q), len(values)-1)], 2)
                                for key, q in (("p50", .5), ("p95", .95), ("p99", .99))}}


def main():
    raw = os.environ["DATABASE_URL"].split("://", 1)[1].split("?", 1)[0]
    url = "postgresql+psycopg://" + raw + "?sslmode=require"
    engine = create_engine(url, pool_size=1, max_overflow=0, pool_pre_ping=True,
                           connect_args={"options": "-c default_transaction_read_only=on", "prepare_threshold": None})
    elapsed, query = [], []
    for _ in range(51):
        t = time.perf_counter()
        with engine.connect() as conn:
            elapsed.append((time.perf_counter()-t)*1000)
            t = time.perf_counter()
            assert conn.execute(text("SELECT 1")).scalar_one() == 1
            query.append((time.perf_counter()-t)*1000)
    print(json.dumps({"cold_checkout_ms": round(elapsed[0],2), "warm_checkout_including_pre_ping_ms": stats(elapsed[1:]),
                      "select_round_trip_ms": stats(query[1:]), "pool_size": 1, "concurrency": 1}))
    engine.dispose()
    with psycopg.connect("postgresql://" + raw + "?sslmode=require", autocommit=True,
                          options="-c default_transaction_read_only=on") as conn:
        row = conn.execute("select count(*),max(now()-xact_start) from pg_stat_activity where state='idle in transaction'").fetchone()
        print(json.dumps({"idle_in_transaction": row[0], "oldest": str(row[1])}))


if __name__ == "__main__":
    main()
