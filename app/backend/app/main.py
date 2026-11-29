import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI

from . import health, routes
from .config import settings
from .db import init_db
from .observability import instrument, setup_logging

setup_logging()
log = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(_app: FastAPI):
    # Lab shortcut: create tables on start. A real team would run Alembic
    # migrations as a pipeline step / Kubernetes Job before rollout.
    init_db()
    log.info("api started", extra={"provider": settings.provider, "auth_mode": settings.auth_mode})
    yield


app = FastAPI(title="QueueLess API", version="0.1.0", lifespan=lifespan,
              docs_url="/api/docs", openapi_url="/api/openapi.json")
instrument(app)
app.include_router(health.router)
app.include_router(routes.router)
