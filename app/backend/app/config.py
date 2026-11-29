"""Runtime settings. Everything comes from environment variables so the same
image runs unchanged in local, DEV, QA and UAT (see docs/PLAN.md, "Image contract")."""
import os
from dataclasses import dataclass
from urllib.parse import quote_plus


def env(name: str, default: str | None = None) -> str | None:
    value = os.getenv(name)
    return value if value not in (None, "") else default


def _database_url() -> str:
    url = env("DATABASE_URL")
    if url:
        return url
    host = env("DB_HOST")
    if host:
        # Lets infra inject the password separately (Key Vault / Secrets Manager / Secret Manager CSI driver).
        user = quote_plus(env("DB_USER", "app"))
        password = quote_plus(env("DB_PASSWORD", ""))
        port = env("DB_PORT", "5432")
        name = env("DB_NAME", "app")
        sslmode = env("DB_SSLMODE", "require")
        return f"postgresql+psycopg://{user}:{password}@{host}:{port}/{name}?sslmode={sslmode}"
    return "sqlite:///./local.db"


@dataclass(frozen=True)
class Settings:
    app_name: str = env("APP_NAME", "app")
    environment: str = env("APP_ENV", "local")          # local | dev | qa | uat | prod
    provider: str = env("CLOUD_PROVIDER", "local")      # local | aws | azure | gcp
    database_url: str = _database_url()
    redis_url: str | None = env("REDIS_URL")
    auth_mode: str = env("AUTH_MODE", "header")         # header (local/dev only) | jwt
    jwt_jwks_url: str | None = env("JWT_JWKS_URL")
    jwt_issuer: str | None = env("JWT_ISSUER")
    jwt_audience: str | None = env("JWT_AUDIENCE")
    local_storage_dir: str = env("LOCAL_STORAGE_DIR", "/tmp/app-data")
    log_level: str = env("LOG_LEVEL", "INFO")
    max_upload_mb: int = int(env("MAX_UPLOAD_MB", "10"))
    queue_name: str = env("QUEUE_NAME", "jobs")


settings = Settings()

if settings.auth_mode == "header" and settings.environment not in ("local", "dev"):
    raise RuntimeError("AUTH_MODE=header is only allowed when APP_ENV is local or dev. Use AUTH_MODE=jwt.")
if settings.auth_mode == "jwt" and not settings.jwt_jwks_url:
    raise RuntimeError("AUTH_MODE=jwt needs JWT_JWKS_URL.")
