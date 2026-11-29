import math
import uuid
from datetime import datetime, timezone

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, UploadFile
from pydantic import BaseModel, Field, model_validator
from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from . import cache, cloud
from .auth import current_user
from .config import settings
from .db import get_db
from .models import Photo, Place, Report, Ticket
from .services import forecast, live_status, process_photo, refresh_live

router = APIRouter(prefix="/api")
CATEGORIES = "^(clinic|government|consulate|bank|restaurant|store|service|other)$"
IMAGE_TYPES = {"image/jpeg", "image/png", "image/webp"}


def _place(p: Place, db: Session, distance_km: float | None = None) -> dict:
    out = {"id": p.id, "name": p.name, "category": p.category, "address": p.address, "lat": p.lat, "lng": p.lng,
           "queueEnabled": p.queue_enabled, "live": live_status(db, p)}
    if distance_km is not None:
        out["distanceKm"] = round(distance_km, 2)
    return out


def _haversine(lat1, lng1, lat2, lng2) -> float:
    r = 6371.0
    dlat, dlng = math.radians(lat2 - lat1), math.radians(lng2 - lng1)
    a = math.sin(dlat / 2) ** 2 + math.cos(math.radians(lat1)) * math.cos(math.radians(lat2)) * math.sin(dlng / 2) ** 2
    return 2 * r * math.asin(math.sqrt(a))


def _get_place(db: Session, place_id: str) -> Place:
    p = db.get(Place, place_id)
    if p is None:
        raise HTTPException(404, "place not found")
    return p


# ---------------- places ----------------
class PlaceIn(BaseModel):
    name: str = Field(min_length=2, max_length=200)
    category: str = Field(default="other", pattern=CATEGORIES)
    address: str | None = Field(default=None, max_length=300)
    lat: float | None = Field(default=None, ge=-90, le=90)
    lng: float | None = Field(default=None, ge=-180, le=180)
    i_am_the_business: bool = False


@router.post("/places", status_code=201)
def create_place(body: PlaceIn, user: str = Depends(current_user), db: Session = Depends(get_db)):
    p = Place(id=str(uuid.uuid4()), name=body.name, category=body.category, address=body.address,
              lat=body.lat, lng=body.lng, created_by=user, owner_id=user if body.i_am_the_business else None)
    db.add(p)
    db.commit()
    return _place(p, db)


@router.get("/places")
def search_places(q: str | None = None, category: str | None = None, lat: float | None = None,
                  lng: float | None = None, radius_km: float = 25, user: str = Depends(current_user),
                  db: Session = Depends(get_db)):
    query = select(Place)
    if q:
        like = f"%{q.strip()[:100]}%"
        query = query.where(or_(Place.name.ilike(like), Place.address.ilike(like)))
    if category:
        query = query.where(Place.category == category)
    places = db.scalars(query.order_by(Place.name).limit(200)).all()
    if lat is not None and lng is not None:
        ranked = [(p, _haversine(lat, lng, p.lat, p.lng)) for p in places if p.lat is not None and p.lng is not None]
        ranked = sorted([x for x in ranked if x[1] <= radius_km], key=lambda x: x[1])[:50]
        return [_place(p, db, d) for p, d in ranked]
    return [_place(p, db) for p in places[:50]]


@router.get("/places/{place_id}")
def get_place(place_id: str, user: str = Depends(current_user), db: Session = Depends(get_db)):
    p = _get_place(db, place_id)
    return {**_place(p, db), "isOwner": p.owner_id == user}


@router.get("/places/{place_id}/forecast")
def place_forecast(place_id: str, hours: int = 12, user: str = Depends(current_user), db: Session = Depends(get_db)):
    _get_place(db, place_id)
    slots = forecast(db, place_id, min(max(hours, 1), 48))
    known = [s for s in slots if s["predictedWaitMinutes"] is not None]
    best = min(known, key=lambda s: s["predictedWaitMinutes"]) if known else None
    return {"slots": slots, "bestTime": best}


# ---------------- crowd reports ----------------
class ReportIn(BaseModel):
    people_in_line: int | None = Field(default=None, ge=0, le=1000)
    wait_minutes: int | None = Field(default=None, ge=0, le=720)

    @model_validator(mode="after")
    def _one(self):
        if self.people_in_line is None and self.wait_minutes is None:
            raise ValueError("give people_in_line or wait_minutes")
        return self


@router.post("/places/{place_id}/reports", status_code=201)
def add_report(place_id: str, body: ReportIn, user: str = Depends(current_user), db: Session = Depends(get_db)):
    p = _get_place(db, place_id)
    limit_key = f"ratelimit:report:{user}:{place_id}"
    if cache.get_json(limit_key):
        raise HTTPException(429, "one report per place every 5 minutes")
    r = Report(place_id=place_id, user_id=user, people_in_line=body.people_in_line,
               wait_minutes=body.wait_minutes, source="business" if p.owner_id == user else "user")
    db.add(r)
    db.commit()
    cache.set_json(limit_key, True, ttl_seconds=300)
    cloud.publish_report_event({"place_id": place_id, "category": p.category, "people_in_line": r.people_in_line,
                                "wait_minutes": r.wait_minutes, "source": r.source,
                                "created_at": datetime.now(timezone.utc).isoformat()})
    return {"id": r.id, "live": refresh_live(db, p)}


# ---------------- "Now serving" board photos ----------------
@router.post("/places/{place_id}/photos", status_code=201)
async def upload_photo(place_id: str, file: UploadFile, background: BackgroundTasks,
                       user: str = Depends(current_user), db: Session = Depends(get_db)):
    _get_place(db, place_id)
    ctype = (file.content_type or "").split(";")[0]
    if ctype not in IMAGE_TYPES:
        raise HTTPException(415, "use a JPEG, PNG or WebP photo")
    limit = settings.max_upload_mb * 1024 * 1024
    data = await file.read(limit + 1)
    if len(data) > limit:
        raise HTTPException(413, f"photo larger than {settings.max_upload_mb} MB")
    if not data:
        raise HTTPException(400, "empty file")
    photo_id = str(uuid.uuid4())
    raw_key = f"raw/places/{place_id}/{photo_id}"
    cloud.storage().put(raw_key, data, ctype)
    db.add(Photo(id=photo_id, place_id=place_id, user_id=user, content_type=ctype, raw_key=raw_key))
    db.commit()
    if not cloud.queue().send({"photo_id": photo_id}):
        background.add_task(process_photo, {"photo_id": photo_id})
    return {"id": photo_id, "status": "uploaded"}


@router.get("/photos/{photo_id}")
def get_photo(photo_id: str, user: str = Depends(current_user), db: Session = Depends(get_db)):
    p = db.get(Photo, photo_id)
    if p is None or p.user_id != user:
        raise HTTPException(404, "not found")
    return {"id": p.id, "status": p.status, "result": p.result, "error": p.error}


# ---------------- virtual queue (opt-in by the business) ----------------
def _require_owner(p: Place, user: str) -> None:
    if p.owner_id != user:
        raise HTTPException(403, "only the business owner can do this")


@router.post("/places/{place_id}/queue/enable")
def enable_queue(place_id: str, user: str = Depends(current_user), db: Session = Depends(get_db)):
    p = _get_place(db, place_id)
    _require_owner(p, user)
    p.queue_enabled = True
    db.commit()
    return refresh_live(db, p)


@router.post("/places/{place_id}/queue/join", status_code=201)
def join_queue(place_id: str, user: str = Depends(current_user), db: Session = Depends(get_db)):
    p = db.scalar(select(Place).where(Place.id == place_id).with_for_update())   # row lock for numbering
    if p is None:
        raise HTTPException(404, "place not found")
    if not p.queue_enabled:
        raise HTTPException(409, "this place has no virtual queue")
    existing = db.scalar(select(Ticket).where(Ticket.place_id == place_id, Ticket.user_id == user,
                                              Ticket.status == "waiting"))
    if existing:
        result = {"number": existing.number, "nowServing": p.now_serving}
        db.rollback()   # release the row lock
        return result
    p.last_ticket += 1
    t = Ticket(place_id=place_id, user_id=user, number=p.last_ticket)
    db.add(t)
    db.commit()
    refresh_live(db, p)
    return {"number": t.number, "nowServing": p.now_serving}


@router.get("/places/{place_id}/queue/me")
def my_ticket(place_id: str, user: str = Depends(current_user), db: Session = Depends(get_db)):
    p = _get_place(db, place_id)
    t = db.scalar(select(Ticket).where(Ticket.place_id == place_id, Ticket.user_id == user)
                  .order_by(Ticket.created_at.desc()).limit(1))
    if t is None:
        raise HTTPException(404, "no ticket")
    ahead = len(db.scalars(select(Ticket.id).where(Ticket.place_id == place_id, Ticket.status == "waiting",
                                                   Ticket.number < t.number)).all())
    return {"number": t.number, "status": t.status, "nowServing": p.now_serving, "peopleAhead": ahead}


@router.post("/places/{place_id}/queue/next")
def call_next(place_id: str, user: str = Depends(current_user), db: Session = Depends(get_db)):
    p = db.scalar(select(Place).where(Place.id == place_id).with_for_update())
    if p is None:
        raise HTTPException(404, "place not found")
    _require_owner(p, user)
    t = db.scalar(select(Ticket).where(Ticket.place_id == place_id, Ticket.status == "waiting")
                  .order_by(Ticket.number).limit(1))
    if t is None:
        result = {"nowServing": p.now_serving, "message": "nobody waiting"}
        db.rollback()   # release the row lock
        return result
    t.status, t.called_at = "called", datetime.now(timezone.utc)
    p.now_serving = t.number
    upcoming = db.scalars(select(Ticket).where(Ticket.place_id == place_id, Ticket.status == "waiting")
                          .order_by(Ticket.number).limit(3)).all()
    db.commit()
    cloud.notify(t.user_id, f"It's your turn at {p.name} (ticket {t.number}).")
    for i, u in enumerate(upcoming, start=1):
        cloud.notify(u.user_id, f"{p.name}: you are {i} away (ticket {u.number}).")
    refresh_live(db, p)
    return {"nowServing": p.now_serving}
