"""Presigned URLs for evidence stored in S3/R2 (the agent uploads, the API serves)."""
from __future__ import annotations

from app.core.config import settings


class S3NotConfigured(Exception):
    pass


def presign(ref: str, expires: int = 3600) -> str:
    """Return a time-limited URL for an `s3://<bucket>/<key>` reference.

    Only the configured bucket is ever signed, so a crafted reference can't be used
    to mint URLs for other buckets."""
    if not (settings.s3_bucket and settings.s3_access_key and settings.s3_secret_key):
        raise S3NotConfigured("S3 is not configured")
    prefix = f"s3://{settings.s3_bucket}/"
    if not ref.startswith(prefix) or ".." in ref[len(prefix):]:
        raise S3NotConfigured("reference does not belong to the configured bucket")
    import boto3  # lazy: only needed when S3 is used
    from botocore.config import Config

    client = boto3.client(
        "s3",
        endpoint_url=settings.s3_endpoint or None,
        aws_access_key_id=settings.s3_access_key,
        aws_secret_access_key=settings.s3_secret_key,
        region_name=settings.s3_region,
        config=Config(signature_version="s3v4"),   # required by R2 and current S3
    )
    return client.generate_presigned_url(
        "get_object", Params={"Bucket": settings.s3_bucket, "Key": ref[len(prefix):]},
        ExpiresIn=expires)
