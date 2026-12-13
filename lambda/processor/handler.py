"""AWS Lambda event-driven processor for private S3 uploads (pure Python 3.12)."""

import hashlib
import hmac
import json
import logging
import os
import struct
import urllib.parse
import urllib.request
from typing import Any

import boto3

logger = logging.getLogger(__name__)
logger.setLevel(logging.INFO)

_cached_webhook_secret: str | None = None


def extract_image_dimensions(data: bytes, content_type: str) -> tuple[int | None, int | None]:
    """Parse width and height for PNG, GIF, JPEG, and WebP using only stdlib."""
    ctype = content_type.lower()

    # PNG: 8-byte signature + IHDR chunk (width/height at bytes 16..24)
    if (ctype == "image/png" or data.startswith(b"\x89PNG\r\n\x1a\n")) and len(data) >= 24:
        width, height = struct.unpack(">II", data[16:24])
        return width, height

    # GIF: GIF87a / GIF89a header (little-endian uint16 width/height at bytes 6..10)
    if (ctype == "image/gif" or data[:6] in (b"GIF87a", b"GIF89a")) and len(data) >= 10:
        width, height = struct.unpack("<HH", data[6:10])
        return width, height

    # WebP: RIFF....WEBP followed by VP8 / VP8L / VP8X chunk
    if (ctype == "image/webp" or (data[:4] == b"RIFF" and data[8:12] == b"WEBP")) and len(data) >= 30:
        chunk_type = data[12:16]
        if chunk_type == b"VP8X" and len(data) >= 30:
            width = 1 + int.from_bytes(data[24:27], "little")
            height = 1 + int.from_bytes(data[27:30], "little")
            return width, height
        if chunk_type == b"VP8L" and len(data) >= 25:
            bits = int.from_bytes(data[21:25], "little")
            width = (bits & 0x3FFF) + 1
            height = ((bits >> 14) & 0x3FFF) + 1
            return width, height
        if chunk_type == b"VP8 " and len(data) >= 30 and data[23:26] == b"\x9d\x01\x2a":
            width, height = struct.unpack("<HH", data[26:30])
            return width & 0x3FFF, height & 0x3FFF

    # JPEG: scan SOF markers (0xFFC0..0xFFC3, 0xFFC5..0xFFC7, 0xFFC9..0xFFCB, 0xFFCD..0xFFCF)
    if ctype in ("image/jpeg", "image/jpg") or data.startswith(b"\xff\xd8"):
        idx = 2
        length = len(data)
        sof_markers = {
            0xC0, 0xC1, 0xC2, 0xC3,
            0xC5, 0xC6, 0xC7,
            0xC9, 0xCA, 0xCB,
            0xCD, 0xCE, 0xCF,
        }
        while idx + 4 < length:
            if data[idx] != 0xFF:
                idx += 1
                continue
            while idx < length and data[idx] == 0xFF:
                idx += 1
            if idx >= length:
                break
            marker = data[idx]
            idx += 1
            if marker in (0xD8, 0xD9, 0x00) or 0xD0 <= marker <= 0xD7:
                continue
            if idx + 2 > length:
                break
            seg_len = struct.unpack(">H", data[idx : idx + 2])[0]
            if marker in sof_markers and idx + 7 <= length:
                height, width = struct.unpack(">HH", data[idx + 3 : idx + 7])
                return width, height
            if seg_len < 2:
                break
            idx += seg_len

    return None, None


def get_webhook_secret(secrets_client: Any | None = None) -> str:
    """Fetch and cache the shared HMAC webhook secret from AWS Secrets Manager."""
    global _cached_webhook_secret
    if _cached_webhook_secret:
        return _cached_webhook_secret

    secret_arn = os.environ.get("WEBHOOK_SECRET_ARN", "").strip()
    if not secret_arn:
        raise RuntimeError("WEBHOOK_SECRET_ARN environment variable is not set")

    client = secrets_client or boto3.client("secretsmanager")
    response = client.get_secret_value(SecretId=secret_arn)
    secret_value = response.get("SecretString", "")
    if not secret_value:
        raise RuntimeError("AWS Secrets Manager returned an empty SecretString")

    _cached_webhook_secret = secret_value
    return secret_value


def sign_payload(body: bytes, secret: str) -> str:
    """Create X-SnapVault-Signature header value."""
    digest = hmac.new(secret.encode("utf-8"), body, hashlib.sha256).hexdigest()
    return f"sha256={digest}"


def post_callback(callback_url: str, payload: dict[str, Any], secret: str) -> int:
    """POST processed metadata to the Azure Container Apps webhook endpoint."""
    body = json.dumps(payload, separators=(",", ":")).encode("utf-8")
    signature = sign_payload(body, secret)

    req = urllib.request.Request(
        url=callback_url,
        data=body,
        method="POST",
        headers={
            "Content-Type": "application/json",
            "X-SnapVault-Signature": signature,
            "User-Agent": "SnapVault-AWS-Lambda/1.0",
        },
    )
    with urllib.request.urlopen(req, timeout=15) as resp:
        status_code = resp.getcode()
        if not (200 <= status_code < 300):
            raise RuntimeError(f"Azure callback failed with HTTP {status_code}")
        return status_code


def lambda_handler(event: dict[str, Any], context: Any) -> dict[str, Any]:
    """Handle S3 ObjectCreated events, compute metadata, and notify Azure API."""
    callback_url = os.environ.get("AZURE_CALLBACK_URL", "").strip()
    s3_client = boto3.client("s3")
    secrets_client = boto3.client("secretsmanager")

    processed: list[dict[str, Any]] = []
    skipped: list[str] = []

    for record in event.get("Records", []):
        bucket = record["s3"]["bucket"]["name"]
        raw_key = record["s3"]["object"]["key"]
        s3_key = urllib.parse.unquote_plus(raw_key)

        if not s3_key.startswith("uploads/"):
            logger.info("Skipping non-upload key: %s", s3_key)
            skipped.append(s3_key)
            continue

        obj = s3_client.get_object(Bucket=bucket, Key=s3_key)
        data = obj["Body"].read()
        content_type = obj.get("ContentType") or "application/octet-stream"
        size_bytes = len(data)
        sha256_hex = hashlib.sha256(data).hexdigest()
        width, height = extract_image_dimensions(data, content_type)

        payload = {
            "s3_key": s3_key,
            "size_bytes": size_bytes,
            "content_type": content_type,
            "sha256": sha256_hex,
            "width": width,
            "height": height,
        }

        if not callback_url:
            logger.warning(
                "AZURE_CALLBACK_URL is empty; skipping Azure webhook notification for %s",
                s3_key,
            )
            processed.append({**payload, "callback_status": "skipped_no_url"})
            continue

        secret = get_webhook_secret(secrets_client=secrets_client)
        status_code = post_callback(callback_url, payload, secret)
        logger.info("Notified Azure API (%s) for key %s", status_code, s3_key)
        processed.append({**payload, "callback_status": status_code})

    return {
        "processed_count": len(processed),
        "skipped_count": len(skipped),
        "processed": processed,
    }
