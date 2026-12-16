from __future__ import annotations

import json
import re
from typing import Any

from app.models.resume import ResumeData
from app.services.deepseek import DeepSeekClient

EXTRACT_SYSTEM_PROMPT = """你是简历信息抽取器。输入是一段求职者的自然语言自述（可能由多轮用户消息拼接而成），你要把其中关于求职者本人的事实识别、提炼并结构化成 JSON。

输出必须是一个 JSON 对象，字段固定如下（缺失的信息留空字符串或空数组，不要编造）：
{
  "basics": {"name": "", "sex": "", "birthday": "", "city": "", "phone": "", "email": "", "wechat": ""},
  "selfAssess": "",
  "education": [{"school": "", "major": "", "degree": "", "gpa": "", "start": "", "end": ""}],
  "work": [{"company": "", "title": "", "start": "", "end": "", "description": "", "highlights": ["..."]}],
  "projects": [{"name": "", "role": "", "start": "", "end": "", "description": "", "tech": ["..."]}],
  "skills": [{"name": "", "level": ""}],
  "jobWant": {"jobtitle": "", "city": "", "salaryLow": null, "salaryHigh": null, "salaryMonths": null, "workType": ""}
}

提取规则：
1. 只用输入中用户明确说过的本人事实。不要推断、不要补写、不要美化、不要用常识补全公司/学校/时间/数字。
2. 分类归属：
   - 学校、专业、学历、GPA/排名/均分、就读时间 → education，GPA/排名/均分统一放 gpa。
   - 企业实习、全职、兼职中的公司、岗位、职责、成果 → work；成果写 highlights，一句一条，优先带数字/比例/规模/时长的表述。
   - 课程设计、科研、竞赛、开源、个人作品、校内项目 → projects；用到的语言/框架/工具写 tech。
   - 语言、框架、工具、证书、能力词及熟练度 → skills，level 只写用户明示的「精通/熟练/了解」等，没说就留空。
   - 目标岗位、意向城市、期望薪资、工作类型（校招/社招/实习） → jobWant。
   - 姓名、性别、生日、所在城市、手机、邮箱、微信 → basics。
   - 对自身能力的概括性定位 → selfAssess；不要把具体经历塞进 selfAssess。
3. 同一事实只出现一次：同一段经历/项目/技能合并成一条，不要重复；不要把同一句话既写进 work 又写进 projects。
4. 时间统一为 YYYY-MM 或 YYYY，进行中写「至今」；用户只说了「大三」「去年」等相对时间，如实写成原词，不要推算。
5. 表述笼统的信息（「某公司」「大概几年」「做过一些项目」「比较熟」）如实保留原词，不要替换成具体值，以便后续针对性澄清。
6. salaryLow / salaryHigh / salaryMonths 是整数，单位 K，例如「25-35K·14 薪」→ 25、35、14；没说就写 null。
7. 每个数组元素只保留有实质内容的一条，不要输出全空的占位条目。
8. 只输出 JSON，不要 Markdown、不要解释。"""

PLACEHOLDERS = {"", "无", "暂无", "不详", "未知", "待补充", "待定", "保密", "n/a", "na", "-", "--", "null", "none", "没说", "未提供"}
LIMITS = {
    "education": 6,
    "work": 10,
    "projects": 10,
    "skills": 20,
}


class ExtractionError(Exception):
    pass


def _loads(raw: str) -> dict[str, Any]:
    text = raw.strip()
    if text.startswith("```"):
        text = text.split("\n", 1)[-1]
        if text.rstrip().endswith("```"):
            text = text.rstrip()[:-3]
    start = text.find("{")
    end = text.rfind("}")
    if start == -1 or end == -1 or end <= start:
        raise ExtractionError("模型未返回 JSON。")
    try:
        data = json.loads(text[start : end + 1])
    except ValueError as exc:
        raise ExtractionError("模型返回的 JSON 无法解析。") from exc
    if not isinstance(data, dict):
        raise ExtractionError("模型返回的 JSON 结构不是对象。")
    return data


def _clean_str(value: Any) -> str:
    if value is None or isinstance(value, (list, dict, bool)):
        return ""
    text = re.sub(r"\s+", " ", str(value).strip())
    return "" if text.lower() in PLACEHOLDERS else text


def _clean_str_list(value: Any, limit: int = 12) -> list[str]:
    items = value if isinstance(value, list) else ([value] if value else [])
    result: list[str] = []
    for item in items:
        text = _clean_str(item)
        if text and text not in result:
            result.append(text)
        if len(result) >= limit:
            break
    return result


def _clean_object(value: Any) -> dict[str, Any]:
    return value if isinstance(value, dict) else {}


def _clean_items(value: Any, section: str, key_fields: tuple[str, ...]) -> list[dict[str, Any]]:
    items = value if isinstance(value, list) else ([value] if isinstance(value, dict) else [])
    result: list[dict[str, Any]] = []
    seen: set[tuple[str, ...]] = set()
    for item in items:
        if not isinstance(item, dict):
            continue
        cleaned = {key: _clean_str(item.get(key)) for key in item if isinstance(key, str)}
        if not any(cleaned.get(key) for key in key_fields):
            continue
        signature = tuple(cleaned.get(key, "") for key in key_fields)
        if not any(signature) or signature in seen:
            continue
        seen.add(signature)
        for list_key in ("highlights", "tech"):
            if list_key in cleaned:
                cleaned[list_key] = _clean_str_list(item.get(list_key), 8 if list_key == "highlights" else 12)
        result.append(cleaned)
        if len(result) >= LIMITS[section]:
            break
    return result


def _normalize(data: dict[str, Any]) -> dict[str, Any]:
    normalized: dict[str, Any] = {
        "basics": {key: _clean_str(value) for key, value in _clean_object(data.get("basics")).items()},
        "selfAssess": _clean_str(data.get("selfAssess")),
        "education": _clean_items(data.get("education"), "education", ("school", "major")),
        "work": _clean_items(data.get("work"), "work", ("company", "title", "description")),
        "projects": _clean_items(data.get("projects"), "projects", ("name", "description")),
        "skills": [],
        "jobWant": _clean_object(data.get("jobWant")),
    }
    raw_skills = data.get("skills")
    skill_items = raw_skills if isinstance(raw_skills, list) else ([raw_skills] if raw_skills else [])
    for item in skill_items:
        if isinstance(item, str):
            name, level = _clean_str(item), ""
        elif isinstance(item, dict):
            name, level = _clean_str(item.get("name")), _clean_str(item.get("level"))
        else:
            continue
        if not name or any(existing["name"] == name for existing in normalized["skills"]):
            continue
        normalized["skills"].append({"name": name, "level": level})
        if len(normalized["skills"]) >= LIMITS["skills"]:
            break
    for key in ("jobtitle", "city", "workType"):
        normalized["jobWant"][key] = _clean_str(normalized["jobWant"].get(key))
    for key in ("salaryLow", "salaryHigh", "salaryMonths"):
        value = normalized["jobWant"].get(key)
        try:
            normalized["jobWant"][key] = int(float(str(value).strip().lower().replace("k", "").replace("薪", ""))) if value not in (None, "") else None
        except (TypeError, ValueError):
            normalized["jobWant"][key] = None
    return normalized


async def extract_resume(
    messages: list[dict[str, str]],
    max_history: int = 24,
    api_key: str | None = None,
) -> ResumeData:
    user_texts = [
        str(item.get("content") or "").strip()
        for item in messages[-max_history:]
        if item.get("role") == "user" and str(item.get("content") or "").strip()
    ]
    if not user_texts:
        raise ExtractionError("尚无用户自述，无法抽取简历信息。")

    payload = [
        {"role": "system", "content": EXTRACT_SYSTEM_PROMPT},
        {"role": "user", "content": "以下是求职者本人的自然语言自述，按时间顺序拼接：\n\n" + "\n\n---\n\n".join(user_texts)},
    ]
    raw = await DeepSeekClient(api_key=api_key).chat(payload, temperature=0.1, json_mode=True)
    return ResumeData.model_validate(_normalize(_loads(raw)))
