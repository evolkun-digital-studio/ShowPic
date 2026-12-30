"""Brief read-only check of the existing session pool limit, capped at sixteen clients."""
import json
import os

import psycopg


def main():
    raw = os.environ["DATABASE_URL"].split("://", 1)[1].split("?", 1)[0]
    connections = []
    try:
        for _ in range(16):
            try:
                conn = psycopg.connect("postgresql://" + raw + "?sslmode=require", autocommit=True,
                                       connect_timeout=8, options="-c default_transaction_read_only=on")
                connections.append(conn)
                assert conn.execute("SELECT 1").fetchone() == (1,)
            except psycopg.Error as exc:
                message = str(exc).lower()
                reason = ("capacity rejection" if any(s in message for s in
                          ("maxclientsinsessionmode", "max clients", "too many clients", "remaining connection slots"))
                          else "connection timeout" if "timeout" in message else "other connection failure")
                print(json.dumps({"accepted_clients": len(connections), "attempted_client": len(connections)+1,
                                  "exception": type(exc).__name__, "sqlstate": exc.sqlstate,
                                  "reason": reason}), flush=True)
                break
        else:
            print(json.dumps({"accepted_clients": len(connections), "limit": "at least 16; not inferred"}))
    finally:
        for conn in connections:
            conn.close()
        print(json.dumps({"probe_clients_closed": len(connections)}), flush=True)


if __name__ == "__main__":
    main()
