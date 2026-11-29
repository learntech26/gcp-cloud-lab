"""Queue consumer: python -m app.worker"""
from prometheus_client import start_http_server

from . import cloud, worker_base
from .config import env
from .db import init_db
from .observability import setup_logging
from .services import process_photo

if __name__ == "__main__":
    setup_logging()
    init_db()
    start_http_server(int(env("METRICS_PORT", "9100")))
    worker_base.run(cloud.queue(), process_photo, job_name="process_photo")
