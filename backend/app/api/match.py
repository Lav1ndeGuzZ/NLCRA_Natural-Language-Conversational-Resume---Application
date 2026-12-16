from __future__ import annotations

from fastapi import APIRouter, Depends, Header, HTTPException

from app.config import get_settings
from app.models.match import MatchRequest, MatchResponse
from app.models.resume import ResumeData
from app.security import require_access_code, resolve_deepseek_key
from app.services.audit import audit
from app.services.deepseek import DeepSeekError, DeepSeekNotConfigured
from app.services.match import llm_match, rule_match

router = APIRouter(
    prefix="/api/match",
    tags=["match"],
    dependencies=[Depends(require_access_code)],
)


def _rule_results(resume: ResumeData, jobs) -> list:
    results = []
    for index, job in enumerate(jobs):
        item = rule_match(resume, job)
        item.index = index
        results.append(item)
    return results


@router.post("/score", response_model=MatchResponse)
async def score_jobs(
    body: MatchRequest,
    x_deepseek_key: str | None = Header(default=None),
) -> MatchResponse:
    settings = get_settings()
    api_key = resolve_deepseek_key(x_deepseek_key)
    resume = ResumeData.model_validate(body.resume)

    if not api_key:
        reason = "未配置 DeepSeek Key，已使用规则匹配"
        audit("match_degraded", reason=reason, jobs=len(body.jobs))
        return MatchResponse(
            results=_rule_results(resume, body.jobs),
            model="rule",
            demo=True,
            degraded_reason=reason,
        )

    try:
        results = await llm_match(resume, body.jobs, api_key=api_key)
    except (DeepSeekNotConfigured, DeepSeekError, ValueError) as exc:
        reason = f"DeepSeek 不可用，已降级为规则匹配：{exc}"
        audit("match_degraded", reason=reason[:200], jobs=len(body.jobs))
        return MatchResponse(
            results=_rule_results(resume, body.jobs),
            model="rule",
            demo=True,
            degraded_reason=reason,
        )
    except Exception as exc:  # noqa: BLE001 - degrade instead of blocking the user
        raise HTTPException(status_code=502, detail=f"匹配分析失败：{exc}") from exc

    return MatchResponse(results=results, model=settings.deepseek_model)
