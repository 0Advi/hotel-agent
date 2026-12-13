"""Optional AI helper. Off unless a key is set in .env.

Two kinds of provider:
- anthropic:  ANTHROPIC_API_KEY (model in LLM_MODEL, default claude-haiku-5-5)
- openai:     LLM_BASE_URL + LLM_API_KEY + LLM_MODEL for any OpenAI-compatible API
              (Gemini, Groq, OpenRouter, DeepSeek ...)

Every call has a short timeout, and the answer must be JSON that passes a check.
If anything fails, the caller falls back to its keyword rules, so the hotel
never stops because the AI is slow or wrong.
"""
from __future__ import annotations

import json
import logging
import os
import re
import urllib.request
from typing import Any, Optional

log = logging.getLogger("llm")


class Llm:
    def __init__(self) -> None:
        self.provider = (os.getenv("LLM_PROVIDER") or "").lower()
        self.timeout = float(os.getenv("LLM_TIMEOUT", "8"))
        if not self.provider:
            if os.getenv("ANTHROPIC_API_KEY"):
                self.provider = "anthropic"
            elif os.getenv("LLM_API_KEY") and os.getenv("LLM_BASE_URL"):
                self.provider = "openai"
        self.model = os.getenv("LLM_MODEL") or (
            "claude-haiku-5-5" if self.provider == "anthropic" else "")
        self.enabled = self.provider in ("anthropic", "openai") and os.getenv("LLM_OFF") != "1"
        self.calls = 0
        self.failures = 0

    def describe(self) -> str:
        return f"{self.provider}:{self.model}" if self.enabled else "off (keyword rules only)"

    def json(self, system: str, user: str) -> Optional[Any]:
        if not self.enabled:
            return None
        self.calls += 1
        try:
            text = self._anthropic(system, user) if self.provider == "anthropic" else self._openai(system, user)
            return _extract_json(text)
        except Exception as e:  # noqa: BLE001 - any failure means "use the rules"
            self.failures += 1
            log.warning("LLM call failed, using rules: %r", e)
            return None

    def _anthropic(self, system: str, user: str) -> str:
        body = {"model": self.model, "max_tokens": 600, "temperature": 0,
                "system": system, "messages": [{"role": "user", "content": user}]}
        req = urllib.request.Request("https://api.anthropic.com/v1/messages",
                                     data=json.dumps(body).encode(), method="POST")
        req.add_header("x-api-key", os.environ["ANTHROPIC_API_KEY"])
        req.add_header("anthropic-version", "2023-06-01")
        req.add_header("content-type", "application/json")
        with urllib.request.urlopen(req, timeout=self.timeout) as r:
            ans = json.loads(r.read())
        return "".join(b.get("text", "") for b in ans.get("content", []))

    def _openai(self, system: str, user: str) -> str:
        body = {"model": self.model, "temperature": 0,
                "messages": [{"role": "system", "content": system},
                             {"role": "user", "content": user}]}
        url = os.environ["LLM_BASE_URL"].rstrip("/") + "/chat/completions"
        req = urllib.request.Request(url, data=json.dumps(body).encode(), method="POST")
        req.add_header("Authorization", f"Bearer {os.environ['LLM_API_KEY']}")
        req.add_header("content-type", "application/json")
        with urllib.request.urlopen(req, timeout=self.timeout) as r:
            ans = json.loads(r.read())
        return ans["choices"][0]["message"]["content"]


def _extract_json(text: str) -> Optional[Any]:
    text = text.strip()
    fence = re.search(r"```(?:json)?\s*(.*?)```", text, re.S)
    if fence:
        text = fence.group(1)
    start = min([i for i in (text.find("{"), text.find("[")) if i >= 0], default=-1)
    if start < 0:
        return None
    try:
        return json.loads(text[start:])
    except ValueError:
        end = max(text.rfind("}"), text.rfind("]"))
        try:
            return json.loads(text[start:end + 1])
        except ValueError:
            return None
