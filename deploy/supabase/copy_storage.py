"""Copy ShowPic's MinIO bucket to private Supabase Storage and verify its contents."""

import argparse
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from hashlib import sha256
from urllib.parse import urlsplit

import boto3
from botocore.config import Config
from botocore.exceptions import ClientError
from dotenv import dotenv_values
from sqlalchemy import text

from app.core import storage
from app.db.session import sync_session


def private_bucket(bucket):
    with sync_session() as db:
        return db.execute(
            text("SELECT NOT public FROM storage.buckets WHERE id = :id"), {"id": bucket}
        ).scalar_one_or_none()


def object_names(client, bucket):
    return {
        item["Key"]
        for page in client.get_paginator("list_objects_v2").paginate(Bucket=bucket)
        for item in page.get("Contents", [])
    }


def read_object(client, bucket, key):
    response = client.get_object(Bucket=bucket, Key=key)
    with closing(response["Body"]) as stream:
        return stream.read(), response


def copy_object(client, bucket, key, existing, verify_only):
    body, source = read_object(storage.internal, bucket, key)
    if key not in existing:
        if verify_only:
            raise RuntimeError(f"Destination is missing {key}")
        attributes = {
            field: source[field]
            for field in ("ContentType", "CacheControl", "ContentDisposition", "ContentEncoding",
                          "ContentLanguage", "Expires", "Metadata")
            if source.get(field)
        }
        client.put_object(Bucket=bucket, Key=key, Body=body, **attributes)
    copied, target = read_object(client, bucket, key)
    if sha256(copied).digest() != sha256(body).digest() or target.get("ContentType") != source.get("ContentType"):
        raise RuntimeError(f"Destination content differs for {key}")
    return len(body)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--env-file", required=True)
    parser.add_argument("--verify-only", action="store_true")
    args = parser.parse_args()
    env = dotenv_values(args.env_file)
    endpoint = urlsplit(env["SUPABASE_S3_ENDPOINT"])
    project_host = urlsplit(env["SUPABASE_URL"]).hostname
    if not project_host or not project_host.endswith(".supabase.co"):
        raise RuntimeError("Expected the canonical Supabase project URL")
    storage_host = project_host.removesuffix(".supabase.co") + ".storage.supabase.co"
    if (endpoint.scheme != "https" or endpoint.hostname not in {project_host, storage_host}
            or endpoint.path.rstrip("/") != "/storage/v1/s3"):
        raise RuntimeError("The S3 endpoint does not belong to the configured Supabase project")
    if urlsplit(storage.settings.s3_endpoint_internal).hostname != "minio":
        raise RuntimeError("Run from the local MinIO configuration")
    client = boto3.client(
        "s3",
        endpoint_url=endpoint.geturl(),
        region_name=env["SUPABASE_S3_REGION"],
        aws_access_key_id=env["SUPABASE_S3_ACCESS_KEY"],
        aws_secret_access_key=env["SUPABASE_S3_SECRET_KEY"],
        config=Config(signature_version="s3v4", s3={"addressing_style": "path"}),
    )
    bucket = storage.settings.s3_bucket
    if private_bucket(bucket) is None and not args.verify_only:
        try:
            client.create_bucket(Bucket=bucket)
        except ClientError as exc:
            if exc.response["Error"]["Code"] != "BucketAlreadyOwnedByYou":
                raise
    if private_bucket(bucket) is not True:
        raise RuntimeError("Destination bucket must exist and be private")
    existing = object_names(client, bucket)
    keys = sorted(object_names(storage.internal, bucket))
    with ThreadPoolExecutor(max_workers=4) as pool:
        futures = [pool.submit(copy_object, client, bucket, key, existing, args.verify_only) for key in keys]
        byte_count = sum(future.result() for future in futures)
    print(f"Verified {len(keys)} objects ({byte_count} bytes) in private Supabase Storage")


if __name__ == "__main__":
    main()
