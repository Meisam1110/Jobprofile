"""Optional OIDC / Microsoft Entra ID access-token validation.

Enabled by setting JPMS_OIDC_ISSUER (+ JPMS_OIDC_AUDIENCE). Requires the
``PyJWT[crypto]`` package. Signing keys are fetched from the issuer's
discovery document and cached by PyJWT.
"""
from __future__ import annotations

import time

import httpx

from ..config import settings

_jwks_client = None
_jwks_uri: str | None = None
_discovered_at = 0.0


def _client():
    global _jwks_client, _jwks_uri, _discovered_at
    import jwt  # PyJWT

    if _jwks_client is None or time.time() - _discovered_at > 3600:
        discovery = httpx.get(settings.oidc_issuer.rstrip("/") + "/.well-known/openid-configuration", timeout=10)
        discovery.raise_for_status()
        _jwks_uri = discovery.json()["jwks_uri"]
        _jwks_client = jwt.PyJWKClient(_jwks_uri)
        _discovered_at = time.time()
    return _jwks_client


def validate_token(token: str) -> dict | None:
    """Return the verified claims, or None if the token is not valid for this API."""
    try:
        import jwt

        signing_key = _client().get_signing_key_from_jwt(token)
        return jwt.decode(
            token,
            signing_key.key,
            algorithms=["RS256"],
            audience=settings.oidc_audience or None,
            issuer=settings.oidc_issuer,
            options={"verify_aud": bool(settings.oidc_audience)},
        )
    except Exception:
        return None
