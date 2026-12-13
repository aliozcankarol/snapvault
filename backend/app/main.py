"""FastAPI entrypoint for the SnapVault multi-cloud backend API."""

from datetime import UTC, datetime
from functools import lru_cache
from typing import Annotated
from uuid import uuid4

from fastapi import Depends, FastAPI, Header, HTTPException, Request, status
from fastapi.middleware.cors import CORSMiddleware

from app.auth import get_current_user, get_settings, verify_webhook_signature
from app.config import Settings
from app.database import CosmosItemRepository
from app.models import (
    ItemRecord,
    ItemResponse,
    UploadUrlRequest,
    UploadUrlResponse,
    UserPrincipal,
    WebhookProcessedPayload,
)
from app.storage import S3StorageService, sanitize_filename


@lru_cache(maxsize=1)
def _cached_repo(endpoint: str, key: str, database: str, container: str) -> CosmosItemRepository:
    return CosmosItemRepository(
        endpoint=endpoint,
        key=key,
        database_name=database,
        container_name=container,
    )


@lru_cache(maxsize=1)
def _cached_storage(
    bucket: str, region: str, access_key: str, secret_key: str
) -> S3StorageService:
    return S3StorageService(
        bucket_name=bucket,
        region=region,
        aws_access_key_id=access_key,
        aws_secret_access_key=secret_key,
    )


def get_repo(settings: Annotated[Settings, Depends(get_settings)]) -> CosmosItemRepository:
    """Provide Cosmos DB repository configured from environment / Key Vault."""
    if not settings.cosmos_endpoint or not settings.cosmos_key:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Cosmos DB is not configured",
        )
    return _cached_repo(
        settings.cosmos_endpoint,
        settings.cosmos_key,
        settings.cosmos_database,
        settings.cosmos_container,
    )


def get_storage(settings: Annotated[Settings, Depends(get_settings)]) -> S3StorageService:
    """Provide AWS S3 storage service configured from environment / Key Vault."""
    if (
        not settings.aws_s3_bucket
        or not settings.aws_access_key_id
        or not settings.aws_secret_access_key
    ):
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="AWS S3 storage is not configured",
        )
    return _cached_storage(
        settings.aws_s3_bucket,
        settings.aws_region,
        settings.aws_access_key_id,
        settings.aws_secret_access_key,
    )


def _to_item_response(doc: dict, storage: S3StorageService) -> ItemResponse:
    """Attach a short-lived pre-signed GET URL to a Cosmos DB item document."""
    download_url = None
    if doc.get("status") == "READY" and doc.get("s3_key"):
        download_url = storage.generate_presigned_get_url(doc["s3_key"])
    return ItemResponse(**doc, download_url=download_url)


def create_app() -> FastAPI:
    """Build and configure the FastAPI application."""
    settings = get_settings()
    app = FastAPI(
        title="SnapVault Multi-Cloud API",
        version="1.0.0",
        description="Azure Container Apps API coordinating Entra ID, Cosmos DB, Key Vault, and AWS S3/Lambda.",
    )

    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins_list(),
        allow_credentials=False,
        allow_methods=["GET", "POST", "DELETE", "OPTIONS"],
        allow_headers=["Authorization", "Content-Type"],
    )

    @app.get("/health")
    def health() -> dict[str, str]:
        return {"status": "ok", "service": "snapvault-api", "cloud": "azure"}

    @app.get("/api/me", response_model=UserPrincipal)
    def read_me(user: Annotated[UserPrincipal, Depends(get_current_user)]) -> UserPrincipal:
        return user

    @app.post("/api/items/upload-url", response_model=UploadUrlResponse, status_code=201)
    def create_upload_url(
        payload: UploadUrlRequest,
        user: Annotated[UserPrincipal, Depends(get_current_user)],
        repo: Annotated[CosmosItemRepository, Depends(get_repo)],
        storage: Annotated[S3StorageService, Depends(get_storage)],
    ) -> UploadUrlResponse:
        item_id = uuid4().hex
        safe_name = sanitize_filename(payload.filename)
        s3_key = f"uploads/{user.oid}/{item_id}/{safe_name}"

        record = ItemRecord(
            id=item_id,
            owner_id=user.oid,
            owner_name=user.name,
            owner_email=user.email,
            title=payload.title,
            description=payload.description,
            filename=safe_name,
            s3_key=s3_key,
            content_type=payload.content_type,
            size_bytes=payload.size_bytes,
            status="PROCESSING",
            created_at=datetime.now(UTC).isoformat(),
        )
        created = repo.create_item(record.model_dump())
        upload_url = storage.generate_presigned_put_url(
            s3_key=s3_key,
            content_type=payload.content_type,
        )
        return UploadUrlResponse(
            item=ItemResponse(**created, download_url=None),
            upload_url=upload_url,
            required_headers={"Content-Type": payload.content_type},
        )

    @app.get("/api/items", response_model=list[ItemResponse])
    def list_items(
        user: Annotated[UserPrincipal, Depends(get_current_user)],
        repo: Annotated[CosmosItemRepository, Depends(get_repo)],
        storage: Annotated[S3StorageService, Depends(get_storage)],
    ) -> list[ItemResponse]:
        docs = repo.list_items_by_owner(user.oid)
        return [_to_item_response(doc, storage) for doc in docs]

    @app.get("/api/items/{item_id}", response_model=ItemResponse)
    def get_item(
        item_id: str,
        user: Annotated[UserPrincipal, Depends(get_current_user)],
        repo: Annotated[CosmosItemRepository, Depends(get_repo)],
        storage: Annotated[S3StorageService, Depends(get_storage)],
    ) -> ItemResponse:
        doc = repo.get_item(item_id=item_id, owner_id=user.oid)
        if doc is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Item not found")
        return _to_item_response(doc, storage)

    @app.delete("/api/items/{item_id}")
    def delete_item(
        item_id: str,
        user: Annotated[UserPrincipal, Depends(get_current_user)],
        repo: Annotated[CosmosItemRepository, Depends(get_repo)],
        storage: Annotated[S3StorageService, Depends(get_storage)],
    ) -> dict[str, str | bool]:
        doc = repo.get_item(item_id=item_id, owner_id=user.oid)
        if doc is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Item not found")

        storage.delete_object(doc["s3_key"])
        repo.delete_item(item_id=item_id, owner_id=user.oid)
        return {"deleted": True, "id": item_id}

    @app.post("/api/webhooks/processed")
    async def webhook_processed(
        request: Request,
        settings: Annotated[Settings, Depends(get_settings)],
        repo: Annotated[CosmosItemRepository, Depends(get_repo)],
        x_snapvault_signature: Annotated[str | None, Header()] = None,
    ) -> dict[str, str]:
        raw_body = await request.body()
        if not verify_webhook_signature(raw_body, x_snapvault_signature, settings.webhook_secret):
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Invalid or missing webhook signature",
            )

        payload = WebhookProcessedPayload.model_validate_json(raw_body)
        parts = payload.s3_key.split("/")
        if len(parts) < 4 or parts[0] != "uploads":
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Unexpected s3_key format; expected uploads/<owner_id>/<item_id>/<filename>",
            )

        owner_id = parts[1]
        item_id = parts[2]

        updated = repo.update_processed_metadata(
            item_id=item_id,
            owner_id=owner_id,
            metadata={
                "size_bytes": payload.size_bytes,
                "content_type": payload.content_type,
                "sha256": payload.sha256,
                "width": payload.width,
                "height": payload.height,
            },
        )
        if updated is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Item not found")

        return {"status": "READY", "id": item_id}

    return app


app = create_app()
