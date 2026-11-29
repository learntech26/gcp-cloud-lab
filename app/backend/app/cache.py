"""Small JSON cache. Uses Redis when REDIS_URL is set (ElastiCache / Azure Cache for
Redis / Memorystore), otherwise an in-process dict so the app still runs locally."""
import json
import logging
import time

import redis

from .config import settings

log = logging.getLogger(__name__)

_client = (
    redis.Redis.from_url(settings.redis_url, decode_responses=True, socket_timeout=2, socket_connect_timeout=2)
    if settings.redis_url
    else None
)
_memory: dict[str, tuple[float, object]] = {}


def client():
    return _client


def get_json(key: str):
    if _client is not None:
        try:
            raw = _client.get(key)
            return json.loads(raw) if raw else None
        except redis.RedisError:
            log.warning("cache get failed", extra={"key": key})
            return None
    item = _memory.get(key)
    if item and item[0] > time.time():
        return item[1]
    return None


def set_json(key: str, value, ttl_seconds: int = 60) -> None:
    if _client is not None:
        try:
            _client.set(key, json.dumps(value, default=str), ex=ttl_seconds)
        except redis.RedisError:
            log.warning("cache set failed", extra={"key": key})
        return
    _memory[key] = (time.time() + ttl_seconds, value)


def delete(key: str) -> None:
    if _client is not None:
        try:
            _client.delete(key)
        except redis.RedisError:
            pass
        return
    _memory.pop(key, None)


def ping() -> bool:
    if _client is None:
        return True
    try:
        return bool(_client.ping())
    except redis.RedisError:
        return False
