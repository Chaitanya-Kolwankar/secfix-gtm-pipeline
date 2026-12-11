"""Single gateway for all LLM calls. Pick the provider with LLM_PROVIDER in .env.

    LLM_PROVIDER=gemini      (default) Google Gemini via google-genai, free tier
    LLM_PROVIDER=groq        Groq, OpenAI-compatible API, free tier
    LLM_PROVIDER=openrouter  OpenRouter, OpenAI-compatible API, FREE models only (":free" suffix)

LLM_MODEL optionally overrides the provider's default model. Callers only ever use
ask() and LLMError, so switching provider never touches score.py, brief.py or ingest.py.
"""

from __future__ import annotations

import json
import logging
import os
import time
from typing import Any

import requests
from dotenv import load_dotenv

load_dotenv()

# Defaults and pacing per provider. min_interval_s keeps us under each free tier:
# - gemini: 15 requests/min for gemini-3.5-flash-lite (https://aistudio.google.com/docs/rate-limits)
# - groq: 8,000 tokens/min on the free tier (x-ratelimit-limit-tokens header, checked 2026-12-07),
#   ~600 tokens per call here, so roughly one call every 4.5s
# - openrouter: free models only; free models are rate-limited per minute, so pace like the others
PROVIDERS: dict[str, dict[str, Any]] = {
    "gemini": {"model": "gemini-3.5-flash-lite", "min_interval_s": 4.5},
    "groq": {"model": "openai/gpt-oss-120b", "min_interval_s": 4.5,
             "url": "https://api.groq.com/openai/v1/chat/completions", "key": "GROQ_API_KEY"},
    "openrouter": {"model": "nvidia/nemotron-3.5-super-vl:free", "min_interval_s": 4.5,
                   "url": "https://openrouter.ai/api/v1/chat/completions", "key": "OPENROUTER_API_KEY"},
}
PROVIDER = os.getenv("LLM_PROVIDER", "gemini").strip().lower()
if PROVIDER not in PROVIDERS:
    raise ValueError(f"LLM_PROVIDER must be one of {sorted(PROVIDERS)}, got {PROVIDER!r}")
MODEL = os.getenv("LLM_MODEL") or PROVIDERS[PROVIDER]["model"]
MIN_INTERVAL_S = PROVIDERS[PROVIDER]["min_interval_s"]
if PROVIDER == "openrouter" and not MODEL.endswith(":free"):
    raise ValueError(f"OpenRouter model must be a free ':free' model (no paid calls), got {MODEL!r}")
_RETRY_BACKOFF_S = 2.0
_BUSY_BACKOFF_S = 10.0  # 429 rate limited / 503 overloaded

logger = logging.getLogger(__name__)
_gemini_client = None
_last_call_at = 0.0


class LLMError(Exception):
    """Raised when an LLM request fails after one retry or returns empty output."""


class _HTTPStatusError(Exception):
    def __init__(self, status: int, msg: str):
        super().__init__(msg)
        self.status_code = status


def _wait_rate_limit() -> None:
    """Sleep so consecutive requests are at least MIN_INTERVAL_S apart."""
    global _last_call_at
    wait_s = MIN_INTERVAL_S - (time.monotonic() - _last_call_at)
    if _last_call_at > 0.0 and wait_s > 0.0:
        time.sleep(wait_s)
    _last_call_at = time.monotonic()


def _call_gemini(prompt: str, json_schema: dict | None, timeout_s: float) -> str:
    global _gemini_client
    from google import genai
    from google.genai import types

    if _gemini_client is None:  # SDK's own retry loop off: we retry once ourselves
        _gemini_client = genai.Client(
            http_options=types.HttpOptions(retry_options=types.HttpRetryOptions(attempts=1)))
    kwargs: dict[str, Any] = {"model": MODEL, "input": prompt, "timeout": timeout_s}
    if json_schema is not None:
        kwargs["response_format"] = {"type": "text", "mime_type": "application/json", "schema": json_schema}
    return _gemini_client.interactions.create(**kwargs).output_text or ""


def _call_openai_compatible(prompt: str, json_schema: dict | None, timeout_s: float) -> str:
    cfg = PROVIDERS[PROVIDER]
    key = os.getenv(cfg["key"])
    if not key:
        raise LLMError(f"{cfg['key']} is not set")
    body: dict[str, Any] = {"model": MODEL, "messages": [{"role": "user", "content": prompt}]}
    if json_schema is not None:
        body["messages"][0]["content"] += (
            "\n\nReturn only a JSON object matching this JSON schema:\n" + json.dumps(json_schema))
        body["response_format"] = {"type": "json_object"}
    if PROVIDER == "groq" and MODEL.startswith("openai/gpt-oss"):
        body["reasoning_effort"] = "low"  # fewer hidden tokens against the 8k tokens/min cap
    r = requests.post(cfg["url"], json=body, timeout=timeout_s,
                      headers={"Authorization": f"Bearer {key}"})
    if r.status_code != 200:
        raise _HTTPStatusError(r.status_code, f"HTTP {r.status_code}")
    return r.json()["choices"][0]["message"]["content"] or ""


def ask(prompt: str, *, json_schema: dict | None = None, timeout_s: float = 30.0) -> str:
    """Send prompt to the configured provider; one retry on failure; return stripped text."""
    call = _call_gemini if PROVIDER == "gemini" else _call_openai_compatible
    started = time.monotonic()
    last_msg, last_exc = "LLMError", None
    for attempt in (1, 2):
        _wait_rate_limit()
        try:
            text = call(prompt, json_schema, timeout_s).strip()
            if not text:
                raise LLMError("empty output")
            logger.debug("LLM ok provider=%s model=%s prompt_len=%d %.2fs",
                         PROVIDER, MODEL, len(prompt), time.monotonic() - started)
            return text
        except Exception as exc:  # network, HTTP, SDK or empty output
            last_exc = exc
            status = getattr(exc, "status_code", None) or getattr(exc, "code", None)
            last_msg = f"{type(exc).__name__} (status={status})" if isinstance(status, int) else type(exc).__name__
            if attempt == 1:
                delay = _BUSY_BACKOFF_S if status in (429, 503) else _RETRY_BACKOFF_S
                logger.warning("LLM %s attempt 1 failed (%s); retrying in %.0fs", PROVIDER, last_msg, delay)
                time.sleep(delay)
            else:
                logger.warning("LLM %s attempt 2 failed (%s)", PROVIDER, last_msg)
    raise LLMError(last_msg) from last_exc


if __name__ == "__main__":
    print(f"provider={PROVIDER} model={MODEL}")
    print(ask("Say hello in five words."))
    print(json.loads(ask(
        "Return ok=true.",
        json_schema={"type": "object", "properties": {"ok": {"type": "boolean"}}, "required": ["ok"]},
    )))
