"""Generic queue-consumer loop with graceful shutdown on SIGTERM (Kubernetes pod stop)."""
import logging
import signal
from typing import Callable

from .observability import JOBS

log = logging.getLogger(__name__)


def run(queue, handler: Callable[[dict], None], job_name: str, wait_seconds: int = 10) -> None:
    stopping = {"flag": False}

    def _stop(signum, _frame):
        log.info("shutdown signal received", extra={"signal": signum})
        stopping["flag"] = True

    signal.signal(signal.SIGTERM, _stop)
    signal.signal(signal.SIGINT, _stop)

    log.info("worker started", extra={"job": job_name})
    while not stopping["flag"]:
        try:
            messages = queue.receive(wait_seconds=wait_seconds)
        except Exception:
            log.exception("queue receive failed")
            continue
        for msg in messages:
            try:
                handler(msg.body)
                msg.ack()
                JOBS.labels(job_name, "ok").inc()
            except Exception:
                log.exception("job failed", extra={"job": job_name, "body": msg.body})
                JOBS.labels(job_name, "error").inc()
                try:
                    msg.nack()
                except Exception:
                    log.exception("nack failed")
    log.info("worker stopped")
