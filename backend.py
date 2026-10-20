from dataclasses import dataclass, field
import json
import re
import sys
import time
from typing import Any, Protocol
from uuid import uuid4

import config
from logger import logger


@dataclass
class BackendResponse:
    content: str = ""
    tool_calls: list[dict[str, Any]] = field(default_factory=list)
    prompt_tokens: int = 0
    completion_tokens: int = 0
    latency_s: float = 0.0
    wait_s: float = 0.0
    error: str = ""
    retry_records: list[dict[str, Any]] = field(default_factory=list)


class ProviderError(RuntimeError):
    """Raised when a provider or request payload prevents an evaluation step."""


class DailyLimitExceeded(RuntimeError):
    """Raised when daily request or token quota is exhausted, or wait exceeds 5 minutes."""


class ModelFailureError(Exception):
    """Raised when a provider error represents a model failure (e.g. output_parse_failed)."""
    def __init__(self, code: str, message: str = "") -> None:
        super().__init__(message or code)
        self.code = code


class ModelBackend(Protocol):
    model_name: str

    def chat(self, messages: list[dict[str, Any]], tools: list[dict[str, Any]]) -> BackendResponse:
        ...


def _tool_call(call: Any) -> dict[str, Any]:
    if isinstance(call, dict):
        function = call.get("function", call)
        arguments = function.get("arguments", {})
        if isinstance(arguments, str):
            try:
                arguments = json.loads(arguments)
            except (TypeError, ValueError):
                pass
        return {"id": call.get("id") or f"call_{uuid4().hex}", "type": "function",
                "function": {"name": function.get("name", ""), "arguments": arguments}}
    function = getattr(call, "function", None)
    arguments = getattr(function, "arguments", {})
    return {"id": getattr(call, "id", None) or f"call_{uuid4().hex}", "type": "function",
            "function": {"name": getattr(function, "name", ""), "arguments": arguments}}


def _value(response: Any, name: str, default: Any = None) -> Any:
    if isinstance(response, dict):
        return response.get(name, default)
    return getattr(response, name, default)


def _canonical_message(message: dict[str, Any], provider: str) -> dict[str, Any]:
    converted = {key: value for key, value in message.items() if key not in {"tool_calls", "tool_call_id", "tool_name"}}
    if message.get("role") == "assistant" and message.get("tool_calls"):
        calls = message["tool_calls"]
        if provider == "cloud":
            converted["tool_calls"] = [
                {"id": call["id"], "type": "function",
                 "function": {"name": call["function"]["name"],
                               "arguments": call["function"]["arguments"] if isinstance(call["function"]["arguments"], str)
                               else json.dumps(call["function"]["arguments"])}}
                for call in calls
            ]
        else:
            converted["tool_calls"] = [
                {"id": call["id"], "function": {"name": call["function"]["name"],
                                                   "arguments": call["function"]["arguments"]}}
                for call in calls
            ]
    elif message.get("role") == "tool" and provider == "local":
        converted["tool_name"] = message.get("tool_name", "")
    if message.get("role") == "tool":
        converted["content"] = message.get("content", "")
    return converted


def _provider_messages(messages: list[dict[str, Any]], provider: str) -> list[dict[str, Any]]:
    tool_names = {
        call["id"]: call["function"]["name"]
        for message in messages
        if message.get("role") == "assistant"
        for call in message.get("tool_calls", [])
    }
    converted = []
    for message in messages:
        item = _canonical_message(message, provider)
        if provider == "local" and message.get("role") == "tool":
            item["tool_name"] = message.get("tool_name") or tool_names.get(message.get("tool_call_id", ""), "")
        if provider == "cloud" and message.get("role") == "tool":
            item["tool_call_id"] = message.get("tool_call_id", "")
        converted.append(item)
    return converted


def _parse_time_str(val: str | None) -> float | None:
    if not val:
        return None
    val_str = str(val).strip()
    try:
        return float(val_str)
    except ValueError:
        pass
    m = re.match(r'^(?:(\d+(?:\.\d+)?)m)?(?:(\d+(?:\.\d+)?)s)?(?:(\d+(?:\.\d+)?)ms)?$', val_str)
    if m:
        mins = float(m.group(1)) if m.group(1) else 0.0
        secs = float(m.group(2)) if m.group(2) else 0.0
        ms = float(m.group(3)) if m.group(3) else 0.0
        return mins * 60.0 + secs + ms / 1000.0
    return None


class CloudBackend:
    model_name = config.CLOUD_MODEL
    _last_cloud_request_end_time: float = 0.0

    def __init__(self) -> None:
        if not config.GROQ_API_KEY or config.GROQ_API_KEY == "your_key_here":
            raise ValueError("GROQ_API_KEY is required for cloud mode")
        from groq import Groq
        self.client = Groq(api_key=config.GROQ_API_KEY, max_retries=0)

    def preflight(self) -> None:
        try:
            self.client.chat.completions.create(
                model=self.model_name,
                messages=[{"role": "user", "content": "Reply with OK."}],
                max_tokens=1,
                temperature=0.0,
            )
        except Exception as exc:
            raise ProviderError(f"Cloud model {self.model_name} preflight failed: {exc}") from exc

    def _get_header(self, headers: Any, key: str) -> str | None:
        if not headers:
            return None
        if hasattr(headers, "get"):
            val = headers.get(key) or headers.get(key.lower()) or headers.get(key.title())
            if val is not None:
                return str(val)
        return None

    def _extract_retry_after(self, exc: Any) -> float:
        headers = getattr(exc, "response", None) and getattr(exc.response, "headers", None)
        for h in ("Retry-After", "retry-after", "x-ratelimit-reset-tokens", "x-ratelimit-reset-requests"):
            val = self._get_header(headers, h)
            parsed = _parse_time_str(val)
            if parsed is not None:
                return parsed
        # Fallback to parsing message/body for times like "Please try again in 1.5s"
        msg = str(getattr(exc, "message", exc))
        m = re.search(r'try again in (\d+(?:\.\d+)?(?:m|s|ms)?)', msg, re.IGNORECASE)
        if m:
            parsed = _parse_time_str(m.group(1))
            if parsed is not None:
                return parsed
        return 1.0

    def _is_daily_limit_429(self, exc: Any) -> bool:
        msg = str(getattr(exc, "message", exc)).lower()
        body = getattr(exc, "body", None)
        body_str = json.dumps(body).lower() if isinstance(body, dict) else str(body).lower()
        full_text = msg + " " + body_str
        keywords = ["per day", "requests per day", "tokens per day", "rpd", "tpd", "daily limit"]
        return any(kw in full_text for kw in keywords)

    def _classify_error(self, exc: Any) -> None:
        status_code = getattr(exc, "status_code", None)
        body = getattr(exc, "body", None)
        body_dict = body if isinstance(body, dict) else {}
        err_obj = body_dict.get("error", {}) if isinstance(body_dict.get("error"), dict) else {}
        code = err_obj.get("code") or getattr(exc, "code", None) or ""
        msg = err_obj.get("message") or getattr(exc, "message", str(exc))

        is_model_failure = (
            status_code == 400
            and (
                code in {"output_parse_failed", "tool_use_failed"}
                or "failed_generation" in str(msg)
                or "failed_generation" in json.dumps(body_dict)
            )
        )
        if is_model_failure:
            fail_code = code if code else ("output_parse_failed" if "output_parse_failed" in json.dumps(body_dict) else "tool_use_failed")
            raise ModelFailureError(code=fail_code, message=str(msg))

    def chat(self, messages: list[dict[str, Any]], tools: list[dict[str, Any]]) -> BackendResponse:
        import groq

        formatted_messages = _provider_messages(messages, "cloud")
        rate_limit_attempts = 0
        server_retry_attempts = 0
        retry_records: list[dict[str, Any]] = []

        while True:
            # Enforce CLOUD_MIN_INTERVAL_S
            now = time.time()
            gap = now - CloudBackend._last_cloud_request_end_time
            gap_wait_s = 0.0
            if gap < config.CLOUD_MIN_INTERVAL_S:
                gap_wait_s = config.CLOUD_MIN_INTERVAL_S - gap
                time.sleep(gap_wait_s)

            started = time.perf_counter()
            try:
                response = self.client.chat.completions.create(
                    model=self.model_name,
                    messages=formatted_messages,
                    tools=tools,
                    tool_choice="auto",
                    temperature=config.TEMPERATURE,
                )
                CloudBackend._last_cloud_request_end_time = time.time()
                latency_s = time.perf_counter() - started
                message = response.choices[0].message
                usage = response.usage
                return BackendResponse(
                    content=message.content or "",
                    tool_calls=[_tool_call(call) for call in (message.tool_calls or [])],
                    prompt_tokens=getattr(usage, "prompt_tokens", 0),
                    completion_tokens=getattr(usage, "completion_tokens", 0),
                    latency_s=latency_s,
                    wait_s=gap_wait_s,
                    retry_records=retry_records,
                )
            except Exception as exc:
                CloudBackend._last_cloud_request_end_time = time.time()
                # Check for 429 RateLimitError
                is_429 = getattr(exc, "status_code", None) == 429 or isinstance(exc, getattr(groq, "RateLimitError", ()))
                if is_429:
                    if self._is_daily_limit_429(exc):
                        raise DailyLimitExceeded("Daily Groq limit reached. Re-run the same command later; completed runs are saved.")

                    wait_needed = self._extract_retry_after(exc) + 1.0
                    if wait_needed > 300.0:
                        raise DailyLimitExceeded("Daily Groq limit reached. Re-run the same command later; completed runs are saved.")

                    rate_limit_attempts += 1
                    if rate_limit_attempts > 5:
                        raise ProviderError(f"Cloud provider rate limit retries exhausted (>5 retries): {exc}") from exc

                    time.sleep(wait_needed)
                    retry_records.append({
                        "error": "rate_limited_retry",
                        "latency_s": 0.0,
                        "wait_s": wait_needed + gap_wait_s,
                    })
                    continue

                # Check for HTTP 5xx or connection errors
                status_code = getattr(exc, "status_code", None)
                is_5xx = status_code is not None and 500 <= status_code < 600
                is_conn = isinstance(exc, getattr(groq, "APIConnectionError", ()))

                if is_5xx or is_conn:
                    server_retry_attempts += 1
                    if server_retry_attempts > 3:
                        raise ProviderError(f"Cloud provider server error retries exhausted (>3 retries): {exc}") from exc

                    backoff_s = (2.0 ** (server_retry_attempts - 1))
                    time.sleep(backoff_s)
                    retry_records.append({
                        "error": "server_error_retry",
                        "latency_s": 0.0,
                        "wait_s": backoff_s + gap_wait_s,
                    })
                    continue

                # Check for 400 model failure (output_parse_failed, tool_use_failed, failed_generation)
                self._classify_error(exc)

                # All other errors abort
                raise ProviderError(f"Cloud provider request failed for {self.model_name}: {exc}") from exc


class LocalBackend:
    model_name = config.LOCAL_MODEL

    def __init__(self) -> None:
        from ollama import Client
        self.client = Client(host="http://localhost:11434")

    def chat(self, messages: list[dict[str, Any]], tools: list[dict[str, Any]]) -> BackendResponse:
        started = time.perf_counter()
        try:
            response = self.client.chat(model=self.model_name, messages=_provider_messages(messages, "local"), tools=tools,
                                        options={"temperature": config.TEMPERATURE})
            message = _value(response, "message", {})
            message = message if isinstance(message, dict) else {
                "content": getattr(message, "content", ""),
                "tool_calls": getattr(message, "tool_calls", []) or [],
            }
            return BackendResponse(content=message.get("content", ""),
                                   tool_calls=[_tool_call(call) for call in message.get("tool_calls", [])],
                                   prompt_tokens=_value(response, "prompt_eval_count", 0) or 0,
                                   completion_tokens=_value(response, "eval_count", 0) or 0,
                                   latency_s=time.perf_counter() - started)
        except Exception as exc:
            msg = str(exc).lower()
            if "error parsing tool call" in msg:
                raise ModelFailureError(code="local_parse_error", message=str(exc)) from exc
            raise ProviderError(f"Ollama provider request failed for {self.model_name}: {exc}") from exc