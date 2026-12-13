"""Standard-library unit tests for the SnapVault AWS Lambda processor."""

import hashlib
import hmac
import io
import json
import os
import struct
import sys
import types
import unittest
from unittest.mock import MagicMock, patch

# Provide a lightweight boto3 stub when running unit tests without AWS SDK installed
if "boto3" not in sys.modules:
    sys.modules["boto3"] = types.SimpleNamespace(client=MagicMock())

import handler  # noqa: E402


def _make_png_bytes(width: int, height: int) -> bytes:
    ihdr = struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)
    return b"\x89PNG\r\n\x1a\n" + struct.pack(">I", 13) + b"IHDR" + ihdr + b"\x00\x00\x00\x00"


def _make_gif_bytes(width: int, height: int) -> bytes:
    return b"GIF89a" + struct.pack("<HH", width, height) + b"\x00\x00\x00"


def _make_jpeg_bytes(width: int, height: int) -> bytes:
    # SOI + APP0 (length 4) + SOF0 (length 11, precision 8, height, width) + EOI
    app0 = b"\xff\xe0\x00\x04\x00\x00"
    sof0 = b"\xff\xc0\x00\x0b\x08" + struct.pack(">HH", height, width) + b"\x01\x01\x11\x00"
    return b"\xff\xd8" + app0 + sof0 + b"\xff\xd9"


class ProcessorHandlerTests(unittest.TestCase):
    def setUp(self) -> None:
        handler._cached_webhook_secret = None

    def test_extract_image_dimensions(self) -> None:
        self.assertEqual(handler.extract_image_dimensions(_make_png_bytes(800, 600), "image/png"), (800, 600))
        self.assertEqual(handler.extract_image_dimensions(_make_gif_bytes(320, 240), "image/gif"), (320, 240))
        self.assertEqual(handler.extract_image_dimensions(_make_jpeg_bytes(1280, 720), "image/jpeg"), (1280, 720))
        self.assertEqual(handler.extract_image_dimensions(b"%PDF-1.7", "application/pdf"), (None, None))

    def test_sign_payload_matches_hmac_sha256(self) -> None:
        body = b'{"hello":"world"}'
        secret = "test-secret"
        expected = "sha256=" + hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()
        self.assertEqual(handler.sign_payload(body, secret), expected)

    def test_lambda_handler_processes_s3_event_and_notifies_azure(self) -> None:
        png_bytes = _make_png_bytes(640, 480)
        expected_sha256 = hashlib.sha256(png_bytes).hexdigest()

        mock_s3 = MagicMock()
        mock_s3.get_object.return_value = {
            "Body": io.BytesIO(png_bytes),
            "ContentType": "image/png",
        }
        mock_secrets = MagicMock()
        mock_secrets.get_secret_value.return_value = {"SecretString": "shared-webhook-secret"}

        def fake_boto_client(service_name: str):
            return mock_s3 if service_name == "s3" else mock_secrets

        captured_requests: list[object] = []

        class FakeResponse:
            def __enter__(self):
                return self

            def __exit__(self, exc_type, exc, tb):
                return False

            def getcode(self) -> int:
                return 200

        def fake_urlopen(req, timeout=15):
            captured_requests.append(req)
            return FakeResponse()

        event = {
            "Records": [
                {
                    "s3": {
                        "bucket": {"name": "snapvault-media-test"},
                        "object": {"key": "uploads/user1/item1/my+photo%201.png"},
                    }
                },
                {
                    "s3": {
                        "bucket": {"name": "snapvault-media-test"},
                        "object": {"key": "other/ignore.txt"},
                    }
                },
            ]
        }

        with (
            patch.dict(
                os.environ,
                {
                    "AZURE_CALLBACK_URL": "https://api.example.com/api/webhooks/processed",
                    "WEBHOOK_SECRET_ARN": "arn:aws:secretsmanager:eu-central-1:123456789012:secret:test",
                },
            ),
            patch.object(handler.boto3, "client", side_effect=fake_boto_client),
            patch.object(handler.urllib.request, "urlopen", side_effect=fake_urlopen),
        ):
            result = handler.lambda_handler(event, None)

        self.assertEqual(result["processed_count"], 1)
        self.assertEqual(result["skipped_count"], 1)
        mock_s3.get_object.assert_called_once_with(
            Bucket="snapvault-media-test",
            Key="uploads/user1/item1/my photo 1.png",
        )
        self.assertEqual(len(captured_requests), 1)
        req = captured_requests[0]
        sent_body = json.loads(req.data.decode("utf-8"))
        self.assertEqual(sent_body["s3_key"], "uploads/user1/item1/my photo 1.png")
        self.assertEqual(sent_body["size_bytes"], len(png_bytes))
        self.assertEqual(sent_body["sha256"], expected_sha256)
        self.assertEqual(sent_body["width"], 640)
        self.assertEqual(sent_body["height"], 480)
        self.assertEqual(
            req.headers["X-snapvault-signature"],
            handler.sign_payload(req.data, "shared-webhook-secret"),
        )


if __name__ == "__main__":
    unittest.main()
