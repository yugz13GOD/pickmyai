"""ClaudeLLM wiring against a stub SDK client (no network)."""
import json
from types import SimpleNamespace as NS

from app.agents.llm import ClaudeLLM


class StubMessages:
    def __init__(self, responses):
        self.responses, self.calls = list(responses), []

    def create(self, **kw):
        self.calls.append(kw)
        return self.responses.pop(0)


def make(responses):
    msgs = StubMessages(responses)
    client = NS(beta=NS(messages=msgs), messages=msgs)
    return ClaudeLLM(client=client, model="claude-opus-5-5"), msgs


def text(t, stop="end_turn"):
    return NS(content=[NS(type="text", text=t)], stop_reason=stop)


def test_json_uses_structured_output_and_fallbacks():
    llm, msgs = make([text(json.dumps({"plans": []}))])
    assert llm.json("sys", "page", {"type": "object"}) == {"plans": []}
    call = msgs.calls[0]
    assert call["output_config"]["format"]["type"] == "json_schema"
    assert call["output_config"]["effort"] and call["fallbacks"] == "default"
    assert "thinking" not in call and "tool_choice" not in call


def test_refusal_returns_none():
    llm, _ = make([text("", stop="refusal")])
    assert llm.json("s", "p", {}) is None


def test_tool_loop_executes_tools_and_returns_errors_to_model():
    tool_call = NS(type="tool_use", id="t1", name="fetch_page", input={"url": "https://x.test"})
    bad_call = NS(type="tool_use", id="t2", name="boom", input={})
    llm, msgs = make([NS(content=[tool_call, bad_call], stop_reason="tool_use"), text("done")])
    seen = []

    def boom(_):
        raise RuntimeError("kaput")

    out = llm.tool_loop("sys", "go", [{"name": "fetch_page", "description": "d", "input_schema": {
        "type": "object", "properties": {"url": {"type": "string"}}, "required": ["url"], "additionalProperties": False}}],
        {"fetch_page": lambda a: seen.append(a) or {"ok": 1}, "boom": boom})
    assert out["ok"] and out["final"] == "done" and seen == [{"url": "https://x.test"}]
    results = msgs.calls[1]["messages"][2]["content"]
    assert [r["is_error"] for r in results] == [False, True]
    assert msgs.calls[0]["tools"][0]["strict"] is True
