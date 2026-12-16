from __future__ import annotations

import base64
import hashlib
import json
import secrets
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from app.config import get_settings
from app.db import connect

TASK_COLUMNS = (
    "id, session_id, device_id, platform, action, job_url, job_title, company, payload, "
    "idempotency_key, status, message, result, screenshot, attempts, created_at, updated_at, "
    "claimed_at, finished_at"
)
DEVICE_COLUMNS = "device_id, session_id, name, platform, status, last_seen, created_at"
CODE_ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"
PAIR_TTL_SECONDS = 600
ONLINE_WINDOW_SECONDS = 90


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _age_seconds(value: str) -> float:
    try:
        parsed = datetime.fromisoformat(value)
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=timezone.utc)
        return (datetime.now(timezone.utc) - parsed).total_seconds()
    except ValueError:
        return 1e9


def _hash_token(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def _task_row(row: Any) -> dict[str, Any]:
    item = dict(row)
    try:
        item["payload"] = json.loads(item.get("payload") or "{}")
    except ValueError:
        item["payload"] = {}
    return item


def create_pair_code(session_id: str) -> dict[str, Any]:
    code = "".join(secrets.choice(CODE_ALPHABET) for _ in range(6))
    now = datetime.now(timezone.utc)
    expires_at = (now + timedelta(seconds=PAIR_TTL_SECONDS)).isoformat(timespec="seconds")
    with connect() as conn:
        conn.execute(
            "UPDATE agent_pair_codes SET used = 1 WHERE session_id = ? AND used = 0",
            (session_id,),
        )
        conn.execute(
            "INSERT INTO agent_pair_codes (code, session_id, expires_at, used, created_at) VALUES (?, ?, ?, 0, ?)",
            (code, session_id, expires_at, now.isoformat(timespec="seconds")),
        )
    return {"code": code, "expires_at": expires_at, "expires_in": PAIR_TTL_SECONDS}


def claim_pair_code(code: str, name: str = "", platform: str = "") -> dict[str, Any] | None:
    normalized = "".join(ch for ch in code.upper() if ch.isalnum())
    if not normalized:
        return None
    device_id = "dev-" + secrets.token_hex(6)
    token = secrets.token_urlsafe(32)
    now = _now()
    with connect() as conn:
        conn.execute("BEGIN IMMEDIATE")
        row = conn.execute(
            """
            SELECT id, session_id, expires_at FROM agent_pair_codes
            WHERE code = ? AND used = 0 ORDER BY id DESC LIMIT 1
            """,
            (normalized,),
        ).fetchone()
        if row is None or _age_seconds(str(row["expires_at"])) > 0:
            return None
        session_id = str(row["session_id"])
        conn.execute("UPDATE agent_pair_codes SET used = 1 WHERE id = ?", (row["id"],))
        conn.execute(
            """
            INSERT INTO agent_devices (device_id, session_id, name, platform, token_hash, status, last_seen, created_at)
            VALUES (?, ?, ?, ?, ?, 'active', ?, ?)
            """,
            (device_id, session_id, (name or "本机助手")[:60], (platform or "")[:20], _hash_token(token), now, now),
        )
    return {
        "device_id": device_id,
        "device_token": token,
        "session_id": session_id,
        "poll_interval": 3,
    }


def list_devices(session_id: str) -> list[dict[str, Any]]:
    with connect() as conn:
        rows = conn.execute(
            f"SELECT {DEVICE_COLUMNS} FROM agent_devices WHERE session_id = ? ORDER BY created_at DESC, id DESC",
            (session_id,),
        ).fetchall()
    items: list[dict[str, Any]] = []
    for row in rows:
        item = dict(row)
        online = bool(item.get("last_seen")) and _age_seconds(str(item["last_seen"])) <= ONLINE_WINDOW_SECONDS
        item["online"] = online and item.get("status") == "active"
        items.append(item)
    return items


def revoke_device(session_id: str, device_id: str) -> bool:
    with connect() as conn:
        cursor = conn.execute(
            "UPDATE agent_devices SET status = 'revoked' WHERE session_id = ? AND device_id = ?",
            (session_id, device_id),
        )
        return cursor.rowcount > 0


def get_device_by_token(token: str) -> dict[str, Any] | None:
    token = (token or "").strip()
    if not token:
        return None
    with connect() as conn:
        row = conn.execute(
            f"SELECT {DEVICE_COLUMNS} FROM agent_devices WHERE token_hash = ? AND status = 'active'",
            (_hash_token(token),),
        ).fetchone()
    return dict(row) if row else None


def touch_device(device_id: str) -> None:
    with connect() as conn:
        conn.execute(
            "UPDATE agent_devices SET last_seen = ? WHERE device_id = ?",
            (_now(), device_id),
        )


def create_tasks(session_id: str, tasks: list[dict[str, Any]]) -> dict[str, Any]:
    now = _now()
    created: list[dict[str, Any]] = []
    skipped: list[dict[str, Any]] = []
    with connect() as conn:
        for task in tasks:
            key = str(task.get("idempotency_key") or "")
            existing = None
            if key:
                existing = conn.execute(
                    f"SELECT {TASK_COLUMNS} FROM agent_tasks WHERE session_id = ? AND idempotency_key = ?",
                    (session_id, key),
                ).fetchone()
            if existing is not None:
                item = _task_row(existing)
                if item["status"] in ("pending", "running", "needs_human", "success"):
                    item["skip_reason"] = "重复任务已存在（幂等）"
                    skipped.append(item)
                    continue
                conn.execute(
                    """
                    UPDATE agent_tasks
                    SET status = 'pending', device_id = '', message = '', result = '',
                        screenshot = '', updated_at = ?, finished_at = ''
                    WHERE id = ?
                    """,
                    (now, item["id"]),
                )
                refreshed = conn.execute(
                    f"SELECT {TASK_COLUMNS} FROM agent_tasks WHERE id = ?", (item["id"],)
                ).fetchone()
                created.append(_task_row(refreshed))
                continue
            cursor = conn.execute(
                """
                INSERT INTO agent_tasks
                    (session_id, platform, action, job_url, job_title, company, payload,
                     idempotency_key, status, created_at, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, 'pending', ?, ?)
                """,
                (
                    session_id,
                    str(task.get("platform") or "zhaopin"),
                    str(task.get("action") or "apply"),
                    str(task.get("job_url") or ""),
                    str(task.get("job_title") or ""),
                    str(task.get("company") or ""),
                    json.dumps(task.get("payload") or {}, ensure_ascii=False),
                    key,
                    now,
                    now,
                ),
            )
            row = conn.execute(
                f"SELECT {TASK_COLUMNS} FROM agent_tasks WHERE id = ?", (cursor.lastrowid,)
            ).fetchone()
            created.append(_task_row(row))
    return {"created": created, "skipped": skipped}


def list_tasks(session_id: str, status: str = "", limit: int = 100) -> list[dict[str, Any]]:
    with connect() as conn:
        if status:
            rows = conn.execute(
                f"""
                SELECT {TASK_COLUMNS} FROM agent_tasks
                WHERE session_id = ? AND status = ? ORDER BY id DESC LIMIT ?
                """,
                (session_id, status, max(1, min(limit, 200))),
            ).fetchall()
        else:
            rows = conn.execute(
                f"SELECT {TASK_COLUMNS} FROM agent_tasks WHERE session_id = ? ORDER BY id DESC LIMIT ?",
                (session_id, max(1, min(limit, 200))),
            ).fetchall()
    return [_task_row(row) for row in rows]


def get_task(session_id: str, task_id: int) -> dict[str, Any] | None:
    with connect() as conn:
        row = conn.execute(
            f"SELECT {TASK_COLUMNS} FROM agent_tasks WHERE session_id = ? AND id = ?",
            (session_id, int(task_id)),
        ).fetchone()
    return _task_row(row) if row else None


def cancel_task(session_id: str, task_id: int) -> dict[str, Any] | None:
    now = _now()
    with connect() as conn:
        cursor = conn.execute(
            """
            UPDATE agent_tasks SET status = 'cancelled', message = '用户已取消', updated_at = ?, finished_at = ?
            WHERE session_id = ? AND id = ? AND status IN ('pending', 'needs_human')
            """,
            (now, now, session_id, int(task_id)),
        )
        if cursor.rowcount == 0:
            return None
    return get_task(session_id, task_id)


def claim_next_task(device: dict[str, Any]) -> dict[str, Any] | None:
    session_id = str(device["session_id"])
    device_id = str(device["device_id"])
    now = _now()
    with connect() as conn:
        conn.execute("BEGIN IMMEDIATE")
        row = conn.execute(
            f"""
            SELECT {TASK_COLUMNS} FROM agent_tasks
            WHERE session_id = ? AND status = 'pending'
            ORDER BY id ASC LIMIT 1
            """,
            (session_id,),
        ).fetchone()
        if row is None:
            return None
        updated = conn.execute(
            """
            UPDATE agent_tasks
            SET status = 'running', device_id = ?, claimed_at = ?, updated_at = ?, attempts = attempts + 1
            WHERE id = ? AND status = 'pending'
            """,
            (device_id, now, now, row["id"]),
        )
        if updated.rowcount == 0:
            return None
        fresh = conn.execute(
            f"SELECT {TASK_COLUMNS} FROM agent_tasks WHERE id = ?", (row["id"],)
        ).fetchone()
        return _task_row(fresh)


def update_task_progress(
    device: dict[str, Any],
    task_id: int,
    status: str,
    message: str = "",
    result: Any = None,
    screenshot: bool = False,
) -> dict[str, Any] | None:
    now = _now()
    payload = ""
    if result is not None:
        try:
            payload = json.dumps(result, ensure_ascii=False, default=str)[:8000]
        except (TypeError, ValueError):
            payload = str(result)[:8000]
    fields = ["status = ?", "message = ?", "updated_at = ?"]
    values: list[Any] = [status, message[:500], now]
    if payload:
        fields.append("result = ?")
        values.append(payload)
    if screenshot:
        fields.append("screenshot = ?")
        values.append("1")
    if status in ("success", "failed"):
        fields.append("finished_at = ?")
        values.append(now)
    values.extend([int(task_id), str(device["device_id"])])
    with connect() as conn:
        cursor = conn.execute(
            f"UPDATE agent_tasks SET {', '.join(fields)} WHERE id = ? AND device_id = ?",
            tuple(values),
        )
        if cursor.rowcount == 0:
            return None
        row = conn.execute(
            f"SELECT {TASK_COLUMNS} FROM agent_tasks WHERE id = ?", (int(task_id),)
        ).fetchone()
    return _task_row(row) if row else None


def screenshot_dir() -> Path:
    return Path(get_settings().database_path).parent / "rpa_shots"


def save_screenshot(task_id: int, raw_base64: str) -> bool:
    data = (raw_base64 or "").strip()
    if not data:
        return False
    if "," in data and data[:5].lower() == "data:":
        data = data.split(",", 1)[1]
    try:
        binary = base64.b64decode(data, validate=False)
    except Exception:
        return False
    if len(binary) < 50 or len(binary) > 800_000:
        return False
    is_png = binary[:8] == b"\x89PNG\r\n\x1a\n"
    is_jpg = binary[:3] == b"\xff\xd8\xff"
    if not (is_png or is_jpg):
        return False
    folder = screenshot_dir()
    folder.mkdir(parents=True, exist_ok=True)
    target = folder / f"task_{int(task_id)}.{'png' if is_png else 'jpg'}"
    target.write_bytes(binary)
    return True


def screenshot_path(task_id: int) -> Path | None:
    folder = screenshot_dir()
    for ext in ("jpg", "png"):
        candidate = folder / f"task_{int(task_id)}.{ext}"
        if candidate.is_file():
            return candidate
    return None


def agent_stats(session_id: str) -> dict[str, int]:
    with connect() as conn:
        rows = conn.execute(
            "SELECT status, COUNT(*) AS total FROM agent_tasks WHERE session_id = ? GROUP BY status",
            (session_id,),
        ).fetchall()
    stats = {str(row["status"]): int(row["total"]) for row in rows}
    stats["total"] = sum(stats.values())
    return stats
