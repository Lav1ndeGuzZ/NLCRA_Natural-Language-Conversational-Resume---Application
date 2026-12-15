from __future__ import annotations

import asyncio
import random
import time
from contextlib import asynccontextmanager
from dataclasses import dataclass
from typing import Any, AsyncIterator, Callable

from app.config import get_settings


class CircuitOpenError(Exception):
    def __init__(self, name: str) -> None:
        super().__init__(f"{name} 已熔断")
        self.name = name


@dataclass
class CircuitBreaker:
    name: str
    fail_threshold: int = 5
    reset_seconds: float = 30.0
    state: str = "closed"
    failures: int = 0
    trips: int = 0
    successes: int = 0
    last_error: str = ""
    opened_at: float = 0.0
    probe_in_flight: bool = False

    def before_call(self) -> None:
        if self.state == "open":
            if time.monotonic() - self.opened_at >= self.reset_seconds:
                self.state = "half_open"
                self.probe_in_flight = False
            else:
                raise CircuitOpenError(self.name)
        if self.state == "half_open":
            if self.probe_in_flight:
                raise CircuitOpenError(self.name)
            self.probe_in_flight = True

    def record_success(self) -> None:
        self.successes += 1
        if self.state == "half_open":
            self.state = "closed"
            self.failures = 0
            self.probe_in_flight = False
        else:
            self.failures = 0

    def record_failure(self, error: str = "") -> None:
        self.last_error = error[:200]
        if self.state == "half_open":
            self.state = "open"
            self.opened_at = time.monotonic()
            self.trips += 1
            self.probe_in_flight = False
            return
        self.failures += 1
        if self.failures >= self.fail_threshold:
            self.state = "open"
            self.opened_at = time.monotonic()
            self.trips += 1
            self.probe_in_flight = False

    def snapshot(self) -> dict[str, Any]:
        retry_in = 0.0
        if self.state == "open":
            retry_in = max(0.0, self.reset_seconds - (time.monotonic() - self.opened_at))
        return {
            "name": self.name,
            "state": self.state,
            "failures": self.failures,
            "fail_threshold": self.fail_threshold,
            "trips": self.trips,
            "successes": self.successes,
            "last_error": self.last_error,
            "retry_in_seconds": round(retry_in, 2),
        }


_BREAKERS: dict[str, CircuitBreaker] = {}
_LIMITERS: dict[str, asyncio.Semaphore] = {}


def breaker_for(
    name: str,
    *,
    fail_threshold: int | None = None,
    reset_seconds: float | None = None,
) -> CircuitBreaker:
    threshold = fail_threshold if fail_threshold is not None else 5
    reset = reset_seconds if reset_seconds is not None else 30.0
    existing = _BREAKERS.get(name)
    if existing is None:
        existing = CircuitBreaker(name=name, fail_threshold=threshold, reset_seconds=reset)
        _BREAKERS[name] = existing
    else:
        existing.fail_threshold = threshold
        existing.reset_seconds = reset
    return existing


def liepin_breaker() -> CircuitBreaker:
    settings = get_settings()
    return breaker_for(
        "liepin",
        fail_threshold=settings.liepin_circuit_fail_threshold,
        reset_seconds=settings.liepin_circuit_reset_seconds,
    )


def deepseek_breaker() -> CircuitBreaker:
    settings = get_settings()
    return breaker_for(
        "deepseek",
        fail_threshold=settings.deepseek_circuit_fail_threshold,
        reset_seconds=settings.deepseek_circuit_reset_seconds,
    )


def breaker_snapshot() -> list[dict[str, Any]]:
    return [item.snapshot() for item in _BREAKERS.values()]


def reset_resilience() -> None:
    _BREAKERS.clear()
    _LIMITERS.clear()


@asynccontextmanager
async def concurrency_slot(name: str, limit: int) -> AsyncIterator[None]:
    semaphore = _LIMITERS.get(name)
    if semaphore is None:
        semaphore = asyncio.Semaphore(max(1, limit))
        _LIMITERS[name] = semaphore
    async with semaphore:
        yield


def backoff_delay(attempt: int, base: float, maximum: float) -> float:
    raw = min(maximum, base * (2 ** max(0, attempt - 1)))
    return raw + random.uniform(0, raw * 0.2)


class TTLCache:
    def __init__(self, max_entries: int = 200) -> None:
        self.max_entries = max_entries
        self._items: dict[str, tuple[float, float, Any]] = {}
        self.hits = 0
        self.misses = 0
        self.stale_hits = 0

    def get(self, key: str) -> Any:
        item = self._items.get(key)
        if item is None:
            self.misses += 1
            return None
        expires_at, _, value = item
        if expires_at < time.monotonic():
            self.misses += 1
            return None
        self.hits += 1
        return value

    def get_stale(self, key: str, max_age_seconds: float) -> Any:
        item = self._items.get(key)
        if item is None:
            return None
        _, stored_at, value = item
        if time.monotonic() - stored_at > max_age_seconds:
            return None
        self.stale_hits += 1
        return value

    def set(self, key: str, value: Any, ttl_seconds: float) -> None:
        now = time.monotonic()
        self._items[key] = (now + max(0.0, ttl_seconds), now, value)
        if len(self._items) > self.max_entries:
            expired = [k for k, item in self._items.items() if item[0] < now]
            for key_name in expired:
                self._items.pop(key_name, None)
            while len(self._items) > self.max_entries:
                oldest = min(self._items, key=lambda k: self._items[k][1])
                self._items.pop(oldest, None)

    def clear(self) -> None:
        self._items.clear()

    def stats(self) -> dict[str, int]:
        return {
            "entries": len(self._items),
            "hits": self.hits,
            "misses": self.misses,
            "stale_hits": self.stale_hits,
            "max_entries": self.max_entries,
        }


search_cache = TTLCache(max_entries=200)
