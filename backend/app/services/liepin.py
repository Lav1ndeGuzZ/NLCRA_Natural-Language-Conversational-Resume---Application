from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import time
from typing import Any

import httpx

from app.config import get_settings
from app.services.audit import audit, new_request_id
from app.services.resilience import (
    CircuitOpenError,
    backoff_delay,
    concurrency_slot,
    liepin_breaker,
    search_cache,
)

logger = logging.getLogger(__name__)

RETRYABLE_STATUS = {429, 500, 502, 503, 504}


class LiepinError(Exception):
    def __init__(
        self,
        status_code: int,
        message: str,
        *,
        retryable: bool = False,
        upstream_status: int | None = None,
    ) -> None:
        super().__init__(message)
        self.status_code = status_code
        self.message = message
        self.retryable = retryable
        self.upstream_status = upstream_status


class LiepinClient:
    """Thin server-side client for Liepin's Agent REST API.

    The user token is passed per request and never stored by this class.
    """

    def __init__(self, token: str) -> None:
        self._token = token
        self._settings = get_settings()

    def _timeout(self) -> httpx.Timeout:
        return httpx.Timeout(
            connect=self._settings.liepin_connect_timeout_seconds,
            read=self._settings.liepin_timeout_seconds,
            write=10.0,
            pool=self._settings.liepin_connect_timeout_seconds,
        )

    def _client(self) -> httpx.AsyncClient:
        return httpx.AsyncClient(
            base_url=self._settings.liepin_base_url.rstrip("/"),
            timeout=self._timeout(),
            headers={
                "Accept": "application/json",
                "x-user-token": self._token,
            },
        )

    async def _request(
        self,
        method: str,
        path: str,
        *,
        json_body: dict[str, Any] | None = None,
        idempotent: bool = False,
    ) -> Any:
        settings = get_settings()
        breaker = liepin_breaker()
        attempts = max(1, settings.liepin_retry_attempts) if idempotent else 1
        request_id = new_request_id()
        last_error: LiepinError | None = None
        for attempt in range(1, attempts + 1):
            try:
                breaker.before_call()
            except CircuitOpenError as exc:
                audit(
                    "upstream_call",
                    request_id=request_id,
                    upstream="liepin",
                    method=method,
                    path=path,
                    attempt=attempt,
                    outcome="circuit_open",
                    upstream_status=0,
                    duration_ms=0,
                )
                raise LiepinError(
                    503,
                    "猎聘接口暂时不可用（已触发熔断保护），请稍后重试。",
                    retryable=True,
                ) from exc

            started = time.perf_counter()
            try:
                async with concurrency_slot("liepin", max(1, settings.liepin_max_concurrency)):
                    async with self._client() as client:
                        response = await client.request(method, path, json=json_body)
            except httpx.TimeoutException as exc:
                duration_ms = round((time.perf_counter() - started) * 1000, 1)
                breaker.record_failure("timeout")
                audit(
                    "upstream_call",
                    request_id=request_id,
                    upstream="liepin",
                    method=method,
                    path=path,
                    attempt=attempt,
                    outcome="timeout",
                    upstream_status=0,
                    duration_ms=duration_ms,
                )
                last_error = LiepinError(504, "猎聘接口超时，请稍后重试。", retryable=True)
                if attempt < attempts:
                    await asyncio.sleep(
                        backoff_delay(
                            attempt,
                            settings.liepin_retry_base_delay_seconds,
                            settings.liepin_retry_max_delay_seconds,
                        )
                    )
                    continue
                raise last_error from exc
            except httpx.HTTPError as exc:
                duration_ms = round((time.perf_counter() - started) * 1000, 1)
                breaker.record_failure(type(exc).__name__)
                audit(
                    "upstream_call",
                    request_id=request_id,
                    upstream="liepin",
                    method=method,
                    path=path,
                    attempt=attempt,
                    outcome="connect_error",
                    upstream_status=0,
                    duration_ms=duration_ms,
                )
                last_error = LiepinError(502, "无法连接猎聘接口，请检查网络。", retryable=True)
                if attempt < attempts:
                    await asyncio.sleep(
                        backoff_delay(
                            attempt,
                            settings.liepin_retry_base_delay_seconds,
                            settings.liepin_retry_max_delay_seconds,
                        )
                    )
                    continue
                raise last_error from exc

            duration_ms = round((time.perf_counter() - started) * 1000, 1)
            status = response.status_code

            if status in (401, 403):
                breaker.record_success()
                audit(
                    "upstream_call",
                    request_id=request_id,
                    upstream="liepin",
                    method=method,
                    path=path,
                    attempt=attempt,
                    outcome="auth_error",
                    upstream_status=status,
                    duration_ms=duration_ms,
                    token=self._token,
                )
                raise LiepinError(
                    401,
                    "猎聘 token 无效或已过期，请重新生成。",
                    upstream_status=status,
                )

            if status >= 400:
                if status in RETRYABLE_STATUS:
                    breaker.record_failure(f"http_{status}")
                    outcome = "http_retryable"
                else:
                    breaker.record_success()
                    outcome = "http_error"
                audit(
                    "upstream_call",
                    request_id=request_id,
                    upstream="liepin",
                    method=method,
                    path=path,
                    attempt=attempt,
                    outcome=outcome,
                    upstream_status=status,
                    duration_ms=duration_ms,
                    token=self._token,
                )
                detail = _extract_error(response)
                message = detail or f"猎聘接口返回 {status}"
                if status in RETRYABLE_STATUS:
                    message = f"猎聘接口暂时异常（{status}），请稍后重试。"
                last_error = LiepinError(
                    status if status < 500 else 502,
                    message,
                    retryable=status in RETRYABLE_STATUS,
                    upstream_status=status,
                )
                if attempt < attempts and status in RETRYABLE_STATUS:
                    delay = backoff_delay(
                        attempt,
                        settings.liepin_retry_base_delay_seconds,
                        settings.liepin_retry_max_delay_seconds,
                    )
                    retry_after = response.headers.get("Retry-After")
                    if retry_after and retry_after.isdigit():
                        delay = min(max(delay, float(retry_after)), settings.liepin_retry_max_delay_seconds)
                    await asyncio.sleep(delay)
                    continue
                raise last_error

            breaker.record_success()
            audit(
                "upstream_call",
                request_id=request_id,
                upstream="liepin",
                method=method,
                path=path,
                attempt=attempt,
                outcome="ok",
                upstream_status=status,
                duration_ms=duration_ms,
                token=self._token,
            )
            try:
                data = response.json()
            except ValueError:
                data = {"raw": response.text}
            business_error = _business_error(data)
            if business_error:
                raise LiepinError(502, business_error, upstream_status=status)
            return data
        if last_error is not None:
            raise last_error
        raise LiepinError(502, "猎聘接口请求失败。")

    async def get_resume(self) -> Any:
        return await self._request("GET", "/mcp/get-resume", idempotent=True)

    async def search_jobs_cached(self, payload: dict[str, Any]) -> tuple[Any, dict[str, bool]]:
        cache_key = hashlib.sha1(
            json.dumps(payload, ensure_ascii=False, sort_keys=True).encode("utf-8")
        ).hexdigest()
        settings = get_settings()
        fresh = search_cache.get(cache_key)
        if fresh is not None:
            return fresh, {"cached": True, "degraded": False, "stale": False}
        try:
            data = await self._request("POST", "/mcp/search-job", json_body=payload, idempotent=True)
        except LiepinError:
            stale = search_cache.get_stale(cache_key, settings.liepin_cache_stale_seconds)
            if stale is not None:
                audit("liepin_cache_stale", cache_key=cache_key[:12], path="/mcp/search-job")
                return stale, {"cached": True, "degraded": True, "stale": True}
            raise
        search_cache.set(cache_key, data, settings.liepin_cache_ttl_seconds)
        return data, {"cached": False, "degraded": False, "stale": False}

    async def search_jobs(self, payload: dict[str, Any]) -> Any:
        data, _ = await self.search_jobs_cached(payload)
        return data

    async def apply_job(self, payload: dict[str, Any]) -> Any:
        return await self._request("POST", "/mcp/apply-job", json_body=payload, idempotent=False)


def _business_error(data: Any) -> str:
    if not isinstance(data, dict):
        return ""
    if data.get("success") is False:
        for key in ("message", "msg", "detail", "error"):
            value = data.get(key)
            if isinstance(value, str) and value.strip():
                return value.strip()
        return "猎聘接口返回失败。"
    code = data.get("code")
    if code is not None and str(code).lower() not in {"0", "200", "ok", "success"}:
        for key in ("message", "msg", "detail", "error"):
            value = data.get(key)
            if isinstance(value, str) and value.strip():
                return value.strip()
        return f"猎聘接口返回业务错误码 {code}。"
    return ""


def _extract_error(response: httpx.Response) -> str:
    try:
        data = response.json()
    except ValueError:
        return ""
    if isinstance(data, dict):
        for key in ("message", "msg", "detail", "error"):
            value = data.get(key)
            if isinstance(value, str) and value.strip():
                return value.strip()
    return ""
