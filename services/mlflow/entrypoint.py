"""Start the MLflow tracking server after making sure its storage exists (idempotent, safe on every start):

- backend store: database MLFLOW_DB on the shared Postgres (created if missing; MLflow creates its own tables)
- artifact store: bucket MLFLOW_BUCKET on MinIO (created if missing), proxied by the server (--serve-artifacts),
  so clients only need the tracking URL, never storage credentials
"""

import os
import sys
import time

import boto3
import psycopg2
from botocore.exceptions import ClientError
from psycopg2 import sql

env = os.environ
DB, BUCKET = env["MLFLOW_DB"], env["MLFLOW_BUCKET"]
PG = {k: env[f"PG{k.upper()}"] for k in ("host", "port", "user", "password")}


def ensure_database() -> None:
    for _ in range(30):
        try:
            conn = psycopg2.connect(dbname="postgres", **PG)
            break
        except psycopg2.OperationalError:
            time.sleep(2)
    else:
        sys.exit("postgres not reachable")
    conn.autocommit = True  # CREATE DATABASE cannot run in a transaction
    with conn.cursor() as cur:
        cur.execute("SELECT 1 FROM pg_database WHERE datname = %s", (DB,))
        if cur.fetchone() is None:
            cur.execute(sql.SQL("CREATE DATABASE {}").format(sql.Identifier(DB)))
            print(f"created database {DB}", flush=True)
    conn.close()


def ensure_bucket() -> None:
    s3 = boto3.client("s3", endpoint_url=env["MLFLOW_S3_ENDPOINT_URL"])
    for _ in range(30):
        try:
            s3.head_bucket(Bucket=BUCKET)
            return
        except ClientError as exc:
            if exc.response["Error"]["Code"] in ("404", "NoSuchBucket"):
                s3.create_bucket(Bucket=BUCKET)
                print(f"created bucket {BUCKET}", flush=True)
                return
            raise
        except Exception:  # MinIO still starting
            time.sleep(2)
    sys.exit("minio not reachable")


ensure_database()
ensure_bucket()
backend = f"postgresql+psycopg2://{PG['user']}:{PG['password']}@{PG['host']}:{PG['port']}/{DB}"
os.execvp(
    "mlflow",
    [
        "mlflow", "server",
        "--backend-store-uri", backend,
        "--artifacts-destination", f"s3://{BUCKET}",
        "--serve-artifacts",
        "--host", "0.0.0.0",
        "--port", "5000",
        "--workers", "1",
        # MLflow 3 rejects unknown Host headers: the UI via the host port, the backend containers by service name
        "--allowed-hosts", env["MLFLOW_ALLOWED_HOSTS"],
    ],
)  # fmt: skip
