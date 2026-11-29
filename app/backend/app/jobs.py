"""Scheduled jobs, run as Kubernetes CronJobs (or Cloud Scheduler → Cloud Run job):
  python -m app.jobs expire-tickets   (hourly) - tickets waiting > 6 h are marked 'left'
"""
import logging
import sys
from datetime import datetime, timedelta, timezone

from sqlalchemy import update

from .db import init_db, session_scope
from .models import Ticket
from .observability import setup_logging

log = logging.getLogger(__name__)


def expire_tickets() -> None:
    cutoff = datetime.now(timezone.utc) - timedelta(hours=6)
    with session_scope() as db:
        res = db.execute(update(Ticket).where(Ticket.status == "waiting", Ticket.created_at < cutoff)
                         .values(status="left"))
        log.info("expired tickets", extra={"count": res.rowcount})


JOBS = {"expire-tickets": expire_tickets}

if __name__ == "__main__":
    setup_logging()
    init_db()
    name = sys.argv[1] if len(sys.argv) > 1 else ""
    if name not in JOBS:
        sys.exit(f"usage: python -m app.jobs [{'|'.join(JOBS)}]")
    JOBS[name]()
