"""Accès au stockage objet MinIO (API S3)."""
from __future__ import annotations

import io

import boto3
import pandas as pd
from botocore.exceptions import ClientError

from sportdata.config import env

BUCKETS = ("referentiels", "lakehouse")


def s3_client():
    return boto3.client("s3", endpoint_url=env("S3_ENDPOINT", "http://localhost:9000"),
                        aws_access_key_id=env("S3_ACCESS_KEY"), aws_secret_access_key=env("S3_SECRET_KEY"),
                        region_name="us-east-1")


def ensure_buckets(client=None) -> None:
    client = client or s3_client()
    for bucket in BUCKETS:
        try:
            client.head_bucket(Bucket=bucket)
        except ClientError:
            client.create_bucket(Bucket=bucket)


def put_parquet(df: pd.DataFrame, bucket: str, key: str, client=None) -> None:
    buf = io.BytesIO()
    df.to_parquet(buf, index=False)
    (client or s3_client()).put_object(Bucket=bucket, Key=key, Body=buf.getvalue())


def get_parquet(bucket: str, key: str, client=None) -> pd.DataFrame:
    body = (client or s3_client()).get_object(Bucket=bucket, Key=key)["Body"].read()
    return pd.read_parquet(io.BytesIO(body))
