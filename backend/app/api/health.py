from __future__ import annotations

import time

from fastapi import APIRouter, Depends, Query
from fastapi.responses import JSONResponse

from app.config import get_settings
from app.db import db_health
from app.models.schemas import HealthResponse
from app.security import require_access_code
from app.services.audit import recent_events
from app.services.resilience import breaker_snapshot, search_cache
from app.services.store import liepin_apply_stats

router = APIRouter(prefix="/api", tags=["system"])


def _health_checks() -> tuple[dict[str, object], bool]:
    db = db_health()
    breakers = {item["name"]: item["state"] for item in breaker_snapshot()}
    healthy = bool(db.get("ok")) and bool(db.get("writable"))
    checks: dict[str, object] = {
        "db": db,
        "breakers": breakers,
        "cache": search_cache.stats(),
        "liepin_applies": liepin_apply_stats(),
    }
    return checks, healthy


@router.get("/health", response_model=HealthResponse)
async def health() -> HealthResponse:
    settings = get_settings()
    checks, healthy = _health_checks()
    return HealthResponse(
        status="ok" if healthy else "degraded",
        version=settings.version,
        environment=settings.environment,
        demo_mode=settings.demo_mode,
        deepseek_configured=settings.deepseek_configured,
        access_code_required=bool(settings.app_access_code.strip()),
        liepin_base_url=settings.liepin_base_url,
        readiness="ready" if healthy else "not_ready",
        checks=checks,
    )


@router.get("/health/live")
async def liveness() -> dict:
    settings = get_settings()
    return {
        "status": "ok",
        "service": settings.app_name,
        "version": settings.version,
        "ts": round(time.time(), 3),
    }


@router.get("/health/ready")
async def readiness() -> JSONResponse:
    db = db_health()
    disk_free = float(db.get("disk_free_mb") or 0)
    ready = bool(db.get("ok")) and bool(db.get("writable")) and disk_free >= 10
    body = {
        "status": "ready" if ready else "not_ready",
        "checks": {
            "db": db,
            "breakers": {item["name"]: item["state"] for item in breaker_snapshot()},
        },
    }
    return JSONResponse(status_code=200 if ready else 503, content=body)


@router.get("/ops/status")
async def ops_status(
    _: None = Depends(require_access_code),
    limit: int = Query(default=20, ge=1, le=200),
) -> dict:
    settings = get_settings()
    checks, healthy = _health_checks()
    return {
        "ok": healthy,
        "readiness": "ready" if healthy else "not_ready",
        "settings": {
            "demo_mode": settings.demo_mode,
            "deepseek_configured": settings.deepseek_configured,
            "liepin_retry_attempts": settings.liepin_retry_attempts,
            "liepin_circuit_fail_threshold": settings.liepin_circuit_fail_threshold,
            "liepin_circuit_reset_seconds": settings.liepin_circuit_reset_seconds,
            "liepin_cache_ttl_seconds": settings.liepin_cache_ttl_seconds,
            "liepin_max_concurrency": settings.liepin_max_concurrency,
            "liepin_apply_pending_seconds": settings.liepin_apply_pending_seconds,
        },
        "checks": checks,
        "audit_recent": recent_events(limit),
    }


@router.get("/config")
async def public_config(_: None = Depends(require_access_code)) -> dict:
    settings = get_settings()
    return {
        "app_name": settings.app_name,
        "version": settings.version,
        "demo_mode": settings.demo_mode,
        "deepseek_configured": settings.deepseek_configured,
        "deepseek_model": settings.deepseek_model,
        "access_code_required": bool(settings.app_access_code.strip()),
    }
