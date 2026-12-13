"""AWS S3 storage service using SigV4 pre-signed URLs for private bucket access."""

import os
import re

import boto3
from botocore.config import Config

_SAFE_FILENAME_RE = re.compile(r"[^A-Za-z0-9._-]+")


def sanitize_filename(filename: str) -> str:
    """Strip directory components and unsafe characters from an uploaded filename."""
    basename = os.path.basename(filename.replace("\\", "/")).strip()
    cleaned = _SAFE_FILENAME_RE.sub("_", basename).strip("._")
    if not cleaned:
        return "file"
    return cleaned[:80]


class S3StorageService:
    """Generates short-lived SigV4 pre-signed URLs and deletes objects in private AWS S3."""

    def __init__(
        self,
        bucket_name: str,
        region: str,
        aws_access_key_id: str,
        aws_secret_access_key: str,
    ) -> None:
        self.bucket_name = bucket_name
        self._client = boto3.client(
            "s3",
            region_name=region,
            endpoint_url=f"https://s3.{region}.amazonaws.com",
            aws_access_key_id=aws_access_key_id,
            aws_secret_access_key=aws_secret_access_key,
            config=Config(signature_version="s3v4"),
        )

    def generate_presigned_put_url(
        self, s3_key: str, content_type: str, expires_in: int = 300
    ) -> str:
        """Create a 5-minute pre-signed PUT URL bound to Content-Type."""
        return self._client.generate_presigned_url(
            ClientMethod="put_object",
            Params={
                "Bucket": self.bucket_name,
                "Key": s3_key,
                "ContentType": content_type,
            },
            ExpiresIn=expires_in,
        )

    def generate_presigned_get_url(self, s3_key: str, expires_in: int = 900) -> str:
        """Create a 15-minute pre-signed GET URL so the S3 bucket stays 100% private."""
        return self._client.generate_presigned_url(
            ClientMethod="get_object",
            Params={
                "Bucket": self.bucket_name,
                "Key": s3_key,
            },
            ExpiresIn=expires_in,
        )

    def delete_object(self, s3_key: str) -> None:
        """Delete an object from the private S3 bucket."""
        self._client.delete_object(Bucket=self.bucket_name, Key=s3_key)
