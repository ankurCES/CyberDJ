"""Workspace config: .env loading (dotenv), LLM provider settings, redaction helpers."""
from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def _load_env() -> None:
    try:
        from dotenv import load_dotenv
        for name in (".env", ".env.local"):
            p = ROOT / name
            if p.exists():
                load_dotenv(p, override=False)
    except Exception:
        pass


_load_env()


@dataclass
class LLMSettings:
    api_key: str
    base_url: str
    model: str
    protocol: str      # "anthropic" | "openai"
    temperature: float = 0.7
    max_tokens: int = 8000
    timeout_s: float = 180.0


def llm_settings() -> LLMSettings:
    """Provider from env: MINIMAX_* (primary), OPENAI_* / ANTHROPIC_* fallbacks."""
    api_key = os.environ.get("MINIMAX_API_KEY") or os.environ.get("ANTHROPIC_API_KEY") \
        or os.environ.get("OPENAI_API_KEY") or ""
    base_url = os.environ.get("MINIMAX_BASE_URL") or os.environ.get("ANTHROPIC_BASE_URL") \
        or os.environ.get("OPENAI_BASE_URL") or ""
    model = os.environ.get("MINIMAX_MODEL") or os.environ.get("LLM_MODEL") or ""
    if base_url.rstrip("/").endswith("/anthropic/v1") or "anthropic" in base_url.lower() \
            or os.environ.get("ANTHROPIC_BASE_URL"):
        protocol = "anthropic"
    else:
        protocol = "openai"
    if not base_url:
        base_url = "https://api.anthropic.com/v1" if protocol == "anthropic" else "https://api.openai.com/v1"
    return LLMSettings(api_key=api_key, base_url=base_url.rstrip("/"), model=model, protocol=protocol)


SENSITIVE = ("MINIMAX_API_KEY", "ELEVEN_LABS_API_KEY", "ANTHROPIC_API_KEY", "OPENAI_API_KEY", "API_KEY", "TOKEN", "SECRET")


def redact(text: str) -> str:
    """Strip anything that looks like a key from text destined for logs/UI."""
    import re
    out = re.sub(r"(sk-[A-Za-z0-9_\-]{8,}|gho_[A-Za-z0-9_]+|eyJ[A-Za-z0-9_\-\.]{16,})", "[redacted]", text)
    for k in SENSITIVE:
        v = os.environ.get(k)
        if v and len(v) > 6:
            out = out.replace(v, "[redacted]")
    return out
