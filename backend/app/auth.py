"""Microsoft Entra ID JWT validation and AWS Lambda HMAC webhook verification."""

import hashlib
import hmac
from functools import lru_cache
from typing import Annotated

import jwt
from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from app.config import Settings
from app.models import UserPrincipal

bearer_scheme = HTTPBearer(auto_error=False)


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Return cached application settings."""
    return Settings()


class EntraTokenValidator:
    """Validates Microsoft Entra ID v2.0 RS256 access tokens using JWKS."""

    def __init__(self, tenant_id: str, client_id: str) -> None:
        self.tenant_id = tenant_id
        self.client_id = client_id
        self.jwks_url = f"https://login.microsoftonline.com/{tenant_id}/discovery/v2.0/keys"
        self.issuer = f"https://login.microsoftonline.com/{tenant_id}/v2.0"
        self.audiences = [client_id, f"api://{client_id}"]
        self._jwk_client = jwt.PyJWKClient(self.jwks_url, cache_jwk_set=True, lifespan=3600)

    def validate(self, token: str) -> UserPrincipal:
        """Verify JWT signature, claims, and scope, returning UserPrincipal."""
        try:
            signing_key = self._jwk_client.get_signing_key_from_jwt(token)
            claims = jwt.decode(
                token,
                signing_key.key,
                algorithms=["RS256"],
                audience=self.audiences,
                issuer=self.issuer,
                options={"require": ["exp", "nbf", "iss", "aud"]},
            )
        except jwt.PyJWTError as exc:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail=f"Invalid Microsoft Entra ID token: {exc}",
                headers={"WWW-Authenticate": "Bearer"},
            ) from exc

        scopes_claim = claims.get("scp", "")
        if scopes_claim:
            scopes = scopes_claim.split()
            if "access_as_user" not in scopes:
                raise HTTPException(
                    status_code=status.HTTP_403_FORBIDDEN,
                    detail="Token missing required scope 'access_as_user'",
                )

        oid = claims.get("oid") or claims.get("sub")
        if not oid:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Token missing user identifier ('oid' or 'sub')",
            )

        email = (
            claims.get("preferred_username")
            or claims.get("email")
            or claims.get("upn")
            or "unknown@example.com"
        )
        name = claims.get("name") or email

        return UserPrincipal(oid=oid, name=name, email=email)


@lru_cache(maxsize=4)
def _cached_validator(tenant_id: str, client_id: str) -> EntraTokenValidator:
    return EntraTokenValidator(tenant_id=tenant_id, client_id=client_id)


def get_current_user(
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(bearer_scheme)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> UserPrincipal:
    """FastAPI dependency that authenticates requests with Entra ID bearer tokens."""
    if not settings.entra_tenant_id or not settings.entra_client_id:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Entra ID authentication is not configured on the server",
        )

    if credentials is None or not credentials.credentials:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Missing Bearer token",
            headers={"WWW-Authenticate": "Bearer"},
        )

    validator = _cached_validator(settings.entra_tenant_id, settings.entra_client_id)
    return validator.validate(credentials.credentials)


def verify_webhook_signature(raw_body: bytes, signature_header: str | None, secret: str) -> bool:
    """Verify HMAC-SHA256 signature sent by AWS Lambda in X-SnapVault-Signature."""
    if not secret or not signature_header:
        return False

    prefix = "sha256="
    if not signature_header.startswith(prefix):
        return False

    provided_hex = signature_header[len(prefix) :].strip().lower()
    expected_hex = hmac.new(secret.encode("utf-8"), raw_body, hashlib.sha256).hexdigest()
    return hmac.compare_digest(expected_hex, provided_hex)
