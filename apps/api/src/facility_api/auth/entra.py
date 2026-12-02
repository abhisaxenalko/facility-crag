"""Validates Entra ID access tokens for a multi-tenant API.

With signInAudience=AzureADMultipleOrgs, tokens come from many tenants, so issuer
validation is done per token: the issuer must equal the v2 issuer for the token's own `tid`.
Whether that tenant is onboarded is decided later by tenant resolution, not here.
"""

import logging
from typing import Any, get_args

import anyio
import jwt
from jwt import PyJWKClient

from facility_api.config import Settings
from facility_api.schemas import AppRole

from .principal import Principal

log = logging.getLogger(__name__)

JWKS_URL = "https://login.microsoftonline.com/common/discovery/v2.0/keys"
DEV_TOKEN = "mock-token"  # matches apps/web mock auth  # noqa: S105
DEV_ENTRA_TENANT = "00000000-0000-0000-0000-00000000c0de"
_KNOWN_ROLES: frozenset[str] = frozenset(get_args(AppRole))


class AuthError(Exception):
    pass


class TokenValidator:
    def __init__(self, settings: Settings) -> None:
        self._settings = settings
        self._jwks = PyJWKClient(JWKS_URL, cache_keys=True, lifespan=3600)

    async def validate(self, token: str) -> Principal:
        if self._settings.is_local and token == DEV_TOKEN:
            return Principal(
                user_id="mock-user-1",
                entra_tenant_id=DEV_ENTRA_TENANT,
                name="Alex Technician",
                roles=frozenset({"Technician", "KnowledgeAdmin", "TenantAdmin"}),
            )
        # JWKS fetch is blocking network I/O (cached after the first call).
        return await anyio.to_thread.run_sync(self._validate_sync, token)

    def _validate_sync(self, token: str) -> Principal:
        s = self._settings
        if not s.entra_api_audience:
            raise AuthError("API audience not configured")
        try:
            signing_key = self._jwks.get_signing_key_from_jwt(token)
            claims: dict[str, Any] = jwt.decode(
                token,
                signing_key.key,
                algorithms=["RS256"],
                audience=[s.entra_api_audience, s.entra_api_client_id],
                options={"require": ["exp", "iat", "iss", "aud", "tid", "oid"]},
                leeway=60,
            )
        except jwt.PyJWTError as e:
            raise AuthError(f"Invalid token: {e}") from e

        tid = claims["tid"]
        if claims["iss"] != f"https://login.microsoftonline.com/{tid}/v2.0":
            raise AuthError("Issuer does not match token tenant")

        scopes = set(str(claims.get("scp", "")).split())
        if s.entra_required_scope and s.entra_required_scope not in scopes:
            raise AuthError("Required scope missing")

        roles = frozenset(r for r in claims.get("roles", []) if r in _KNOWN_ROLES)
        return Principal(user_id=claims["oid"], entra_tenant_id=tid, name=claims.get("name", ""), roles=roles)
