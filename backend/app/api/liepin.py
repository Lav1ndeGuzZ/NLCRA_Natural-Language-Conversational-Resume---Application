from __future__ import annotations

import json
import time
from typing import Any

from fastapi import APIRouter, Depends, HTTPException

from app.config import get_settings
from app.models.schemas import ApplyRequest, JobSearchRequest
from app.security import require_access_code, require_liepin_token, require_session_id
from app.services.audit import audit, new_request_id
from app.services.liepin import LiepinClient, LiepinError
from app.services.store import claim_liepin_apply, finish_liepin_apply

router = APIRouter(
    prefix="/api/liepin",
    tags=["liepin"],
    dependencies=[Depends(require_access_code)],
)


def _extract_items(data: Any) -> list[Any]:
    if isinstance(data, list):
        return data
    if not isinstance(data, dict):
        return []
    for key in ("jobs", "list", "data", "result", "items"):
        value = data.get(key)
        if isinstance(value, list):
            return value
        if isinstance(value, dict):
            nested = _extract_items(value)
            if nested:
                return nested
    return []


def _job_identity(item: Any) -> str:
    if isinstance(item, dict):
        for key in ("jobId", "job_id", "id"):
            value = item.get(key)
            if value not in (None, ""):
                return f"{key}:{value}"
    return repr(item)[:200]


def _load_json(raw: str | None) -> Any:
    if not raw:
        return {}
    try:
        return json.loads(raw)
    except ValueError:
        return {"raw": raw}


@router.get("/resume")
async def get_resume(token: str = Depends(require_liepin_token)) -> dict:
    try:
        data = await LiepinClient(token).get_resume()
        return {"ok": True, "data": data}
    except LiepinError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.message) from exc


@router.post("/jobs/search")
async def search_jobs(
    body: JobSearchRequest,
    token: str = Depends(require_liepin_token),
) -> dict:
    payload: dict[str, Any] = {
        "jobName": body.job_name,
        "address": body.address,
        "salaryFloor": body.salary_floor,
        "salaryCap": body.salary_cap,
        "salaryKind": body.salary_kind,
        "workExperience": body.work_experience,
        "eduLevel": body.edu_level,
        "compNature": body.comp_nature,
        "companyName": body.company_name,
        "page": body.page,
    }
    payload = {key: value for key, value in payload.items() if value not in (None, "")}
    try:
        client = LiepinClient(token)
        merged: list[Any] = []
        seen: set[str] = set()
        fetched_pages = 0
        cached_any = False
        degraded_any = False
        stale_any = False
        degraded_reason = ""
        for offset in range(body.pages):
            payload["page"] = body.page + offset
            try:
                data, meta = await client.search_jobs_cached(payload)
            except LiepinError as exc:
                if merged:
                    degraded_any = True
                    degraded_reason = exc.message
                    break
                raise
            fetched_pages += 1
            cached_any = cached_any or meta["cached"]
            degraded_any = degraded_any or meta["degraded"]
            stale_any = stale_any or meta["stale"]
            items = _extract_items(data)
            if not items:
                break
            added = 0
            for item in items:
                identity = _job_identity(item)
                if identity in seen:
                    continue
                seen.add(identity)
                merged.append(item)
                added += 1
            if added == 0:
                break
        response: dict[str, Any] = {
            "ok": True,
            "data": merged,
            "pages": fetched_pages,
            "total": len(merged),
            "cached": cached_any,
            "degraded": degraded_any,
            "stale": stale_any,
        }
        if degraded_reason:
            response["degraded_reason"] = degraded_reason
        return response
    except LiepinError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.message) from exc


@router.post("/apply")
async def apply_job(
    body: ApplyRequest,
    token: str = Depends(require_liepin_token),
    session_id: str = Depends(require_session_id),
) -> dict:
    settings = get_settings()
    request_id = new_request_id()
    state, row = claim_liepin_apply(
        session_id,
        body.job_id,
        body.job_kind,
        request_id,
        body.idempotency_key,
        settings.liepin_apply_pending_seconds,
    )
    if state == "duplicate":
        audit(
            "liepin_apply",
            request_id=row.get("request_id"),
            session_id=session_id,
            job_id=body.job_id,
            job_kind=body.job_kind,
            result="duplicate",
            duplicate=True,
        )
        return {
            "ok": True,
            "duplicate": True,
            "request_id": row.get("request_id"),
            "data": _load_json(row.get("response")),
        }
    if state == "pending":
        audit(
            "liepin_apply",
            request_id=row.get("request_id"),
            session_id=session_id,
            job_id=body.job_id,
            job_kind=body.job_kind,
            result="in_progress",
            duplicate=True,
        )
        raise HTTPException(
            status_code=409,
            detail="该岗位的投递请求正在处理中，请勿重复提交。",
        )

    started = time.perf_counter()
    try:
        data = await LiepinClient(token).apply_job(
            {"jobId": body.job_id, "jobKind": body.job_kind}
        )
    except LiepinError as exc:
        finish_liepin_apply(
            session_id,
            body.job_id,
            body.job_kind,
            status="failed",
            error=exc.message,
        )
        audit(
            "liepin_apply",
            request_id=request_id,
            session_id=session_id,
            job_id=body.job_id,
            job_kind=body.job_kind,
            result="failed",
            duplicate=False,
            error=exc.message,
            duration_ms=round((time.perf_counter() - started) * 1000, 1),
        )
        raise HTTPException(status_code=exc.status_code, detail=exc.message) from exc

    finish_liepin_apply(
        session_id,
        body.job_id,
        body.job_kind,
        status="success",
        response=data,
    )
    audit(
        "liepin_apply",
        request_id=request_id,
        session_id=session_id,
        job_id=body.job_id,
        job_kind=body.job_kind,
        result="success",
        duplicate=False,
        duration_ms=round((time.perf_counter() - started) * 1000, 1),
    )
    return {"ok": True, "duplicate": False, "request_id": request_id, "data": data}
