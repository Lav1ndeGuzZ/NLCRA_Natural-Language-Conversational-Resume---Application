from __future__ import annotations

import asyncio
import json
from collections.abc import AsyncIterator

from fastapi import APIRouter, Depends, Header, HTTPException
from fastapi.responses import StreamingResponse
from pydantic import ValidationError

from app.config import get_settings
from app.demo_data import DEMO_CHAT_REPLY, DEMO_RESUME
from app.models.resume import ResumeData, missing_fields
from app.models.schemas import ChatRequest, ChatResponse, SaveChatRequest
from app.security import require_access_code, require_session_id, resolve_deepseek_key
from app.services.deepseek import DeepSeekClient, DeepSeekError, DeepSeekNotConfigured
from app.services.extract import ExtractionError, extract_resume
from app.services.resume_gaps import Gap, build_gaps, format_resume_context
from app.services.store import load_chat, save_chat

router = APIRouter(
    prefix="/api/llm",
    tags=["llm"],
    dependencies=[Depends(require_access_code)],
)

SYSTEM_PROMPT = """你是 NLCRA 求职工作台的简历信息整理助手。用户用自然语言讲述自己的经历，你负责识别、提炼并结构化成简历内容，覆盖基本信息、教育经历、工作经历、项目经历、技能、自我评价与求职意向。

工作方式：
1. 不做引导式问卷，不按固定顺序逐项让用户填表。用户说到什么就提炼什么；用户一次说很多时，把多类信息一起归类整理。
2. 每次回复先用简短要点回显「本轮新识别到的信息」，按 基本信息 / 教育经历 / 工作经历 / 项目经历 / 技能 / 求职意向 分类，没提到的类别不写；不要整段复述结构化快照。
3. 回显之后才允许追问，且必须遵守以下硬约束：
   - 只能针对下方【待补全或需澄清的字段】清单里的条目提问，一次最多 2 个，优先取清单靠前的条目。
   - 追问内容必须与该条目的字段、原因、建议追问直接对应；可以改成更自然的说法，但不得改变要补的字段。
   - 不得询问清单之外的信息，不得问与简历字段无关的闲聊问题，不得重复索要用户已经明确提供过的信息，不得要求用户按模板重填整份简历。
   - 清单为空时不要追问，只确认已整理完成并提示可点「整理成简历」查看与导出。
4. 只使用用户明确说过的事实，不编造公司、学校、时间、数字；用户表述模糊时，引用原词并请其说具体，不要自行替换成具体值。
5. 中文、简洁、分点、可复制；涉及投递、修改简历等外部动作时先让用户确认。"""

SSE_HEADERS = {
    "Cache-Control": "no-cache, no-transform",
    "Connection": "keep-alive",
    "X-Accel-Buffering": "no",
}


def _sse(payload: dict) -> str:
    return f"data: {json.dumps(payload, ensure_ascii=False)}\n\n"


def _payload(resume: ResumeData, gaps: list[Gap]) -> dict:
    return {
        "resume": resume.model_dump(),
        "missing": missing_fields(resume),
        "gaps": [gap.as_dict() for gap in gaps],
    }


MISSING_KEY_DETAIL = "未配置 DeepSeek Key，请在「连接配置」填写，或由部署者设置 DEEPSEEK_API_KEY。"


async def _snapshot(messages: list[dict[str, str]], api_key: str) -> tuple[ResumeData, list[Gap], str]:
    settings = get_settings()
    if not api_key:
        resume = ResumeData.model_validate(DEMO_RESUME) if settings.demo_mode else ResumeData()
    else:
        try:
            resume = await extract_resume(messages, api_key=api_key)
        except (ExtractionError, DeepSeekNotConfigured, DeepSeekError, ValidationError):
            resume = ResumeData()
    gaps = build_gaps(resume)
    system = SYSTEM_PROMPT + "\n\n" + format_resume_context(resume, gaps)
    return resume, gaps, system


def _with_system(messages: list[dict[str, str]], system: str) -> list[dict[str, str]]:
    return [{"role": "system", "content": system}, *[item for item in messages if item.get("role") != "system"]]


async def _demo_stream(resume: ResumeData, gaps: list[Gap]) -> AsyncIterator[str]:
    yield _sse({"model": "demo", "demo": True})
    for index in range(0, len(DEMO_CHAT_REPLY), 8):
        yield _sse({"delta": DEMO_CHAT_REPLY[index : index + 8]})
        await asyncio.sleep(0.04)
    yield _sse({"done": True, "model": "demo", "demo": True, **_payload(resume, gaps)})


@router.get("/history")
async def read_history(session_id: str = Depends(require_session_id)) -> dict:
    messages, updated_at = load_chat(session_id)
    return {"ok": True, "data": messages, "updated_at": updated_at}


@router.put("/history")
async def write_history(
    body: SaveChatRequest,
    session_id: str = Depends(require_session_id),
) -> dict:
    updated_at = save_chat(session_id, [message.model_dump() for message in body.messages])
    return {"ok": True, "updated_at": updated_at}


@router.post("/verify")
async def verify_key(
    x_deepseek_key: str | None = Header(default=None),
) -> dict:
    settings = get_settings()
    api_key = resolve_deepseek_key(x_deepseek_key)
    if not api_key:
        raise HTTPException(status_code=400, detail="请先填写 DeepSeek API Key。")
    try:
        content = await DeepSeekClient(api_key=api_key).chat(
            [{"role": "user", "content": "请只回复 OK"}], temperature=0
        )
    except DeepSeekNotConfigured as exc:
        raise HTTPException(status_code=400, detail="请先填写 DeepSeek API Key。") from exc
    except DeepSeekError as exc:
        raise HTTPException(status_code=exc.status_code, detail=str(exc)) from exc
    return {"ok": True, "model": settings.deepseek_model, "message": (content or "").strip()[:40]}


@router.post("/chat", response_model=ChatResponse)
async def chat(
    body: ChatRequest,
    x_deepseek_key: str | None = Header(default=None),
) -> ChatResponse:
    settings = get_settings()
    api_key = resolve_deepseek_key(x_deepseek_key)
    raw = [message.model_dump() for message in body.messages]
    resume, gaps, system = await _snapshot(raw, api_key)
    messages = _with_system(raw, system)

    if not api_key:
        if settings.demo_mode:
            return ChatResponse(
                content=DEMO_CHAT_REPLY, model="demo", demo=True, **_payload(resume, gaps)
            )
        raise HTTPException(status_code=503, detail=MISSING_KEY_DETAIL)

    try:
        content = await DeepSeekClient(api_key=api_key).chat(messages, temperature=body.temperature)
        return ChatResponse(
            content=content, model=settings.deepseek_model, **_payload(resume, gaps)
        )
    except DeepSeekNotConfigured as exc:
        raise HTTPException(status_code=503, detail=MISSING_KEY_DETAIL) from exc
    except DeepSeekError as exc:
        raise HTTPException(status_code=exc.status_code, detail=str(exc)) from exc


@router.post("/chat/stream")
async def chat_stream(
    body: ChatRequest,
    x_deepseek_key: str | None = Header(default=None),
) -> StreamingResponse:
    settings = get_settings()
    api_key = resolve_deepseek_key(x_deepseek_key)
    raw = [message.model_dump() for message in body.messages]
    resume, gaps, system = await _snapshot(raw, api_key)
    messages = _with_system(raw, system)

    if not api_key:
        if settings.demo_mode:
            return StreamingResponse(
                _demo_stream(resume, gaps), media_type="text/event-stream", headers=SSE_HEADERS
            )
        raise HTTPException(status_code=503, detail=MISSING_KEY_DETAIL)

    async def event_stream() -> AsyncIterator[str]:
        yield _sse({"model": settings.deepseek_model, "demo": False})
        try:
            async for delta in DeepSeekClient(api_key=api_key).stream(messages, temperature=body.temperature):
                yield _sse({"delta": delta})
        except DeepSeekNotConfigured:
            yield _sse({"error": MISSING_KEY_DETAIL})
            return
        except DeepSeekError as exc:
            yield _sse({"error": str(exc)})
            return
        except asyncio.CancelledError:
            raise
        yield _sse({"done": True, "model": settings.deepseek_model, "demo": False, **_payload(resume, gaps)})

    return StreamingResponse(
        event_stream(), media_type="text/event-stream", headers=SSE_HEADERS
    )
