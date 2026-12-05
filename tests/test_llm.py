"""Provider plumbing against a fake Anthropic streaming endpoint (no network)."""
from __future__ import annotations

import json

import anthropic
import httpx2 as httpx
import pytest

from arxclips import llm


def sse(events):
    return "".join(f"event: {e['type']}\ndata: {json.dumps(e)}\n\n" for e in events).encode()


def stream_body(text: str, stop_reason: str = "end_turn"):
    return sse([
        {"type": "message_start", "message": {
            "id": "msg_test", "type": "message", "role": "assistant", "model": "claude-opus-5-5",
            "content": [], "stop_reason": None, "stop_sequence": None,
            "usage": {"input_tokens": 10, "output_tokens": 0}}},
        {"type": "content_block_start", "index": 0, "content_block": {"type": "thinking", "thinking": "", "signature": ""}},
        {"type": "content_block_delta", "index": 0, "delta": {"type": "thinking_delta", "thinking": "Looking at topics."}},
        {"type": "content_block_delta", "index": 0, "delta": {"type": "signature_delta", "signature": "sig"}},
        {"type": "content_block_stop", "index": 0},
        {"type": "content_block_start", "index": 1, "content_block": {"type": "text", "text": ""}},
        {"type": "content_block_delta", "index": 1, "delta": {"type": "text_delta", "text": text[: len(text) // 2]}},
        {"type": "content_block_delta", "index": 1, "delta": {"type": "text_delta", "text": text[len(text) // 2:]}},
        {"type": "content_block_stop", "index": 1},
        {"type": "message_delta", "delta": {"stop_reason": stop_reason, "stop_sequence": None}, "usage": {"output_tokens": 42}},
        {"type": "message_stop"},
    ])


def make_provider(monkeypatch, body: bytes, seen: list):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-ant-test")

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(json.loads(request.content))
        return httpx.Response(200, content=body, headers={"content-type": "text/event-stream"})

    prov = llm.AnthropicProvider("claude-opus-5-5", effort="high")
    prov._client = anthropic.Anthropic(api_key="sk-ant-test", http_client=httpx.Client(transport=httpx.MockTransport(handler)))
    return prov


SCHEMA = {"type": "object", "properties": {"ok": {"type": "boolean"}}, "required": ["ok"], "additionalProperties": False}


def test_anthropic_stream_and_request_shape(monkeypatch):
    seen = []
    prov = make_provider(monkeypatch, stream_body('{"ok": true}'), seen)
    out = prov.complete("sys", "user", SCHEMA, "ping")
    assert json.loads(out) == {"ok": True}
    req = seen[0]
    assert req["model"] == "claude-opus-5-5" and req["stream"] is True
    assert req["thinking"] == {"type": "adaptive"}
    assert req["output_config"]["effort"] == "high"
    assert req["output_config"]["format"] == {"type": "json_schema", "schema": SCHEMA}
    assert "budget_tokens" not in json.dumps(req)


def test_anthropic_refusal_and_cutoff(monkeypatch):
    prov = make_provider(monkeypatch, stream_body("", "refusal"), [])
    with pytest.raises(llm.LLMRefusal):
        prov.complete("s", "u", SCHEMA, "ping")
    prov = make_provider(monkeypatch, stream_body('{"ok": tr', "max_tokens"), [])
    with pytest.raises(llm.LLMError):
        prov.complete("s", "u", SCHEMA, "ping")


def test_missing_key_is_unavailable(monkeypatch):
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    monkeypatch.setattr(llm, "secret", lambda name: "")
    with pytest.raises(llm.LLMUnavailable):
        llm.AnthropicProvider("claude-opus-5-5")
