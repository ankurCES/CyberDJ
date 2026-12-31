"""Scripted LLM client for tests and for the headless demo without network."""
from __future__ import annotations


class FakeClient:
    """Returns scripted replies in order; records every call made."""
    def __init__(self, replies: list[str]):
        self.replies = list(replies)
        self.calls: list[dict] = []

    def chat(self, system: str, messages: list[dict], temperature=None, max_tokens=None) -> str:
        self.calls.append({"system": system[:200], "messages": [dict(m) for m in messages],
                           "temperature": temperature})
        if not self.replies:
            raise RuntimeError("FakeClient: no scripted reply left")
        return self.replies.pop(0)
