"""Thin LLM layer over the Anthropic Messages API.

Agents depend on the `LLM` protocol, not on the SDK, so tests inject a fake and the
platform runs fully offline (deterministic heuristics) when no credentials are configured.
"""
from __future__ import annotations

import json
import logging
import os
from collections.abc import Callable
from typing import Any, Protocol

from ..config import settings

log = logging.getLogger(__name__)


class LLM(Protocol):
    mode: str

    def json(self, system: str, prompt: str, schema: dict, max_tokens: int = 8000) -> dict | None: ...

    def text(self, system: str, messages: list[dict], max_tokens: int = 4000) -> str | None: ...

    def tool_loop(self, system: str, prompt: str, tools: list[dict], handlers: dict[str, Callable[[dict], Any]],
                  max_turns: int = 12, server_tools: list[dict] | None = None) -> dict: ...


class OfflineLLM:
    """No model available: every call returns None and callers use their heuristic path."""
    mode = "offline"

    def json(self, *a, **k):  # noqa: ANN002, ANN003
        return None

    def text(self, *a, **k):  # noqa: ANN002, ANN003
        return None

    def tool_loop(self, *a, **k):  # noqa: ANN002, ANN003
        return {"ok": False, "reason": "offline", "transcript": []}


class ClaudeLLM:
    mode = "claude"

    def __init__(self, client=None, model: str | None = None):  # noqa: ANN001
        import anthropic
        self._anthropic = anthropic
        self.client = client or anthropic.Anthropic(max_retries=3, timeout=180.0)
        self.model = model or settings.llm_model

    def _create(self, **kw):  # noqa: ANN003
        kw.setdefault("output_config", {}).setdefault("effort", settings.llm_effort)
        try:
            # Server-side fallback: a policy decline is re-run on a fallback model in the same call.
            return self.client.beta.messages.create(model=self.model, betas=["server-side-fallback-2026-07-01"],
                                                    fallbacks="default", **kw)
        except (self._anthropic.BadRequestError, TypeError) as e:  # SDK or platform without fallbacks
            log.info("fallbacks unavailable (%s); retrying without", e)
            return self.client.messages.create(model=self.model, **kw)

    @staticmethod
    def _text_of(resp) -> str:  # noqa: ANN001
        return "".join(getattr(b, "text", "") for b in resp.content if getattr(b, "type", "") == "text")

    def json(self, system: str, prompt: str, schema: dict, max_tokens: int = 8000) -> dict | None:
        try:
            resp = self._create(max_tokens=max_tokens, system=system,
                                messages=[{"role": "user", "content": prompt}],
                                output_config={"format": {"type": "json_schema", "schema": schema}})
        except self._anthropic.APIError as e:
            log.warning("LLM json call failed: %s", e)
            return None
        if resp.stop_reason in ("refusal", "max_tokens"):
            log.warning("LLM json call stopped: %s", resp.stop_reason)
            return None
        try:
            return json.loads(self._text_of(resp))
        except json.JSONDecodeError:
            return None

    def text(self, system: str, messages: list[dict], max_tokens: int = 4000) -> str | None:
        try:
            resp = self._create(max_tokens=max_tokens, system=system, messages=messages)
        except self._anthropic.APIError as e:
            log.warning("LLM text call failed: %s", e)
            return None
        if resp.stop_reason == "refusal":
            return None
        return self._text_of(resp) or None

    def tool_loop(self, system: str, prompt: str, tools: list[dict], handlers: dict[str, Callable[[dict], Any]],
                  max_turns: int = 12, server_tools: list[dict] | None = None) -> dict:
        """Manual agentic loop: the model picks tools; we execute client tools and feed results back."""
        messages: list[dict] = [{"role": "user", "content": prompt}]
        transcript: list[dict] = []
        all_tools = [{**t, "strict": True} for t in tools] + (server_tools or [])
        for turn in range(max_turns):
            try:
                resp = self._create(max_tokens=16000, system=system, tools=all_tools, messages=messages)
            except self._anthropic.APIError as e:
                return {"ok": False, "reason": f"api_error: {e}", "transcript": transcript}
            messages.append({"role": "assistant", "content": resp.content})
            if resp.stop_reason == "pause_turn":
                continue
            if resp.stop_reason != "tool_use":
                return {"ok": resp.stop_reason == "end_turn", "reason": resp.stop_reason,
                        "final": self._text_of(resp), "transcript": transcript, "turns": turn + 1}
            results = []
            for block in resp.content:
                if getattr(block, "type", "") != "tool_use":
                    continue
                fn = handlers.get(block.name)
                try:
                    out = fn(dict(block.input)) if fn else {"error": f"unknown tool {block.name}"}
                    is_err = fn is None
                except Exception as e:  # tool failures go back to the model, not up the stack
                    out, is_err = {"error": str(e)}, True
                transcript.append({"tool": block.name, "input": dict(block.input), "error": is_err})
                results.append({"type": "tool_result", "tool_use_id": block.id,
                                "content": json.dumps(out, default=str)[:20000], "is_error": is_err})
            messages.append({"role": "user", "content": results})
        return {"ok": False, "reason": "max_turns", "transcript": transcript}


def has_credentials() -> bool:
    return bool(os.getenv("ANTHROPIC_API_KEY") or os.getenv("ANTHROPIC_AUTH_TOKEN") or os.getenv("ANTHROPIC_PROFILE"))


_llm: LLM | None = None


def get_llm() -> LLM:
    global _llm
    if _llm is None:
        _llm = ClaudeLLM() if settings.llm_enabled and has_credentials() else OfflineLLM()
    return _llm


def set_llm(llm: LLM | None) -> None:
    """Override the process-wide LLM (tests, CLI)."""
    global _llm
    _llm = llm
