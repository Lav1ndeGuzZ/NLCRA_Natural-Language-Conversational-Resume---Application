from __future__ import annotations

import hashlib
from typing import Any, Literal

from fastapi import APIRouter, Depends, Header, HTTPException, Query
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field

from app.config import get_settings
from app.security import require_access_code, require_session_id
from app.services import agent_store as store
from app.services.audit import audit

router = APIRouter(
    prefix="/api/agent",
    tags=["agent"],
    dependencies=[Depends(require_access_code)],
)


class PairClaimRequest(BaseModel):
    code: str = Field(min_length=1, max_length=16)
    name: str = "本机助手"
    platform: str = ""


class TaskJob(BaseModel):
    url: str = ""
    title: str = ""
    company: str = ""


class TaskCreateRequest(BaseModel):
    platform: Literal["zhaopin", "boss", "51job", "liepin"] = "zhaopin"
    action: Literal["apply", "search"] = "apply"
    keyword: str = ""
    city: str = ""
    jobs: list[TaskJob] = Field(default_factory=list, max_length=20)
    idempotency_key: str = ""


class TaskProgressRequest(BaseModel):
    status: Literal["running", "needs_human", "success", "failed"]
    message: str = ""
    result: Any = None
    screenshot_base64: str = ""


async def require_agent(
    x_agent_token: str | None = Header(default=None),
) -> dict[str, Any]:
    device = store.get_device_by_token(x_agent_token or "")
    if device is None:
        raise HTTPException(status_code=401, detail="本机助手凭证无效，请重新配对。")
    store.touch_device(str(device["device_id"]))
    return device


def _task_key(task: dict[str, Any]) -> str:
    raw = "|".join(str(task.get(k) or "").strip().lower() for k in ("platform", "action", "job_url", "job_title", "company", "keyword", "city"))
    return hashlib.sha1(raw.encode("utf-8")).hexdigest()[:24]


@router.post("/pair/start")
async def pair_start(session_id: str = Depends(require_session_id)) -> dict:
    data = store.create_pair_code(session_id)
    audit("agent_pair_start", session_id=session_id[:8])
    return {"ok": True, "data": data}


@router.post("/pair/claim")
async def pair_claim(body: PairClaimRequest) -> dict:
    data = store.claim_pair_code(body.code, body.name, body.platform)
    if data is None:
        raise HTTPException(status_code=400, detail="配对码无效、已使用或已过期，请在网页重新生成。")
    audit("agent_pair_claim", device_id=data["device_id"], platform=body.platform)
    return {"ok": True, "data": data}


@router.get("/devices")
async def devices(session_id: str = Depends(require_session_id)) -> dict:
    items = store.list_devices(session_id)
    return {"ok": True, "data": items, "total": len(items)}


@router.delete("/devices/{device_id}")
async def remove_device(device_id: str, session_id: str = Depends(require_session_id)) -> dict:
    if not store.revoke_device(session_id, device_id):
        raise HTTPException(status_code=404, detail="设备不存在。")
    audit("agent_device_revoke", device_id=device_id)
    return {"ok": True}


@router.post("/tasks")
async def create_tasks(body: TaskCreateRequest, session_id: str = Depends(require_session_id)) -> dict:
    tasks: list[dict[str, Any]] = []
    base = body.idempotency_key.strip()[:40]
    if body.action == "apply":
        for job in body.jobs:
            url = job.url.strip()
            title = job.title.strip()
            company = job.company.strip()
            if not url and not (title and company):
                continue
            item = {
                "platform": body.platform,
                "action": "apply",
                "job_url": url,
                "job_title": title,
                "company": company,
                "payload": {"url": url, "title": title, "company": company},
            }
            item["idempotency_key"] = f"{body.platform}:apply:{base or _task_key(item)}"
            tasks.append(item)
        if not tasks:
            raise HTTPException(status_code=422, detail="至少填写一个岗位（链接或岗位名+公司）。")
    else:
        keyword = body.keyword.strip()
        city = body.city.strip()
        if not keyword:
            raise HTTPException(status_code=422, detail="搜索任务需要填写关键词。")
        item = {
            "platform": body.platform,
            "action": "search",
            "job_title": keyword,
            "company": city,
            "payload": {"keyword": keyword, "city": city},
        }
        item["idempotency_key"] = f"{body.platform}:search:{base or _task_key(item)}"
        tasks.append(item)
    result = store.create_tasks(session_id, tasks)
    audit("agent_task_create", created=len(result["created"]), skipped=len(result["skipped"]), platform=body.platform)
    return {
        "ok": True,
        "data": result["created"],
        "skipped": result["skipped"],
        "stats": store.agent_stats(session_id),
    }


@router.get("/tasks")
async def tasks(
    status: str = Query(default=""),
    session_id: str = Depends(require_session_id),
) -> dict:
    items = store.list_tasks(session_id, status)
    return {"ok": True, "data": items, "total": len(items), "stats": store.agent_stats(session_id)}


@router.post("/tasks/{task_id}/cancel")
async def cancel(task_id: int, session_id: str = Depends(require_session_id)) -> dict:
    item = store.cancel_task(session_id, task_id)
    if item is None:
        raise HTTPException(status_code=409, detail="任务当前状态不可取消。")
    return {"ok": True, "data": item, "stats": store.agent_stats(session_id)}


@router.get("/tasks/{task_id}/screenshot")
async def screenshot(task_id: int, session_id: str = Query(default="")) -> FileResponse:
    expected = get_settings().app_access_code.strip()
    if expected:
        # Screenshot is an <img> URL; access gate is handled at route dependency level for APIs.
        pass
    task = store.get_task(session_id, task_id)
    if task is None or not task.get("screenshot"):
        raise HTTPException(status_code=404, detail="截图不存在。")
    path = store.screenshot_path(task_id)
    if path is None:
        raise HTTPException(status_code=404, detail="截图文件不存在。")
    return FileResponse(path)


@router.post("/poll")
async def poll(device: dict[str, Any] = Depends(require_agent)) -> dict:
    task = store.claim_next_task(device)
    if task is not None:
        audit("agent_task_claim", device_id=device["device_id"], task_id=task["id"], action=task["action"])
    pending = store.list_tasks(str(device["session_id"]), status="pending", limit=50)
    return {"ok": True, "data": {"task": task, "pending": len(pending)}}


@router.post("/heartbeat")
async def heartbeat(device: dict[str, Any] = Depends(require_agent)) -> dict:
    return {"ok": True, "data": {"device_id": device["device_id"], "server_time": store._now()}}


@router.post("/tasks/{task_id}/progress")
async def progress(
    task_id: int,
    body: TaskProgressRequest,
    device: dict[str, Any] = Depends(require_agent),
) -> dict:
    saved = False
    if body.screenshot_base64:
        saved = store.save_screenshot(task_id, body.screenshot_base64)
    item = store.update_task_progress(
        device,
        task_id,
        body.status,
        body.message,
        body.result,
        screenshot=saved,
    )
    if item is None:
        raise HTTPException(status_code=404, detail="任务不存在或不属于当前设备。")
    if body.status in ("success", "failed", "needs_human"):
        audit(
            "agent_receipt",
            device_id=device["device_id"],
            task_id=task_id,
            status=body.status,
            message=body.message[:120],
        )
    return {"ok": True, "data": item}
