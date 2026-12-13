"""Unit tests for the SnapVault FastAPI backend."""

import hashlib
import hmac
import json
from datetime import UTC, datetime

from app.auth import get_current_user, get_settings
from app.config import Settings
from app.main import app, get_repo, get_storage
from app.models import UserPrincipal
from app.storage import sanitize_filename
from fastapi.testclient import TestClient


class InMemoryRepo:
    """Fake Cosmos DB repository for deterministic unit testing."""

    def __init__(self) -> None:
        self.items: dict[tuple[str, str], dict] = {}

    def create_item(self, doc: dict) -> dict:
        self.items[(doc["owner_id"], doc["id"])] = dict(doc)
        return dict(doc)

    def list_items_by_owner(self, owner_id: str) -> list[dict]:
        matching = [dict(v) for (oid, _), v in self.items.items() if oid == owner_id]
        return sorted(matching, key=lambda d: d["created_at"], reverse=True)

    def get_item(self, item_id: str, owner_id: str) -> dict | None:
        doc = self.items.get((owner_id, item_id))
        return dict(doc) if doc else None

    def update_processed_metadata(self, item_id: str, owner_id: str, metadata: dict) -> dict | None:
        doc = self.items.get((owner_id, item_id))
        if doc is None:
            return None
        doc.update(
            {
                "status": "READY",
                "size_bytes": metadata["size_bytes"],
                "content_type": metadata["content_type"],
                "sha256": metadata["sha256"],
                "width": metadata.get("width"),
                "height": metadata.get("height"),
                "processed_at": datetime.now(UTC).isoformat(),
            }
        )
        return dict(doc)

    def delete_item(self, item_id: str, owner_id: str) -> bool:
        return self.items.pop((owner_id, item_id), None) is not None


class FakeStorage:
    """Fake S3 storage service recording generated URLs and deletions."""

    def __init__(self) -> None:
        self.deleted_keys: list[str] = []

    def generate_presigned_put_url(
        self, s3_key: str, content_type: str, expires_in: int = 300
    ) -> str:
        return f"https://s3.eu-central-1.amazonaws.com/fake-bucket/{s3_key}?put=1"

    def generate_presigned_get_url(self, s3_key: str, expires_in: int = 900) -> str:
        return f"https://s3.eu-central-1.amazonaws.com/fake-bucket/{s3_key}?get=1"

    def delete_object(self, s3_key: str) -> None:
        self.deleted_keys.append(s3_key)


def _setup_client() -> tuple[TestClient, InMemoryRepo, FakeStorage]:
    repo = InMemoryRepo()
    storage = FakeStorage()
    test_user = UserPrincipal(oid="user-oid-123", name="Ali Karol", email="ali@example.edu")
    test_settings = Settings(
        entra_tenant_id="tenant-123",
        entra_client_id="client-123",
        webhook_secret="super-secret-webhook-key",
    )

    app.dependency_overrides[get_current_user] = lambda: test_user
    app.dependency_overrides[get_repo] = lambda: repo
    app.dependency_overrides[get_storage] = lambda: storage
    app.dependency_overrides[get_settings] = lambda: test_settings
    return TestClient(app), repo, storage


def test_health_and_me() -> None:
    client, _, _ = _setup_client()
    try:
        health_res = client.get("/health")
        assert health_res.status_code == 200
        assert health_res.json()["status"] == "ok"

        me_res = client.get("/api/me")
        assert me_res.status_code == 200
        assert me_res.json()["oid"] == "user-oid-123"
    finally:
        app.dependency_overrides.clear()


def test_upload_url_validation() -> None:
    client, _, _ = _setup_client()
    try:
        bad_mime = client.post(
            "/api/items/upload-url",
            json={
                "title": "Script",
                "filename": "run.sh",
                "content_type": "application/x-sh",
                "size_bytes": 100,
            },
        )
        assert bad_mime.status_code == 422

        too_large = client.post(
            "/api/items/upload-url",
            json={
                "title": "Huge File",
                "filename": "big.png",
                "content_type": "image/png",
                "size_bytes": 20_000_000,
            },
        )
        assert too_large.status_code == 422
    finally:
        app.dependency_overrides.clear()


def test_full_upload_webhook_list_delete_flow() -> None:
    client, repo, storage = _setup_client()
    try:
        create_res = client.post(
            "/api/items/upload-url",
            json={
                "title": "Campus Sunset",
                "description": "Taken from engineering building",
                "filename": "../sunset photo.png",
                "content_type": "image/png",
                "size_bytes": 2048,
            },
        )
        assert create_res.status_code == 201
        body = create_res.json()
        item_id = body["item"]["id"]
        s3_key = body["item"]["s3_key"]
        assert body["item"]["status"] == "PROCESSING"
        assert body["item"]["filename"] == "sunset_photo.png"
        assert body["required_headers"] == {"Content-Type": "image/png"}

        # Reject missing or invalid HMAC signature
        webhook_payload = {
            "s3_key": s3_key,
            "size_bytes": 2048,
            "content_type": "image/png",
            "sha256": "a" * 64,
            "width": 1920,
            "height": 1080,
        }
        raw = json.dumps(webhook_payload).encode("utf-8")

        bad_sig = client.post(
            "/api/webhooks/processed",
            content=raw,
            headers={"X-SnapVault-Signature": "sha256=deadbeef"},
        )
        assert bad_sig.status_code == 401

        # Accept valid HMAC signature
        sig_hex = hmac.new(b"super-secret-webhook-key", raw, hashlib.sha256).hexdigest()
        ok_sig = client.post(
            "/api/webhooks/processed",
            content=raw,
            headers={
                "Content-Type": "application/json",
                "X-SnapVault-Signature": f"sha256={sig_hex}",
            },
        )
        assert ok_sig.status_code == 200
        assert ok_sig.json() == {"status": "READY", "id": item_id}

        # Item is now READY with pre-signed GET URL and dimensions
        list_res = client.get("/api/items")
        assert list_res.status_code == 200
        items = list_res.json()
        assert len(items) == 1
        assert items[0]["status"] == "READY"
        assert items[0]["width"] == 1920
        assert items[0]["height"] == 1080
        assert items[0]["download_url"].endswith("?get=1")

        # Delete removes both S3 object and Cosmos DB record
        del_res = client.delete(f"/api/items/{item_id}")
        assert del_res.status_code == 200
        assert storage.deleted_keys == [s3_key]
        assert repo.list_items_by_owner("user-oid-123") == []
    finally:
        app.dependency_overrides.clear()


def test_sanitize_filename_prevents_traversal() -> None:
    assert sanitize_filename("../../etc/passwd") == "passwd"
    assert sanitize_filename("..\\..\\secret file (1).jpg") == "secret_file_1_.jpg"
    assert sanitize_filename("...") == "file"
