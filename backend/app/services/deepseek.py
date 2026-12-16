from __future__ import annotations

import asyncio
import json
import logging
import time
from collections.abc import AsyncIterator
from typing import Any

import httpx

from app.config import get_settings
from app.services.audit import audit, new_request_id
from app.services.resilience import (
    CircuitOpenError,
    backoff_delay,
    concurrency_slot,
    deepseek_breaker,
)

logger = logging.getLogger(__name__)

RETRYABLE_STATUS = {429, 500, 502, 503, 504}


class DeepSeekNotConfigured(Exception):
    pass


class DeepSeekError(Exception):
    def __init__(self, message: str, status_code: int = 502) -> None:
        super().__init__(message)
        self.status_code = status_code


class DeepSeekClient:
    def __init__(self, api_key: str | None = None) -> None:
        self._settings = get_settings()
        self._api_key = (api_key or self._settings.deepseek_api_key).strip()

    @property
    def configured(self) -> bool:
        return bool(self._api_key)

    def _headers(self, stream: bool = False) -> dict[str, str]:
        headers = {
            "Authorization": f"Bearer {self._api_key}",
            "Content-Type": "application/json",
        }
        if stream:
            headers["Accept"] = "text/event-stream"
        return headers

    def _url(self) -> str:
        return f"{self._settings.deepseek_base_url.rstrip('/')}/chat/completions"

    async def chat(
        self,
        messages: list[dict[str, str]],
        temperature: float = 0.3,
        json_mode: bool = False,
    ) -> str:
        if not self.configured:
            raise DeepSeekNotConfigured()

        settings = self._settings
        payload: dict[str, Any] = {
            "model": settings.deepseek_model,
            "messages": messages,
            "temperature": temperature,
            "stream": False,
        }
        if json_mode:
            payload["response_format"] = {"type": "json_object"}
        breaker = deepseek_breaker()
        attempts = max(1, settings.deepseek_retry_attempts)
        request_id = new_request_id()
        last_error: DeepSeekError | None = None

        for attempt in range(1, attempts + 1):
            try:
                breaker.before_call()
            except CircuitOpenError as exc:
                audit(
                    "upstream_call",
                    request_id=request_id,
                    upstream="deepseek",
                    method="POST",
                    path="/chat/completions",
                    attempt=attempt,
                    outcome="circuit_open",
                    upstream_status=0,
                    duration_ms=0,
                )
                raise DeepSeekError("DeepSeek 暂时不可用（已触发熔断保护），请稍后重试。", 503) from exc

            started = time.perf_counter()
            try:
                async with concurrency_slot("deepseek", max(1, settings.deepseek_max_concurrency)):
                    async with httpx.AsyncClient(timeout=settings.deepseek_timeout_seconds) as client:
                        response = await client.post(self._url(), json=payload, headers=self._headers())
            except httpx.TimeoutException as exc:
                duration_ms = round((time.perf_counter() - started) * 1000, 1)
                breaker.record_failure("timeout")
                audit(
                    "upstream_call",
                    request_id=request_id,
                    upstream="deepseek",
                    method="POST",
                    path="/chat/completions",
                    attempt=attempt,
                    outcome="timeout",
                    upstream_status=0,
                    duration_ms=duration_ms,
                )
                last_error = DeepSeekError("DeepSeek 请求超时，请稍后重试。", 504)
                if attempt < attempts:
                    await asyncio.sleep(
                        backoff_delay(attempt, 0.3, 2.0)
                    )
                    continue
                raise last_error from exc
            except httpx.HTTPError as exc:
                duration_ms = round((time.perf_counter() - started) * 1000, 1)
                breaker.record_failure(type(exc).__name__)
                audit(
                    "upstream_call",
                    request_id=request_id,
                    upstream="deepseek",
                    method="POST",
                    path="/chat/completions",
                    attempt=attempt,
                    outcome="connect_error",
                    upstream_status=0,
                    duration_ms=duration_ms,
                )
                last_error = DeepSeekError("无法连接 DeepSeek，请检查网络或 Key。")
                if attempt < attempts:
                    await asyncio.sleep(backoff_delay(attempt, 0.3, 2.0))
                    continue
                raise last_error from exc

            duration_ms = round((time.perf_counter() - started) * 1000, 1)
            status = response.status_code
            if status >= 400:
                retryable = status in RETRYABLE_STATUS
                if retryable:
                    breaker.record_failure(f"http_{status}")
                else:
                    breaker.record_success()
                audit(
                    "upstream_call",
                    request_id=request_id,
                    upstream="deepseek",
                    method="POST",
                    path="/chat/completions",
                    attempt=attempt,
                    outcome="http_retryable" if retryable else "http_error",
                    upstream_status=status,
                    duration_ms=duration_ms,
                )
                logger.warning("DeepSeek error status=%s", status)
                last_error = DeepSeekError(f"DeepSeek 返回 {status}，请检查 Key 或额度。")
                if retryable and attempt < attempts:
                    await asyncio.sleep(backoff_delay(attempt, 0.3, 2.0))
                    continue
                raise last_error

            breaker.record_success()
            audit(
                "upstream_call",
                request_id=request_id,
                upstream="deepseek",
                method="POST",
                path="/chat/completions",
                attempt=attempt,
                outcome="ok",
                upstream_status=status,
                duration_ms=duration_ms,
            )
            try:
                data = response.json()
                return data["choices"][0]["message"]["content"]
            except (ValueError, KeyError, IndexError, TypeError) as exc:
                raise DeepSeekError("DeepSeek 响应格式异常。") from exc

        if last_error is not None:
            raise last_error
        raise DeepSeekError("DeepSeek 请求失败。")

    async def stream(
        self,
        messages: list[dict[str, str]],
        temperature: float = 0.3,
    ) -> AsyncIterator[str]:
        """逐块产出 DeepSeek 的增量文本，用于 SSE 转发。"""
        if not self.configured:
            raise DeepSeekNotConfigured()

        settings = self._settings
        payload: dict[str, Any] = {
            "model": settings.deepseek_model,
            "messages": messages,
            "temperature": temperature,
            "stream": True,
        }
        breaker = deepseek_breaker()
        request_id = new_request_id()
        try:
            breaker.before_call()
        except CircuitOpenError as exc:
            audit(
                "upstream_call",
                request_id=request_id,
                upstream="deepseek",
                method="POST",
                path="/chat/completions",
                attempt=1,
                outcome="circuit_open",
                upstream_status=0,
                duration_ms=0,
            )
            raise DeepSeekError("DeepSeek 暂时不可用（已触发熔断保护），请稍后重试。", 503) from exc

        started = time.perf_counter()
        try:
            async with concurrency_slot("deepseek", max(1, settings.deepseek_max_concurrency)):
                async with httpx.AsyncClient(timeout=settings.deepseek_timeout_seconds) as client:
                    async with client.stream(
                        "POST", self._url(), json=payload, headers=self._headers(stream=True)
                    ) as response:
                        if response.status_code >= 400:
                            logger.warning("DeepSeek stream error status=%s", response.status_code)
                            if response.status_code in RETRYABLE_STATUS:
                                breaker.record_failure(f"http_{response.status_code}")
                            audit(
                                "upstream_call",
                                request_id=request_id,
                                upstream="deepseek",
                                method="POST",
                                path="/chat/completions",
                                attempt=1,
                                outcome="http_retryable",
                                upstream_status=response.status_code,
                                duration_ms=round((time.perf_counter() - started) * 1000, 1),
                            )
                            raise DeepSeekError(
                                f"DeepSeek 返回 {response.status_code}，请检查 Key 或额度。"
                            )
                        async for raw_line in response.aiter_lines():
                            line = raw_line.strip()
                            if not line or not line.startswith("data:"):
                                continue
                            data = line[5:].strip()
                            if data == "[DONE]":
                                break
                            try:
                                chunk = json.loads(data)
                                delta = chunk["choices"][0]["delta"].get("content")
                            except (ValueError, KeyError, IndexError, TypeError):
                                continue
                            if delta:
                                yield delta
            breaker.record_success()
            audit(
                "upstream_call",
                request_id=request_id,
                upstream="deepseek",
                method="POST",
                path="/chat/completions",
                attempt=1,
                outcome="ok",
                upstream_status=200,
                duration_ms=round((time.perf_counter() - started) * 1000, 1),
            )
        except httpx.TimeoutException as exc:
            breaker.record_failure("timeout")
            audit(
                "upstream_call",
                request_id=request_id,
                upstream="deepseek",
                method="POST",
                path="/chat/completions",
                attempt=1,
                outcome="timeout",
                upstream_status=0,
                duration_ms=round((time.perf_counter() - started) * 1000, 1),
            )
            raise DeepSeekError("DeepSeek 请求超时，请稍后重试。", 504) from exc
        except DeepSeekError:
            raise
        except httpx.HTTPError as exc:
            breaker.record_failure(type(exc).__name__)
            audit(
                "upstream_call",
                request_id=request_id,
                upstream="deepseek",
                method="POST",
                path="/chat/completions",
                attempt=1,
                outcome="connect_error",
                upstream_status=0,
                duration_ms=round((time.perf_counter() - started) * 1000, 1),
            )
            raise DeepSeekError("无法连接 DeepSeek，请检查网络或 Key。") from exc
