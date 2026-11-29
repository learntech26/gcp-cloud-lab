import logging
import os
import statistics
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

from sqlalchemy import select
from sqlalchemy.orm import Session

from . import cache, cloud
from .db import session_scope
from .models import Photo, Place, Report, Ticket

log = logging.getLogger(__name__)
TZ = ZoneInfo(os.getenv("APP_TZ", "America/Toronto"))


def live_status(db: Session, place: Place) -> dict:
    key = f"live:{place.id}"
    cached = cache.get_json(key)
    if cached:
        return cached
    since = datetime.now(timezone.utc) - timedelta(hours=2)
    reports = db.scalars(select(Report).where(Report.place_id == place.id, Report.created_at >= since)
                         .order_by(Report.created_at.desc())).all()
    waits = [r.wait_minutes for r in reports if r.wait_minutes is not None]
    people = next((r.people_in_line for r in reports if r.people_in_line is not None), None)
    waiting = None
    if place.queue_enabled:
        waiting = len(db.scalars(select(Ticket.id).where(Ticket.place_id == place.id,
                                                         Ticket.status == "waiting")).all())
    status = {
        "reportsLast2h": len(reports),
        "medianWaitMinutes": statistics.median(waits) if waits else None,
        "latestPeopleInLine": people,
        "lastReportAt": reports[0].created_at.isoformat() if reports else None,
        "queueEnabled": place.queue_enabled,
        "nowServing": place.now_serving if place.queue_enabled else None,
        "waitingTickets": waiting,
    }
    cache.set_json(key, status, ttl_seconds=30)
    return status


def refresh_live(db: Session, place: Place) -> dict:
    cache.delete(f"live:{place.id}")
    status = live_status(db, place)
    cloud.update_live_status(place.id, status)
    return status


def hour_of_week(dt: datetime) -> int:
    local = dt.astimezone(TZ)
    return local.weekday() * 24 + local.hour


def forecast(db: Session, place_id: str, hours: int = 12) -> list[dict]:
    """Average reported wait per hour-of-week over the last 8 weeks.
    Phase 7 replaces this with a BigQuery ML model (BQ_FORECAST_TABLE)."""
    bq = cloud.bigquery_forecast(place_id)
    if bq is not None:
        model = {row["hour_of_week"]: row["predicted_wait"] for row in bq}
        source = "bigquery_ml"
    else:
        since = datetime.now(timezone.utc) - timedelta(weeks=8)
        buckets: dict[int, list[int]] = {}
        for r in db.scalars(select(Report).where(Report.place_id == place_id, Report.created_at >= since,
                                                 Report.wait_minutes.is_not(None))):
            created = r.created_at if r.created_at.tzinfo else r.created_at.replace(tzinfo=timezone.utc)
            buckets.setdefault(hour_of_week(created), []).append(r.wait_minutes)
        model = {h: sum(v) / len(v) for h, v in buckets.items()}
        source = "historical_average"

    start = datetime.now(TZ).replace(minute=0, second=0, microsecond=0)
    out = []
    for i in range(hours):
        slot = start + timedelta(hours=i)
        predicted = model.get(hour_of_week(slot))
        out.append({"hour": slot.isoformat(), "predictedWaitMinutes": round(predicted) if predicted is not None else None,
                    "source": source})
    return out


def process_photo(body: dict) -> None:
    photo_id = body["photo_id"]
    with session_scope() as db:
        photo = db.get(Photo, photo_id)
        if photo is None or photo.status == "done":
            return
        photo.status = "processing"
        place_id, user_id, raw_key, ctype = photo.place_id, photo.user_id, photo.raw_key, photo.content_type

    store = cloud.storage()
    try:
        data = store.get(raw_key)
        result = cloud.read_board(data, ctype)
        blurred = cloud.blur_faces(data)
        blurred_key = None
        if blurred is not None:
            blurred_key = f"places/{place_id}/photos/{photo_id}-blurred.jpg"
            store.put(blurred_key, blurred, "image/jpeg")
    except Exception as exc:
        with session_scope() as db:
            p = db.get(Photo, photo_id)
            p.status, p.error = "failed", str(exc)[:2000]
        raise   # raw photo kept for the retry; a bucket lifecycle rule on raw/ deletes leftovers after 1 day

    store.delete(raw_key)   # privacy: the unblurred original is never kept

    with session_scope() as db:
        p = db.get(Photo, photo_id)
        p.raw_key, p.blurred_key = None, blurred_key
        p.result = result or {"notes": "Board reading is not configured in this environment."}
        p.status = "done"
        people = None
        if result:
            try:
                people = int(result["people_waiting_estimate"]) if result.get("people_waiting_estimate") is not None else None
            except (TypeError, ValueError):
                people = None
        if people is not None and 0 <= people <= 1000:
            db.add(Report(place_id=place_id, user_id=user_id, people_in_line=people, source="board_photo"))
            cloud.publish_report_event({"place_id": place_id, "people_in_line": people, "wait_minutes": None,
                                        "source": "board_photo",
                                        "created_at": datetime.now(timezone.utc).isoformat()})
        db.flush()
        place = db.get(Place, place_id)
        refresh_live(db, place)
