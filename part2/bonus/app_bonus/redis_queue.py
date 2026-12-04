"""Atomic lab queue backed by Redis (RPUSH / LPOP)."""

from __future__ import annotations

import redis

MAX_NAME_LENGTH = 40


def validate_name(name: str) -> str:
    if not isinstance(name, str):
        raise ValueError("name must be a string")
    if "\n" in name or "\r" in name:
        raise ValueError("name must not contain newlines")
    cleaned = name.strip()
    if not cleaned or len(cleaned) > MAX_NAME_LENGTH:
        raise ValueError("name must be between 1 and 40 characters")
    return cleaned


class RedisQueue:
    """Thread-safe, multi-replica atomic queue stored in a Redis list."""

    def __init__(self, client: redis.Redis, key: str = "lab:queue") -> None:
        self.client = client
        self.key = key

    def join(self, name: str) -> int:
        """Atomically append name and return the new queue length via RPUSH."""
        cleaned = validate_name(name)
        return int(self.client.rpush(self.key, cleaned))

    def take(self) -> str:
        """Atomically pop the first name via LPOP; raise LookupError if empty."""
        item = self.client.lpop(self.key)
        if item is None:
            raise LookupError("queue is empty")
        return str(item)

    def length(self) -> int:
        """Return the current shared queue length from Redis."""
        return int(self.client.llen(self.key))
