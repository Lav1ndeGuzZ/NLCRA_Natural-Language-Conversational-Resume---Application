"""NLCRA 本机 RPA 助手：领取线上任务，在本机 Chrome 中完成智联/BOSS 站内投递并回传回执。

用法：
  python rpa_agent.py --server https://your-app.example --code ABC123 --platform zhaopin
  python rpa_agent.py --mock --server http://127.0.0.1:8000 --code ABC123
  python rpa_agent.py --once --platform zhaopin

依赖：真实模式需要 `pip install playwright` 且执行过 `playwright install chromium`；--mock 只用标准库。
登录态保存在本机 --user-data-dir 目录，不上传服务器；遇到验证码/登录页会暂停等待人工处理。
"""
from __future__ import annotations

import argparse
import base64
import json
import os
import random
import re
import socket
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime
from pathlib import Path
from typing import Any

STATE_DIR = Path(os.environ.get("NLCR_AGENT_STATE_DIR") or (Path.home() / ".nlcr-agent"))
STATE_FILE = STATE_DIR / "state.json"
RUNS_DIR = STATE_DIR / "runs"
TINY_PNG = (
    "iVBORw0KGgoAAAANSUhEUgAAAAgAAAAIAQMAAAD+wSzIAAAABlBMVEX///+/v7+jQ3Y5AAAADklEQVQI12P4"
    "AIwGGEAOAAA/0QIDAQAB"
)

DEFAULT_CONFIG: dict[str, Any] = {
    "zhaopin": {
        "apply_text": ["立即投递", "投递简历", "申请职位", "立即申请"],
        "success_text": ["已投递", "已申请", "投递成功", "简历已投递"],
        "block_text": ["扫码登录", "请登录", "登录后查看", "滑块验证", "安全验证", "拖动滑块", "验证码"],
        "search_url": "https://sou.zhaopin.com/?kw={keyword}&jl={city}",
        "detail_hints": ["/job/", "position", "zhaopin.com"],
    },
    "boss": {
        "apply_text": ["立即沟通", "继续沟通", "投递简历", "立即投递"],
        "success_text": ["已沟通", "继续沟通", "已投递", "已发送", "已申请"],
        "block_text": ["扫码登录", "请登录", "登录后查看", "滑块验证", "安全验证", "拖动滑块", "验证码"],
        "search_url": "https://www.zhipin.com/web/geek/job?query={keyword}&city={city}",
        "detail_hints": ["job_detail", "zhipin.com/job"],
    },
    "51job": {
        "apply_text": ["立即投递", "投递简历", "申请职位", "立即申请"],
        "success_text": ["已投递", "已申请", "投递成功"],
        "block_text": ["扫码登录", "请登录", "登录后查看", "滑块验证", "安全验证", "验证码"],
        "search_url": "https://we.51job.com/pc/search?keyword={keyword}&searchType=2&jobArea={city}",
        "detail_hints": ["51job.com"],
    },
    "liepin": {
        "apply_text": ["立即投递", "投递简历", "申请职位"],
        "success_text": ["已投递", "已申请", "投递成功"],
        "block_text": ["扫码登录", "请登录", "登录后查看", "安全验证", "验证码"],
        "search_url": "https://www.liepin.com/zhaopin/?key={keyword}&dq={city}",
        "detail_hints": ["liepin.com"],
    },
}


class AgentError(Exception):
    pass


def log(message: str) -> None:
    print(f"[{datetime.now().strftime('%H:%M:%S')}] {message}", flush=True)


def api(
    server: str,
    method: str,
    path: str,
    body: dict[str, Any] | None = None,
    token: str = "",
    timeout: float = 30.0,
) -> dict[str, Any]:
    url = server.rstrip("/") + path
    data = json.dumps(body, ensure_ascii=False).encode("utf-8") if body is not None else None
    headers = {"Accept": "application/json"}
    if data is not None:
        headers["Content-Type"] = "application/json"
    if token:
        headers["x-agent-token"] = token
    request = urllib.request.Request(url, data=data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            raw = response.read().decode("utf-8")
            return json.loads(raw) if raw else {}
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode("utf-8", "ignore")
        try:
            detail = json.loads(detail).get("detail", detail)
        except ValueError:
            pass
        raise AgentError(f"{method} {path} 失败（HTTP {exc.code}）：{detail}") from exc
    except urllib.error.URLError as exc:
        raise AgentError(f"无法连接服务器 {server}：{exc.reason}") from exc


def load_state() -> dict[str, Any]:
    try:
        return json.loads(STATE_FILE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def save_state(state: dict[str, Any]) -> None:
    STATE_DIR.mkdir(parents=True, exist_ok=True)
    STATE_FILE.write_text(json.dumps(state, ensure_ascii=False, indent=2), encoding="utf-8")


def load_config(path: str = "") -> dict[str, Any]:
    config = json.loads(json.dumps(DEFAULT_CONFIG))
    if path:
        override = json.loads(Path(path).read_text(encoding="utf-8"))
        for platform, values in override.items():
            config.setdefault(platform, {}).update(values)
    return config


class HttpClient:
    def __init__(self, server: str, token: str) -> None:
        self.server = server
        self.token = token
        self.device_id = ""

    def post(self, path: str, body: dict[str, Any] | None = None) -> dict[str, Any]:
        return api(self.server, "POST", path, body or {}, self.token)

    def progress(
        self,
        task_id: int,
        status: str,
        message: str,
        result: Any = None,
        screenshot_path: Path | None = None,
    ) -> None:
        body: dict[str, Any] = {"status": status, "message": message[:480]}
        if result is not None:
            body["result"] = result
        if screenshot_path is not None and screenshot_path.is_file():
            raw = screenshot_path.read_bytes()
            if 50 <= len(raw) <= 780_000:
                body["screenshot_base64"] = base64.b64encode(raw).decode("ascii")
        self.post(f"/api/agent/tasks/{task_id}/progress", body)


def save_run_screenshot(task_id: int, raw: bytes, ext: str = "jpg") -> Path:
    RUNS_DIR.mkdir(parents=True, exist_ok=True)
    path = RUNS_DIR / f"task_{task_id}_{int(time.time())}.{ext}"
    path.write_bytes(raw)
    return path


def mock_process(client: HttpClient, task: dict[str, Any]) -> None:
    task_id = int(task["id"])
    platform = task.get("platform") or "zhaopin"
    client.progress(task_id, "running", f"[mock] 正在打开 {platform} 页面")
    time.sleep(0.4)
    shot = save_run_screenshot(task_id, base64.b64decode(TINY_PNG), "png")
    if task.get("action") == "search":
        payload = task.get("payload") or {}
        result = {
            "mock": True,
            "platform": platform,
            "keyword": payload.get("keyword", ""),
            "jobs": [
                {"title": "模拟岗位 A", "company": "模拟公司 A", "url": f"https://example.invalid/{platform}/job/1"},
                {"title": "模拟岗位 B", "company": "模拟公司 B", "url": f"https://example.invalid/{platform}/job/2"},
            ],
        }
        client.progress(task_id, "success", "[mock] 搜索完成，返回 2 个模拟岗位", result, shot)
    else:
        result = {
            "mock": True,
            "platform": platform,
            "page_url": task.get("job_url") or "",
            "matched": "模拟投递成功",
        }
        client.progress(task_id, "success", "[mock] 模拟投递完成（未打开真实浏览器）", result, shot)


class BrowserRunner:
    def __init__(self, args: argparse.Namespace, config: dict[str, Any], client: HttpClient) -> None:
        try:
            from playwright.sync_api import sync_playwright
        except ImportError as exc:
            raise AgentError("真实模式需要先执行：pip install playwright && playwright install chromium") from exc
        self.args = args
        self.config = config
        self.client = client
        self._pw = sync_playwright().start()
        browser_type = getattr(self._pw, args.browser)
        user_dir = Path(os.path.expanduser(args.user_data_dir))
        user_dir.mkdir(parents=True, exist_ok=True)
        self.context = browser_type.launch_persistent_context(
            str(user_dir),
            headless=False,
            viewport={"width": 1440, "height": 920},
            locale="zh-CN",
            args=["--disable-blink-features=AutomationControlled"],
        )
        self.page = self.context.pages[0] if self.context.pages else self.context.new_page()
        self.page.set_default_timeout(12000)

    def close(self) -> None:
        try:
            self.context.close()
        finally:
            self._pw.stop()

    def _platform(self, task: dict[str, Any]) -> dict[str, Any]:
        return self.config.get(str(task.get("platform") or "zhaopin"), self.config["zhaopin"])

    def _page_text(self) -> str:
        try:
            return self.page.inner_text("body")
        except Exception:
            return ""

    def _blocked(self, cfg: dict[str, Any]) -> str:
        url = (self.page.url or "").lower()
        if "/login" in url or "passport" in url or "signin" in url:
            return "页面跳转到登录页"
        text = self._page_text()
        for phrase in cfg.get("block_text", []):
            if phrase in text:
                return f"页面出现「{phrase}」"
        return ""

    def _snap(self, task_id: int) -> Path | None:
        try:
            data = self.page.screenshot(type="jpeg", quality=55, full_page=False)
            return save_run_screenshot(task_id, data, "jpg")
        except Exception as exc:
            log(f"截图失败：{exc}")
            return None

    def _wait_human(self, task_id: int, cfg: dict[str, Any], reason: str) -> bool:
        log(f"需要人工处理：{reason}，请在打开的浏览器窗口中完成登录/验证…")
        shot = self._snap(task_id)
        self.client.progress(task_id, "needs_human", f"需要人工处理：{reason}", screenshot_path=shot)
        deadline = time.time() + max(30, self.args.human_timeout)
        while time.time() < deadline:
            time.sleep(3)
            try:
                self.page.wait_for_timeout(200)
            except Exception:
                pass
            still = self._blocked(cfg)
            if not still:
                log("人工处理完成，继续执行")
                return True
        log("等待人工处理超时")
        return False

    def _click_apply(self, cfg: dict[str, Any]) -> tuple[bool, str]:
        for text in cfg.get("apply_text", []):
            for role in ("button", "link"):
                try:
                    locator = self.page.get_by_role(role, name=re.compile(re.escape(text))).first
                    if locator.count() and locator.is_visible():
                        locator.click(timeout=4000)
                        return True, text
                except Exception:
                    continue
            try:
                locator = self.page.get_by_text(text, exact=False).first
                if locator.count() and locator.is_visible():
                    locator.click(timeout=4000)
                    return True, text
            except Exception:
                continue
        return False, ""

    def _confirm_dialog(self) -> None:
        for label in ("确定", "确认投递", "继续投递", "确认"):
            try:
                button = self.page.get_by_role("button", name=re.compile(label)).first
                if button.count() and button.is_visible():
                    button.click(timeout=2000)
                    time.sleep(0.8)
                    return
            except Exception:
                continue

    def process_apply(self, task: dict[str, Any]) -> None:
        task_id = int(task["id"])
        cfg = self._platform(task)
        url = str(task.get("job_url") or (task.get("payload") or {}).get("url") or "").strip()
        if not url.startswith(("http://", "https://")):
            self.client.progress(task_id, "failed", "岗位链接无效")
            return
        self.client.progress(task_id, "running", f"打开岗位页：{url}")
        self.page.goto(url, wait_until="domcontentloaded", timeout=45000)
        time.sleep(2.5)
        reason = self._blocked(cfg)
        if reason and not self._wait_human(task_id, cfg, reason):
            self.client.progress(task_id, "failed", "人工处理超时，未完成投递")
            return
        clicked, matched_label = self._click_apply(cfg)
        if not clicked:
            shot = self._snap(task_id)
            self.client.progress(
                task_id,
                "failed",
                "页面未找到可点击的投递按钮（可能需要登录、岗位已下线或页面结构变化）",
                {"page_url": self.page.url, "text_excerpt": self._page_text()[:300]},
                shot,
            )
            return
        time.sleep(2.5)
        self._confirm_dialog()
        time.sleep(2.0)
        reason = self._blocked(cfg)
        if reason and not self._wait_human(task_id, cfg, reason):
            self.client.progress(task_id, "failed", "点击后需要人工验证且超时")
            return
        text = self._page_text()
        success_phrases = [phrase for phrase in cfg.get("success_text", []) if phrase in text]
        shot = self._snap(task_id)
        page_url = self.page.url
        if success_phrases:
            self.client.progress(
                task_id,
                "success",
                f"投递成功（点击「{matched_label}」，页面显示「{success_phrases[0]}」）",
                {"platform": task.get("platform"), "page_url": page_url, "matched": success_phrases[0], "clicked": matched_label},
                shot,
            )
        else:
            self.client.progress(
                task_id,
                "failed",
                f"已点击「{matched_label}」，但未识别到已投递状态，请人工确认",
                {
                    "platform": task.get("platform"),
                    "page_url": page_url,
                    "clicked": matched_label,
                    "text_excerpt": text[:300],
                },
                shot,
            )

    def process_search(self, task: dict[str, Any]) -> None:
        task_id = int(task["id"])
        cfg = self._platform(task)
        payload = task.get("payload") or {}
        keyword = str(payload.get("keyword") or task.get("job_title") or "")
        city = str(payload.get("city") or "")
        template = str(cfg.get("search_url") or "")
        url = template.format(keyword=urllib.parse.quote(keyword), city=urllib.parse.quote(city))
        self.client.progress(task_id, "running", f"打开搜索页：{url}")
        self.page.goto(url, wait_until="domcontentloaded", timeout=45000)
        time.sleep(3)
        reason = self._blocked(cfg)
        if reason and not self._wait_human(task_id, cfg, reason):
            self.client.progress(task_id, "failed", "人工处理超时，未完成搜索")
            return
        hints = [h.lower() for h in cfg.get("detail_hints", [])]
        try:
            raw_links = self.page.eval_on_selector_all(
                "a",
                "els => els.map(e => ({href: e.href || '', text: (e.innerText || '').trim()}))",
            )
        except Exception:
            raw_links = []
        jobs: list[dict[str, str]] = []
        seen: set[str] = set()
        for item in raw_links:
            href = str(item.get("href") or "")
            title = re.sub(r"\s+", " ", str(item.get("text") or "")).strip()
            if not href.startswith("http") or href in seen or len(title) < 2:
                continue
            lowered = href.lower()
            if any(hint in lowered for hint in hints) and not any(x in lowered for x in ("login", "passport")):
                seen.add(href)
                jobs.append({"url": href, "title": title[:80], "company": ""})
            if len(jobs) >= 20:
                break
        shot = self._snap(task_id)
        if jobs:
            self.client.progress(
                task_id,
                "success",
                f"搜索完成，识别到 {len(jobs)} 个岗位链接",
                {"platform": task.get("platform"), "keyword": keyword, "city": city, "page_url": self.page.url, "jobs": jobs},
                shot,
            )
        else:
            self.client.progress(
                task_id,
                "failed",
                "未识别到岗位链接（可能需要登录、页面结构变化或没有结果）",
                {"platform": task.get("platform"), "keyword": keyword, "page_url": self.page.url},
                shot,
            )

    def process(self, task: dict[str, Any]) -> None:
        if task.get("action") == "search":
            self.process_search(task)
        else:
            self.process_apply(task)


def parse_args(argv: list[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="NLCRA 本机 RPA 助手")
    parser.add_argument("--server", default="", help="线上应用地址，例如 https://xxx.workbuddy.host")
    parser.add_argument("--code", default="", help="网页「本机助手」页生成的 6 位配对码")
    parser.add_argument("--name", default=socket.gethostname(), help="本机设备名称")
    parser.add_argument("--platform", default="", help="绑定平台：zhaopin / boss / 51job / liepin，留空表示通用")
    parser.add_argument("--mock", action="store_true", help="模拟模式：不打开浏览器，用于联调流程")
    parser.add_argument("--once", action="store_true", help="只处理一个任务后退出")
    parser.add_argument("--max-tasks", type=int, default=0, help="单次运行最多处理任务数，0 表示不限")
    parser.add_argument("--poll-interval", type=float, default=3.0, help="轮询间隔秒数")
    parser.add_argument("--rate-min", type=float, default=4.0, help="任务间最短间隔秒数")
    parser.add_argument("--rate-max", type=float, default=8.0, help="任务间最长间隔秒数")
    parser.add_argument("--human-timeout", type=int, default=300, help="等待人工处理登录/验证码的最长秒数")
    parser.add_argument("--user-data-dir", default=str(STATE_DIR / "chrome-profile"), help="本机浏览器用户目录（保存登录态）")
    parser.add_argument("--browser", default="chromium", choices=["chromium", "chrome", "msedge"], help="Playwright 浏览器类型")
    parser.add_argument("--config", default="", help="自定义选择器配置 JSON 路径")
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv if argv is not None else sys.argv[1:])
    state = load_state()
    server = (args.server or state.get("server") or "http://127.0.0.1:8000").rstrip("/")
    token = str(state.get("device_token") or "")

    if args.code:
        log(f"使用配对码向 {server} 配对…")
        try:
            claimed = api(
                server,
                "POST",
                "/api/agent/pair/claim",
                {"code": args.code, "name": args.name, "platform": args.platform},
            )
            data = claimed.get("data") or {}
            token = str(data.get("device_token") or "")
            if not token:
                raise AgentError("配对返回缺少 device_token")
            state = {
                "server": server,
                "device_id": data.get("device_id", ""),
                "device_token": token,
                "platform": args.platform,
                "paired_at": datetime.now().isoformat(timespec="seconds"),
            }
            save_state(state)
            log(f"配对成功：设备 {state['device_id']}（凭证已保存到 {STATE_FILE}）")
        except AgentError as exc:
            log(str(exc))
            return 2

    if not token:
        log("尚未配对：请先在网页「本机助手」生成配对码，再用 --code 运行本脚本。")
        return 2

    client = HttpClient(server, token)
    config = load_config(args.config)
    runner: BrowserRunner | None = None
    if not args.mock:
        try:
            runner = BrowserRunner(args, config, client)
        except AgentError as exc:
            log(str(exc))
            return 2
    log(f"本机助手已启动：{server}（{'模拟模式' if args.mock else '真实浏览器模式'}），等待任务…")
    processed = 0
    try:
        while True:
            try:
                response = client.post("/api/agent/poll", {})
            except AgentError as exc:
                log(f"轮询失败：{exc}")
                time.sleep(max(2.0, args.poll_interval))
                continue
            data = response.get("data") or {}
            task = data.get("task")
            if not task:
                if args.once:
                    log("当前没有待处理任务")
                    break
                time.sleep(max(1.0, args.poll_interval))
                continue
            task_id = int(task["id"])
            log(f"领取任务 #{task_id}：{task.get('platform')} / {task.get('action')} / {task.get('job_title') or task.get('job_url')}")
            try:
                if args.mock:
                    mock_process(client, task)
                else:
                    assert runner is not None
                    runner.process(task)
            except Exception as exc:  # noqa: BLE001
                log(f"任务异常：{exc}")
                try:
                    client.progress(task_id, "failed", f"本机助手执行异常：{exc}")
                except AgentError:
                    pass
            processed += 1
            if args.once or (args.max_tasks and processed >= args.max_tasks):
                break
            time.sleep(random.uniform(args.rate_min, args.rate_max))
    except KeyboardInterrupt:
        log("已停止")
    finally:
        if runner is not None:
            runner.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
