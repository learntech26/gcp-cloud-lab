"""Probes for Kubernetes and load balancers.

/healthz  liveness: the process is up. Never checks dependencies.
/readyz   readiness: DB and cache reachable. Returns 503 otherwise, which takes the
          pod out of the Service endpoints (useful for 503 / readiness debugging practice).
/metrics  Prometheus scrape endpoint.
"""
from fastapi import APIRouter, Response
from fastapi.responses import JSONResponse
from prometheus_client import CONTENT_TYPE_LATEST, generate_latest

from . import cache, db
from .config import settings

router = APIRouter()


@router.get("/healthz", include_in_schema=False)
def healthz():
    return {"status": "ok"}


@router.get("/readyz", include_in_schema=False)
def readyz():
    checks = {"database": db.ping(), "cache": cache.ping()}
    ok = all(checks.values())
    return JSONResponse(status_code=200 if ok else 503, content={"ready": ok, "checks": checks})


@router.get("/metrics", include_in_schema=False)
def metrics():
    return Response(generate_latest(), media_type=CONTENT_TYPE_LATEST)


@router.get("/api/info")
def info():
    return {"app": settings.app_name, "env": settings.environment, "provider": settings.provider,
            "authMode": settings.auth_mode}
