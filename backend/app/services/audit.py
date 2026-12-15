from __future__ import annotations

import json
import threading
import uuid
from collections import deque
from datetime import datetime, timezone
from typing import Any

from app.config import get_settings

_LOCK = threading.Lock()
_RECENT: deque[dict[str, Any]] = deque(maxlen=500)

SENSITIVE_MARKERS = ("token", "auth", "password", "secret", "key", "code")


def new_request_id() -> str:
    return uuid.uuid4().hex[:12]


def _mask(value: Any) -> Any:
    if value is None or value == "":
        return ""
    text = str(value)
    if len(text) <= 4:
        return "***"
    return f"***{text[-4:]}"


def _scrub(value: Any) -> Any:
    if isinstance(value, dict):
        cleaned: dict[str, Any] = {}
        for key, item in value.items():
            lowered = str(key).lower()
            if any(marker in lowered for marker in SENSITIVE_MARKERS):
                cleaned[key] = _mask(item)
            else:
                cleaned[key] = _scrub(item)
        return cleaned
    if isinstance(value, list):
        return [_scrub(item) for item in value]
    if isinstance(value, str) and len(value) > 500:
        return value[:500] + "..."
    return value


def audit(event: str, **fields: Any) -> dict[str, Any]:
    record: dict[str, Any] = {
        "ts": datetime.now(timezone.utc).isoformat(timespec="milliseconds"),
        "event": event,
    }
    record.update(_scrub(fields))
    line = json.dumps(record, ensure_ascii=False, default=str)
    limit = max(1, min(get_settings().audit_recent_limit, 500))
    with _LOCK:
        _RECENT.append(record)
        if limit and len(_RECENT) > limit:
            while len(_RECENT) > limit:
                _RECENT.popleft()
        try:
            path = get_settings().audit_log_file
            path.parent.mkdir(parents=True, exist_ok=True)
            with path.open("a", encoding="utf-8") as handle:
                handle.write(line + "\n")
        except OSError:
            pass
    return record


def recent_events(limit: int = 50) -> list[dict[str, Any]]:
    size = max(1, min(limit, 500))
    with _LOCK:
        return list(_RECENT)[-size:]
