from __future__ import annotations

import os

import boto3
from botocore.exceptions import ClientError


def main() -> None:
    client = boto3.client(
        "s3", endpoint_url=os.getenv("MINIO_ENDPOINT", "http://minio:9000"),
        aws_access_key_id=os.getenv("MINIO_ROOT_USER", "minioadmin"),
        aws_secret_access_key=os.getenv("MINIO_ROOT_PASSWORD", "minioadmin"),
        region_name="us-east-1",
    )
    bucket = os.getenv("MINIO_BUCKET", "openlake")
    try:
        client.head_bucket(Bucket=bucket)
    except ClientError as exc:
        if exc.response["Error"]["Code"] not in {"404", "NoSuchBucket"}:
            raise
        client.create_bucket(Bucket=bucket)
    print(f"MinIO bucket '{bucket}' is ready.")


if __name__ == "__main__":
    main()
