"""Pydantic schemas for SnapVault API requests, responses, and database items."""

from typing import Literal

from pydantic import BaseModel, Field, field_validator

ALLOWED_CONTENT_TYPES = frozenset(
    {
        "image/jpeg",
        "image/png",
        "image/gif",
        "image/webp",
        "application/pdf",
        "text/plain",
    }
)

MAX_UPLOAD_BYTES = 10_485_760  # 10 MB


class UserPrincipal(BaseModel):
    """Authenticated Microsoft Entra ID user claims."""

    oid: str
    name: str
    email: str


class UploadUrlRequest(BaseModel):
    """Request body to initiate an upload to private AWS S3."""

    title: str = Field(..., min_length=1, max_length=120)
    description: str = Field(default="", max_length=500)
    filename: str = Field(..., min_length=1, max_length=255)
    content_type: str = Field(..., min_length=3, max_length=100)
    size_bytes: int = Field(..., ge=1, le=MAX_UPLOAD_BYTES)

    @field_validator("title", "description", "filename", mode="before")
    @classmethod
    def strip_text(cls, value: str) -> str:
        """Trim surrounding whitespace on text fields."""
        return value.strip() if isinstance(value, str) else value

    @field_validator("content_type")
    @classmethod
    def validate_content_type(cls, value: str) -> str:
        """Restrict uploads to safe image and document MIME types."""
        normalized = value.strip().lower()
        if normalized not in ALLOWED_CONTENT_TYPES:
            allowed = ", ".join(sorted(ALLOWED_CONTENT_TYPES))
            raise ValueError(f"Unsupported content_type '{value}'. Allowed: {allowed}")
        return normalized


class ItemRecord(BaseModel):
    """Document stored in Azure Cosmos DB."""

    id: str
    owner_id: str
    owner_name: str
    owner_email: str
    title: str
    description: str = ""
    filename: str
    s3_key: str
    content_type: str
    size_bytes: int
    status: Literal["PROCESSING", "READY"] = "PROCESSING"
    sha256: str | None = None
    width: int | None = None
    height: int | None = None
    created_at: str
    processed_at: str | None = None


class ItemResponse(ItemRecord):
    """API item payload including a short-lived pre-signed GET URL."""

    download_url: str | None = None


class UploadUrlResponse(BaseModel):
    """Response containing the created item and direct S3 pre-signed PUT URL."""

    item: ItemResponse
    upload_url: str
    required_headers: dict[str, str]


class WebhookProcessedPayload(BaseModel):
    """Metadata payload sent by AWS Lambda after processing an S3 upload."""

    s3_key: str = Field(..., min_length=1)
    size_bytes: int = Field(..., ge=0)
    content_type: str = Field(..., min_length=1)
    sha256: str = Field(..., min_length=64, max_length=64)
    width: int | None = Field(default=None, ge=1)
    height: int | None = Field(default=None, ge=1)
