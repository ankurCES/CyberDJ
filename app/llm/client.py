"""LLM provider client: Anthropic-compatible Messages API (MiniMax .env) + OpenAI-compatible fallback."""
from __future__ import annotations

import time
from typing import Optional

import httpx

from app.config import LLMSettings, llm_settings, redact


class LLMError(RuntimeError):
    pass


class LLMClient:
    def __init__(self, settings: Optional[LLMSettings] = None):
        self.s = settings or llm_settings()
        if not self.s.api_key:
            raise LLMError("no API key in .env (MINIMAX_API_KEY)")
        if not self.s.model:
            raise LLMError("no model configured (.env MINIMAX_MODEL)")

    def chat(self, system: str, messages: list[dict], temperature: Optional[float] = None,
             max_tokens: Optional[int] = None, retries: int = 2) -> str:
        last: Optional[Exception] = None
        for attempt in range(retries + 1):
            try:
                if self.s.protocol == "anthropic":
                    return self._anthropic(system, messages, temperature, max_tokens)
                return self._openai(system, messages, temperature, max_tokens)
            except Exception as e:  # network / 5xx → retry; 4xx → fail fast
                last = e
                msg = redact(str(e))
                if isinstance(e, LLMError) and ("400" in msg or "401" in msg or "403" in msg or "404" in msg):
                    raise
                if attempt < retries:
                    time.sleep(1.5 * (attempt + 1))
        raise LLMError(f"LLM call failed: {redact(str(last))}")

    def _anthropic(self, system: str, messages: list[dict], temperature, max_tokens) -> str:
        url = self.s.base_url + "/messages"
        body = {
            "model": self.s.model,
            "max_tokens": max_tokens or self.s.max_tokens,
            "system": system,
            "messages": messages,
            "temperature": self.s.temperature if temperature is None else temperature,
        }
        headers = {"x-api-key": self.s.api_key, "anthropic-version": "2023-06-01",
                   "content-type": "application/json"}
        r = httpx.post(url, json=body, headers=headers, timeout=self.s.timeout_s)
        if r.status_code >= 400:
            raise LLMError(f"HTTP {r.status_code}: {redact(r.text[:400])}")
        data = r.json()
        blocks = data.get("content") or []
        text = "".join(b.get("text", "") for b in blocks if isinstance(b, dict) and b.get("type") == "text")
        if not text:
            raise LLMError(f"empty response: {redact(str(data)[:300])}")
        return text

    def _openai(self, system: str, messages: list[dict], temperature, max_tokens) -> str:
        url = self.s.base_url + "/chat/completions"
        body = {
            "model": self.s.model,
            "messages": [{"role": "system", "content": system}] + messages,
            "temperature": self.s.temperature if temperature is None else temperature,
            "max_tokens": max_tokens or self.s.max_tokens,
        }
        headers = {"Authorization": f"Bearer {self.s.api_key}", "content-type": "application/json"}
        r = httpx.post(url, json=body, headers=headers, timeout=self.s.timeout_s)
        if r.status_code >= 400:
            raise LLMError(f"HTTP {r.status_code}: {redact(r.text[:400])}")
        data = r.json()
        text = data["choices"][0]["message"]["content"]
        if not text:
            raise LLMError("empty response")
        return text
