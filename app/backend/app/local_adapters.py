"""Local stand-ins for cloud storage and queues, used when CLOUD_PROVIDER=local."""
import json
import logging
import os
from dataclasses import dataclass, field
from typing import Callable

import redis

log = logging.getLogger(__name__)


@dataclass
class Message:
    body: dict
    ack: Callable[[], None] = field(default=lambda: None)
    nack: Callable[[], None] = field(default=lambda: None)


class LocalStorage:
    def __init__(self, root: str):
        self.root = os.path.abspath(root)
        os.makedirs(self.root, exist_ok=True)

    def _path(self, key: str) -> str:
        path = os.path.abspath(os.path.join(self.root, key))
        if not path.startswith(self.root + os.sep):
            raise ValueError("invalid storage key")
        return path

    def put(self, key: str, data: bytes, content_type: str) -> None:
        path = self._path(key)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "wb") as fh:
            fh.write(data)

    def get(self, key: str) -> bytes:
        with open(self._path(key), "rb") as fh:
            return fh.read()

    def delete(self, key: str) -> None:
        try:
            os.remove(self._path(key))
        except FileNotFoundError:
            pass


class RedisQueue:
    """List-based queue with simple retry and a dead-letter list."""

    MAX_ATTEMPTS = 3

    def __init__(self, url: str | None, name: str):
        self.name = name
        self.client = redis.Redis.from_url(url, decode_responses=True) if url else None

    def send(self, body: dict) -> bool:
        if self.client is None:
            return False
        self.client.lpush(self.name, json.dumps({"attempt": 0, "body": body}))
        return True

    def receive(self, wait_seconds: int = 10) -> list[Message]:
        if self.client is None:
            return []
        item = self.client.brpop([self.name], timeout=wait_seconds)
        if not item:
            return []
        envelope = json.loads(item[1])

        def nack():
            envelope["attempt"] += 1
            target = self.name if envelope["attempt"] < self.MAX_ATTEMPTS else f"{self.name}:dead"
            self.client.lpush(target, json.dumps(envelope))

        return [Message(body=envelope["body"], nack=nack)]
