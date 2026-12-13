from __future__ import annotations

import re
from dataclasses import dataclass

from app.models.resume import ResumeData

VAGUE_RE = re.compile(
    r"(某(公司|企业|厂|校|高校|大学|学院|互联网|大厂|项目|平台|单位|机构)"
    r"|大概|大约|差不多|可能|应该|左右|好几|一些|若干|几年|挺多|相关|等等|之类的"
    r"|不详|保密|不方便说|记不清|忘了|待定|面议|看情况|比较熟|还行|一般般)"
)
PLACEHOLDERS = {"", "无", "暂无", "不详", "未知", "待补充", "待定", "保密", "n/a", "na", "-", "--", "null", "none"}
MAX_GAPS = 8


@dataclass(frozen=True)
class Gap:
    field: str
    label: str
    reason: str
    question: str

    def as_dict(self) -> dict[str, str]:
        return {
            "field": self.field,
            "label": self.label,
            "reason": self.reason,
            "question": self.question,
        }


def _blank(value: object) -> bool:
    text = str(value or "").strip()
    return not text or text.lower() in PLACEHOLDERS


def _vague(value: object) -> bool:
    return bool(VAGUE_RE.search(str(value or "")))


def _text(value: object) -> str:
    return str(value or "").strip()


def build_gaps(resume: ResumeData) -> list[Gap]:
    gaps: list[Gap] = []
    seen: set[str] = set()
    limit = MAX_GAPS - 2

    def add(field: str, label: str, reason: str, question: str) -> None:
        if field in seen or len(gaps) >= limit:
            return
        seen.add(field)
        gaps.append(Gap(field=field, label=label, reason=reason, question=question))

    basics = resume.basics
    if _blank(basics.name):
        add("basics.name", "姓名", "缺少姓名，简历无法署名", "你的姓名是？")
    if _blank(basics.phone) and _blank(basics.email):
        add("basics.contact", "联系方式", "缺少手机号或邮箱，HR 无法联系", "方便留一个手机号或邮箱吗？")

    if not resume.education:
        add("education", "教育经历", "完全没有教育经历", "你读过哪所学校、什么专业、什么学历，起止时间是？")
    if not resume.work and not resume.projects:
        add("experience", "工作 / 项目经历", "没有任何工作或项目经历作为能力证据", "说一段你做过的实习、工作或项目：做了什么、你负责哪部分、结果如何？")
    if not resume.skills:
        add("skills", "技能", "没有技能关键词，难以匹配岗位 JD", "你掌握哪些工具、语言或证书？大致熟练程度如何？")
    if _blank(resume.jobWant.jobtitle):
        add("jobWant.jobtitle", "目标岗位", "缺少目标岗位，简历没有方向", "你想投什么岗位？")
    if _blank(resume.selfAssess):
        add("selfAssess", "自我评价", "缺少一句话定位", "用两三句话概括你的年限、方向和最强能力？")

    for index, item in enumerate(resume.education[:2]):
        prefix = f"education[{index}]"
        if _blank(item.school):
            add(f"{prefix}.school", "学校", "教育经历缺学校名", f"第 {index + 1} 段教育经历的学校是？")
        if _blank(item.major):
            add(f"{prefix}.major", "专业", "教育经历缺专业", f"第 {index + 1} 段教育经历的专业是？")
        if _blank(item.start) or _blank(item.end):
            add(f"{prefix}.period", "就读时间", "教育经历缺起止时间", f"第 {index + 1} 段教育经历的起止时间是？")

    for index, item in enumerate(resume.work[:3]):
        prefix = f"work[{index}]"
        anchor = _text(item.company) or _text(item.title) or f"第 {index + 1} 段工作/实习"
        if _blank(item.company):
            add(f"{prefix}.company", "公司", "这段经历缺公司名称", f"「{anchor}」所在公司或组织名称是？")
        if _blank(item.title):
            add(f"{prefix}.title", "岗位", "这段经历缺岗位名称", f"「{anchor}」的岗位/职位名称是？")
        if _blank(item.start) or _blank(item.end):
            add(f"{prefix}.period", "任职时间", "这段经历缺起止时间", f"「{anchor}」的起止时间是？")
        if _blank(item.description) and not item.highlights:
            add(f"{prefix}.description", "工作内容", "这段经历没有职责描述", f"在「{anchor}」具体做了什么？")
        elif not item.highlights:
            add(f"{prefix}.highlights", "量化成果", "这段经历只有职责、没有可量化结果", f"「{anchor}」里有没有能写进简历的数字或结果，比如提升了多少、覆盖多少用户？")

    for index, item in enumerate(resume.projects[:3]):
        prefix = f"projects[{index}]"
        anchor = _text(item.name) or f"第 {index + 1} 个项目"
        if _blank(item.name):
            add(f"{prefix}.name", "项目名称", "项目经历缺名称", f"第 {index + 1} 个项目的名称是？")
        if _blank(item.description):
            add(f"{prefix}.description", "项目描述", "项目缺少背景、动作或结果", f"「{anchor}」的背景、你负责的部分和最终结果是什么？")
        if _blank(item.role):
            add(f"{prefix}.role", "项目角色", "项目缺角色", f"你在「{anchor}」里担任什么角色？")

    if resume.skills and all(_blank(item.level) for item in resume.skills):
        add("skills.level", "技能熟练度", "技能没有熟练度，无法区分主次", "这些技能分别到什么程度（精通 / 熟练 / 了解）？")
    if _blank(resume.jobWant.city):
        add("jobWant.city", "意向城市", "缺少意向城市", "你希望在哪座城市工作？")
    if _blank(basics.city):
        add("basics.city", "所在城市", "缺少所在城市", "你目前在哪座城市？")

    checks: list[tuple[str, str, object]] = [
        ("basics.city", "所在城市", basics.city),
        ("selfAssess", "自我评价", resume.selfAssess),
        ("jobWant.jobtitle", "目标岗位", resume.jobWant.jobtitle),
    ]
    for index, item in enumerate(resume.education[:2]):
        checks.extend(
            [
                (f"education[{index}].school", "学校", item.school),
                (f"education[{index}].major", "专业", item.major),
            ]
        )
    for index, item in enumerate(resume.work[:3]):
        checks.append((f"work[{index}].company", "公司", item.company))
        checks.append((f"work[{index}].title", "岗位", item.title))
        checks.append((f"work[{index}].description", "工作内容", item.description))
        checks.extend(
            (f"work[{index}].highlights", "量化成果", text) for text in item.highlights
        )
    for index, item in enumerate(resume.projects[:3]):
        checks.append((f"projects[{index}].name", "项目名称", item.name))
        checks.append((f"projects[{index}].description", "项目描述", item.description))
    for index, item in enumerate(resume.skills[:8]):
        checks.append((f"skills[{index}].name", "技能", item.name))

    limit = MAX_GAPS
    for field, label, value in checks:
        if _blank(value) or not _vague(value):
            continue
        add(
            f"{field}.vague",
            f"{label}（表述模糊）",
            f"「{_text(value)}」表述笼统，无法直接写进简历",
            f"关于{label}，能把「{_text(value)}」说得更具体一些吗（具体名称、时间或数字）？",
        )

    return gaps


def _basics_line(resume: ResumeData) -> str:
    basics = resume.basics
    parts = [
        f"姓名={_text(basics.name)}",
        f"城市={_text(basics.city)}",
        f"手机={_text(basics.phone)}",
        f"邮箱={_text(basics.email)}",
    ]
    if _text(basics.sex):
        parts.append(f"性别={_text(basics.sex)}")
    if _text(basics.birthday):
        parts.append(f"生日={_text(basics.birthday)}")
    return "；".join(parts)


def _period(start: object, end: object) -> str:
    left, right = _text(start), _text(end)
    return f" ({left}~{right})" if left or right else ""


def format_resume_context(resume: ResumeData, gaps: list[Gap]) -> str:
    lines = ["【已识别的简历事实（结构化快照，仅作依据，不要整段复述）】"]
    lines.append(f"- 基本信息：{_basics_line(resume)}")
    lines.append(f"- 自我评价：{_text(resume.selfAssess) or '未识别到'}")
    if resume.education:
        lines.append(
            "- 教育经历："
            + "；".join(
                f"{index + 1}. {' · '.join(filter(None, [_text(item.school), _text(item.major), _text(item.degree), _text(item.gpa)])) or '（空）'}{_period(item.start, item.end)}"
                for index, item in enumerate(resume.education)
            )
        )
    else:
        lines.append("- 教育经历：未识别到")
    if resume.work:
        lines.append(
            "- 工作经历："
            + "；".join(
                f"{index + 1}. {' · '.join(filter(None, [_text(item.company), _text(item.title)])) or '（空）'}{_period(item.start, item.end)}：{_text(item.description) or '无职责描述'}"
                + (f"；成果：{'、'.join(item.highlights)}" if item.highlights else "")
                for index, item in enumerate(resume.work)
            )
        )
    else:
        lines.append("- 工作经历：未识别到")
    if resume.projects:
        lines.append(
            "- 项目经历："
            + "；".join(
                f"{index + 1}. {' · '.join(filter(None, [_text(item.name), _text(item.role)])) or '（空）'}：{_text(item.description) or '无项目描述'}"
                + (f"；技术：{'、'.join(item.tech)}" if item.tech else "")
                for index, item in enumerate(resume.projects)
            )
        )
    else:
        lines.append("- 项目经历：未识别到")
    lines.append(
        "- 技能：" + ("、".join(f"{_text(item.name)}（{_text(item.level) or '未标熟练度'}）" for item in resume.skills) or "未识别到")
    )
    want = resume.jobWant
    want_parts = [f"岗位={_text(want.jobtitle)}", f"城市={_text(want.city)}"]
    if want.salaryLow or want.salaryHigh:
        want_parts.append(f"薪资={want.salaryLow or ''}-{want.salaryHigh or ''}K")
    want_parts.append(f"类型={_text(want.workType)}")
    lines.append("- 求职意向：" + "；".join(want_parts))

    lines.append("")
    lines.append("【待补全或需澄清的字段（追问的唯一依据）】")
    if gaps:
        for index, gap in enumerate(gaps, 1):
            lines.append(f"{index}. 字段={gap.field}｜{gap.label}｜原因={gap.reason}｜建议追问={gap.question}")
    else:
        lines.append("无。核心信息已齐备。")
    return "\n".join(lines)
