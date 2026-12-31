"""Configurable LLM client with timeout, retries, rate limit, cost tracking, caching.

LLMs must interpret verified data only. On failure → deterministic fallback.
"""

from __future__ import annotations

import hashlib
import json
import logging
import time
from typing import Any

import httpx
from pydantic import BaseModel, Field, ValidationError

from ..config import settings

logger = logging.getLogger("groktrade.llm")


class LLMInterpretation(BaseModel):
    summary: str = ""
    caveats: list[str] = Field(default_factory=list)
    does_not_invent_prices: bool = True


class LLMClient:
    def __init__(self) -> None:
        self.enabled = bool(settings.llm_enabled and settings.llm_api_key and settings.llm_provider)
        self.provider = (settings.llm_provider or "").lower()
        self.api_key = settings.llm_api_key or ""
        self.model = settings.llm_model or "gpt-4o-mini"
        self.timeout = float(getattr(settings, "llm_timeout_seconds", 12.0) or 12.0)
        self.max_retries = int(getattr(settings, "llm_max_retries", 2) or 2)
        self._cache: dict[str, tuple[float, dict[str, Any]]] = {}
        self._calls_this_hour = 0
        self._hour_start = time.time()
        self._cost_units = 0.0

    def _budget_ok(self) -> bool:
        now = time.time()
        if now - self._hour_start > 3600:
            self._hour_start = now
            self._calls_this_hour = 0
            self._cost_units = 0.0
        return self._calls_this_hour < max(1, settings.llm_budget_per_hour)

    def _cache_key(self, payload: dict[str, Any]) -> str:
        raw = json.dumps(payload, sort_keys=True, default=str)
        return hashlib.sha256(raw.encode()).hexdigest()

    async def interpret_consensus(self, consensus: dict[str, Any]) -> dict[str, Any]:
        if not self.enabled:
            return {"status": "disabled", "interpretation": None}

        if not self._budget_ok():
            return {"status": "budget_exceeded", "interpretation": None}

        key = self._cache_key(consensus)
        cached = self._cache.get(key)
        if cached and time.time() - cached[0] < 120:
            return {"status": "cached", "interpretation": cached[1]}

        prompt = (
            "You are a research assistant. Given the following VERIFIED multi-agent market "
            "consensus JSON, write a short neutral summary and list caveats. "
            "Do NOT invent prices, indicators, news, or economic events. "
            "Respond with JSON: {\"summary\": str, \"caveats\": [str], \"does_not_invent_prices\": true}\n\n"
            f"DATA:\n{json.dumps(consensus, default=str)[:6000]}"
        )

        for attempt in range(self.max_retries + 1):
            try:
                text = await self._call_provider(prompt)
                data = json.loads(text)
                parsed = LLMInterpretation.model_validate(data)
                out = parsed.model_dump()
                self._cache[key] = (time.time(), out)
                self._calls_this_hour += 1
                self._cost_units += 1.0
                return {"status": "ok", "interpretation": out}
            except (json.JSONDecodeError, ValidationError, httpx.HTTPError, Exception) as exc:
                logger.warning("LLM attempt %s failed: %s", attempt, exc)
                if attempt >= self.max_retries:
                    return {"status": "error", "error": str(exc), "interpretation": None}
        return {"status": "error", "interpretation": None}

    async def _call_provider(self, prompt: str) -> str:
        if self.provider in ("openai", "openai_compatible"):
            url = "https://api.openai.com/v1/chat/completions"
            headers = {"Authorization": f"Bearer {self.api_key}", "Content-Type": "application/json"}
            body = {
                "model": self.model,
                "messages": [
                    {"role": "system", "content": "Respond only with valid JSON."},
                    {"role": "user", "content": prompt},
                ],
                "temperature": 0.1,
            }
            async with httpx.AsyncClient(timeout=self.timeout) as client:
                r = await client.post(url, headers=headers, json=body)
                r.raise_for_status()
                data = r.json()
                return data["choices"][0]["message"]["content"]
        raise ValueError(f"Unsupported LLM provider: {self.provider}")


_client: LLMClient | None = None


def get_llm_client() -> LLMClient:
    global _client
    if _client is None:
        _client = LLMClient()
    return _client
