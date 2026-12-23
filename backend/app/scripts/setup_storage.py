"""Create the storage bucket and allow browser uploads (CORS). Works with any S3-compatible server
(MinIO forks, SeaweedFS, Cloudflare R2). Safe to run on every deploy."""

import time

from botocore.exceptions import ClientError, EndpointConnectionError

from app.core import storage
from app.core.config import settings


def main(retries: int = 30) -> None:
    s3 = storage.internal
    for attempt in range(retries):
        try:
            s3.list_buckets()
            break
        except (EndpointConnectionError, ClientError) as exc:
            if attempt == retries - 1:
                raise SystemExit(f"storage not reachable at {settings.s3_endpoint_internal}: {exc}") from exc
            print("waiting for storage...")
            time.sleep(2)

    try:
        s3.create_bucket(Bucket=settings.s3_bucket)
        print(f"created bucket {settings.s3_bucket}")
    except ClientError as exc:
        if exc.response["Error"]["Code"] not in ("BucketAlreadyOwnedByYou", "BucketAlreadyExists"):
            raise
        print(f"bucket {settings.s3_bucket} already exists")

    try:
        s3.put_bucket_cors(
            Bucket=settings.s3_bucket,
            CORSConfiguration={
                "CORSRules": [
                    {
                        "AllowedOrigins": settings.cors_origin_list,
                        "AllowedMethods": ["GET", "PUT", "HEAD"],
                        # Browser direct uploads send only Content-Type (it is part of the presigned signature)
                        "AllowedHeaders": ["Content-Type"],
                        "ExposeHeaders": ["ETag"],
                        "MaxAgeSeconds": 3600,
                    }
                ]
            },
        )
        print("bucket CORS set")
    except ClientError as exc:
        # Some servers (e.g. MinIO builds) allow all origins by default and reject per-bucket CORS
        print(f"bucket CORS not set ({exc.response['Error']['Code']}); relying on server default")


if __name__ == "__main__":
    main()
