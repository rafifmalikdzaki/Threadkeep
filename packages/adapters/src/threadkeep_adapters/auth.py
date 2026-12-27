"""Authentication adapters: production OIDC JWT verifier and fail-closed local dev fixture."""

from __future__ import annotations

from typing import Any

import jwt
from jwt import PyJWKClient

from threadkeep_adapters.config import ThreadkeepSettings
from threadkeep_core.models import Principal


class AuthError(Exception):
    """Raised when credentials are missing, invalid, or forbidden in this environment."""


class Authenticator:
    """Derives verified tenant and principal identity from bearer tokens."""

    def __init__(self, settings: ThreadkeepSettings) -> None:
        settings.validate_security()
        self._settings = settings
        self._jwk_client = (
            PyJWKClient(settings.oidc_jwks_url)
            if settings.auth_mode == "oidc" and settings.oidc_jwks_url
            else None
        )

    def mint_local_dev_token(self, principal: Principal) -> str:
        """Mint an HS256 bearer token for local development and automated tests only."""
        if self._settings.auth_mode != "local_dev":
            raise AuthError("Cannot mint local dev token outside local_dev auth mode.")
        payload = {
            "sub": principal.principal_id,
            "tenant_id": principal.tenant_id,
            "roles": list(principal.roles),
            "scopes": list(principal.scopes),
            "iss": "threadkeep-local-dev",
        }
        return jwt.encode(payload, self._settings.local_dev_secret, algorithm="HS256")

    def verify_bearer_token(self, authorization_header: str | None) -> Principal:
        if not authorization_header or not authorization_header.startswith("Bearer "):
            raise AuthError("Missing or malformed Bearer token.")
        token = authorization_header.removeprefix("Bearer ").strip()
        if not token:
            raise AuthError("Empty Bearer token.")

        if self._settings.auth_mode == "local_dev":
            if self._settings.env.lower() in {"production", "prod", "staging"}:
                raise AuthError("local_dev auth is forbidden in production/staging.")
            try:
                claims: dict[str, Any] = jwt.decode(
                    token,
                    self._settings.local_dev_secret,
                    algorithms=["HS256"],
                    issuer="threadkeep-local-dev",
                )
            except jwt.PyJWTError as exc:
                raise AuthError(f"Invalid local dev token: {exc}") from exc
        elif self._settings.auth_mode == "oidc":
            if self._jwk_client is None:
                raise AuthError("OIDC JWKS URL is not configured.")
            try:
                signing_key = self._jwk_client.get_signing_key_from_jwt(token)
                claims = jwt.decode(
                    token,
                    signing_key.key,
                    algorithms=["RS256", "ES256"],
                    audience=self._settings.oidc_audience or None,
                    issuer=self._settings.oidc_issuer or None,
                )
            except jwt.PyJWTError as exc:
                raise AuthError(f"Invalid OIDC token: {exc}") from exc
        else:
            raise AuthError(f"Unsupported auth mode: {self._settings.auth_mode}")

        tenant_id = str(claims.get("tenant_id", "")).strip()
        principal_id = str(claims.get("sub", "")).strip()
        if not tenant_id or not principal_id:
            raise AuthError("Token missing required 'tenant_id' or 'sub' claim.")

        raw_roles = claims.get("roles", ["operator"])
        raw_scopes = claims.get("scopes", [])
        if isinstance(raw_scopes, str):
            scopes = tuple(s for s in raw_scopes.split() if s)
        else:
            scopes = tuple(str(s) for s in raw_scopes)
        roles = tuple(str(r) for r in raw_roles)
        return Principal(
            tenant_id=tenant_id,
            principal_id=principal_id,
            roles=roles,
            scopes=scopes,
        )
