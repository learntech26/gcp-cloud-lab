"""JSON logs to stdout and Prometheus metrics, so CloudWatch / Azure Monitor /
Cloud Logging and Managed Prometheus can pick them up with no app changes."""
import json
import logging
import sys
import time

from fastapi import FastAPI, Request
from prometheus_client import Counter, Histogram

from .config import settings

REQUESTS = Counter("http_requests_total", "HTTP requests", ["method", "route", "status"])
LATENCY = Histogram("http_request_duration_seconds", "HTTP request latency", ["method", "route"])
JOBS = Counter("worker_jobs_total", "Worker jobs processed", ["job", "result"])


class JsonFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        payload = {
            "ts": time.strftime("%Y-%m-%dT%H:%M:%S", time.gmtime(record.created)),
            "level": record.levelname,
            "logger": record.name,
            "msg": record.getMessage(),
            "app": settings.app_name,
            "env": settings.environment,
        }
        for key, value in record.__dict__.items():
            if key not in logging.LogRecord.__dict__ and key not in (
                "args", "msg", "levelname", "levelno", "pathname", "filename", "module", "exc_info",
                "exc_text", "stack_info", "lineno", "funcName", "created", "msecs", "relativeCreated",
                "thread", "threadName", "processName", "process", "name", "taskName", "message",
            ):
                payload[key] = value
        if record.exc_info:
            payload["exc"] = self.formatException(record.exc_info)
        return json.dumps(payload, default=str)


def setup_logging() -> None:
    handler = logging.StreamHandler(sys.stdout)
    handler.setFormatter(JsonFormatter())
    root = logging.getLogger()
    root.handlers = [handler]
    root.setLevel(settings.log_level)
    for noisy in ("azure.core.pipeline.policies.http_logging_policy", "botocore", "urllib3"):
        logging.getLogger(noisy).setLevel(logging.WARNING)


def instrument(app: FastAPI) -> None:
    @app.middleware("http")
    async def metrics_middleware(request: Request, call_next):
        start = time.perf_counter()
        status = 500
        try:
            response = await call_next(request)
            status = response.status_code
            return response
        finally:
            route = request.scope.get("route")
            route_path = getattr(route, "path", "unmatched")
            if route_path not in ("/metrics", "/healthz", "/readyz"):
                REQUESTS.labels(request.method, route_path, str(status)).inc()
                LATENCY.labels(request.method, route_path).observe(time.perf_counter() - start)
