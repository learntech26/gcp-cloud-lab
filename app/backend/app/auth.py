"""Who is calling.

header mode: trusts an X-User header. Only for local runs and DEV.
jwt mode:    validates a bearer token from the cloud identity service
             (Cognito / Entra External ID / Identity Platform) against its JWKS.
"""
import jwt
from fastapi import Header, HTTPException

from .config import settings

_jwks_client: jwt.PyJWKClient | None = None


def current_user(authorization: str | None = Header(default=None),
                 x_user: str | None = Header(default=None)) -> str:
    if settings.auth_mode == "header":
        user = (x_user or "demo").strip()
        if not user or len(user) > 128:
            raise HTTPException(status_code=400, detail="invalid X-User header")
        return user

    if not authorization or not authorization.lower().startswith("bearer "):
        raise HTTPException(status_code=401, detail="missing bearer token")
    token = authorization.split(" ", 1)[1]

    global _jwks_client
    if _jwks_client is None:
        _jwks_client = jwt.PyJWKClient(settings.jwt_jwks_url, cache_keys=True)
    try:
        key = _jwks_client.get_signing_key_from_jwt(token).key
        claims = jwt.decode(
            token,
            key,
            algorithms=["RS256"],
            audience=settings.jwt_audience,
            issuer=settings.jwt_issuer,
            options={"verify_aud": bool(settings.jwt_audience), "verify_iss": bool(settings.jwt_issuer)},
        )
    except jwt.PyJWTError as exc:
        raise HTTPException(status_code=401, detail="invalid token") from exc
    sub = claims.get("sub")
    if not sub:
        raise HTTPException(status_code=401, detail="token has no subject")
    return str(sub)
