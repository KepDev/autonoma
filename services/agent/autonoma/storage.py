"""Evidence storage abstraction: local disk (default) or S3/R2 when configured.

Uploaded objects are addressed by a key like '<run_id>/shots/step_00.png'.
`put_file` returns a reference stored in the DB; `url` yields a browsable link
(presigned for S3, a file path for local).
"""
from __future__ import annotations

import os


class LocalStorage:
    name = "local"

    def put_file(self, local_path: str, key: str) -> str:
        return local_path  # already on disk; the path is the reference

    def url(self, ref: str) -> str:
        return ref


class S3Storage:
    name = "s3"

    def __init__(self, endpoint: str, bucket: str, access_key: str, secret_key: str) -> None:
        import boto3

        self.bucket = bucket
        self._s3 = boto3.client(
            "s3",
            endpoint_url=endpoint or None,
            aws_access_key_id=access_key,
            aws_secret_access_key=secret_key,
        )

    def _ensure_bucket(self) -> None:
        try:
            self._s3.head_bucket(Bucket=self.bucket)
        except Exception:
            self._s3.create_bucket(Bucket=self.bucket)

    def put_file(self, local_path: str, key: str) -> str:
        self._ensure_bucket()
        self._s3.upload_file(local_path, self.bucket, key)
        return f"s3://{self.bucket}/{key}"

    def url(self, ref: str, expires: int = 3600) -> str:
        key = ref.split(f"s3://{self.bucket}/", 1)[-1]
        return self._s3.generate_presigned_url(
            "get_object", Params={"Bucket": self.bucket, "Key": key}, ExpiresIn=expires
        )


def get_storage():
    """Pick S3/R2 when an endpoint+bucket+creds are present, else local disk."""
    endpoint = os.getenv("S3_ENDPOINT", "")
    bucket = os.getenv("S3_BUCKET", "")
    access = os.getenv("S3_ACCESS_KEY", "")
    secret = os.getenv("S3_SECRET_KEY", "")
    if bucket and access and secret:
        return S3Storage(endpoint, bucket, access, secret)
    return LocalStorage()
