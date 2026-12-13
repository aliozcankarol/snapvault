"""Application configuration loaded from environment variables."""

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Runtime settings for the SnapVault Azure Container Apps API."""

    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    entra_tenant_id: str = ""
    entra_client_id: str = ""

    cosmos_endpoint: str = ""
    cosmos_key: str = ""
    cosmos_database: str = "snapvault"
    cosmos_container: str = "items"

    aws_region: str = "eu-central-1"
    aws_s3_bucket: str = ""
    aws_access_key_id: str = ""
    aws_secret_access_key: str = ""

    webhook_secret: str = ""
    allowed_origins: str = "http://localhost:5173"
    max_upload_bytes: int = 10_485_760

    def cors_origins_list(self) -> list[str]:
        """Split comma-separated CORS origins into a clean list."""
        return [origin.strip() for origin in self.allowed_origins.split(",") if origin.strip()]
