"""Tests for API engines (streaming + tool loops), text sanitizer, prompt builder, and router."""

from __future__ import annotations

import asyncio
import json
from pathlib import Path
import time

import httpx
import pytest

from app.brain.prompt_builder import PromptBuilder
from app.brain.vault import VaultManager
from app.config import SettingsStore
from app.engines.api_engine import GeminiApiEngine, OpenAICompatEngine
from app.engines.base import EngineRequest, sanitize_text
from app.engines.router import EngineRouter
from app.security.secrets import SecretStore


def test_sanitize_text_strips_surrogates_and_pua() -> None:
    dirty = "Revenue is 42\ud83d and \ue200cite\ue202turn1\ue201 done."
    cleaned = sanitize_text(dirty)
    assert "\ud83d" not in cleaned
    assert "\ue200" not in cleaned
    assert "Revenue is 42\ufffd and citeturn1 done." == cleaned


def test_prompt_builder_assembles_kernel_memory_and_runtime(tmp_path: Path, project_root: Path) -> None:
    vaults = VaultManager(tmp_path / "brains")
    vaults.ensure_brain("Brain Default", init_git=False)
    vaults.write_text("Brain Default", "memory/MEMORY.md", "- Owner uses local Llama for background jobs\n")

    builder = PromptBuilder(project_root / "prompts", vaults)
    prompt = builder.build(
        brain="Brain Default",
        provider="local-llama",
        model="llama3.1:8b",
        channel="web",
        session_id="sess_123",
    )

    assert "JARVIS OS - System Prompt Kernel" in prompt
    assert "Active engine: `local-llama`" in prompt
    assert "Active model: `llama3.1:8b`" in prompt
    assert "Owner uses local Llama for background jobs" in prompt
    assert "Current session id: `sess_123`" in prompt
    assert "# === LANGUAGE ===" in prompt


@pytest.mark.asyncio
@pytest.mark.parametrize("provider,model", [
    ("openai", "openrouter/auto"),
    ("deepseek", "deepseek-flash"),
    ("deepseek", "deepseek-v4-pro"),
])
async def test_openai_compat_engine_streaming_and_tool_loop(provider, model) -> None:
    call_count = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal call_count
        call_count += 1
        payload = json.loads(request.content)
        assert payload["model"] == model
        if provider == "deepseek":
            assert payload["thinking"] == {"type": "disabled"}
        else:
            assert "thinking" not in payload
        if call_count == 1:
            sse = (
                'data: {"choices":[{"delta":{"tool_calls":[{"index":0,"id":"tc_1","function":{"name":"get_sum","arguments":"{\\"a\\":2,"}}]}}]}\n\n'
                'data: {"choices":[{"delta":{"tool_calls":[{"index":0,"function":{"arguments":"\\"b\\":3}"}}]}}]}\n\n'
                "data: [DONE]\n\n"
            )
            return httpx.Response(200, content=sse.encode(), headers={"content-type": "text/event-stream"})

        body = json.loads(request.content.decode())
        assert any(m.get("role") == "tool" and m.get("content") == "5" for m in body["messages"])
        sse2 = (
            'data: {"choices":[{"delta":{"content":"Sum is "}}]}\n\n'
            'data: {"choices":[{"delta":{"content":"5."}}],"usage":{"prompt_tokens":10,"completion_tokens":4}}\n\n'
            "data: [DONE]\n\n"
        )
        return httpx.Response(200, content=sse2.encode(), headers={"content-type": "text/event-stream"})

    engine = OpenAICompatEngine(
        provider_id=provider,
        base_url="https://mock.local/v1",
        api_key="test-key",
        transport=httpx.MockTransport(handler),
    )

    async def exec_tool(name: str, args: dict) -> str:
        assert name == "get_sum"
        return str(args["a"] + args["b"])

    req = EngineRequest(
        session_id="s1",
        brain="Brain Default",
        system_prompt="You are Jarvis.",
        messages=[{"role": "user", "content": "Add 2 and 3"}],
        provider=provider,
        model=model,
        tools=[{"name": "get_sum", "description": "Add", "parameters": {"type": "object"}}],
        tool_executor=exec_tool,
    )

    events = [ev async for ev in engine.stream(req)]
    types = [e.type for e in events]
    assert "tool_call" in types
    assert "tool_result" in types
    assert events[-1].type == "final"
    assert events[-1].content == "Sum is 5."
    assert events[-1].usage["input_tokens"] == 10


@pytest.mark.asyncio
async def test_gemini_api_engine_streaming_and_function_call() -> None:
    turn = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal turn
        turn += 1
        if turn == 1:
            chunk = {"candidates": [{"content": {"parts": [{"functionCall": {"name": "ping", "args": {"x": 1}}}]}}]}
            sse = f"data: {json.dumps(chunk)}\n\n"
            return httpx.Response(200, content=sse.encode(), headers={"content-type": "text/event-stream"})

        chunk2 = {
            "candidates": [{"content": {"parts": [{"text": "Pong received!"}]}}],
            "usageMetadata": {"promptTokenCount": 7, "candidatesTokenCount": 3},
        }
        sse2 = f"data: {json.dumps(chunk2)}\n\n"
        return httpx.Response(200, content=sse2.encode(), headers={"content-type": "text/event-stream"})

    engine = GeminiApiEngine(api_key="gem-key", transport=httpx.MockTransport(handler))

    async def exec_tool(name: str, args: dict) -> str:
        return f"pong:{name}:{args['x']}"

    req = EngineRequest(
        session_id="s2",
        brain="Brain Default",
        system_prompt="You are Jarvis.",
        messages=[{"role": "user", "content": "Ping"}],
        provider="gemini-api",
        model="gemini-2.0-flash",
        tools=[{"name": "ping", "description": "Ping", "parameters": {"type": "object"}}],
        tool_executor=exec_tool,
    )

    events = [ev async for ev in engine.stream(req)]
    assert any(e.type == "tool_call" and e.tool_name == "ping" for e in events)
    assert events[-1].type == "final"
    assert events[-1].content == "Pong received!"


@pytest.mark.asyncio
async def test_gemini_api_engine_schema_sanitization() -> None:
    captured_payloads: list[dict] = []

    def handler(request: httpx.Request) -> httpx.Response:
        data = json.loads(request.read().decode())
        captured_payloads.append(data)
        chunk = {"candidates": [{"content": {"parts": [{"text": "OK"}]}}]}
        sse = f"data: {json.dumps(chunk)}\n\ndata: [DONE]\n\n"
        return httpx.Response(200, content=sse.encode(), headers={"content-type": "text/event-stream"})

    engine = GeminiApiEngine(api_key="gem-key", transport=httpx.MockTransport(handler))

    req = EngineRequest(
        session_id="s_gemini_clean",
        brain="Brain Default",
        system_prompt="You are Jarvis.",
        messages=[{"role": "user", "content": "Check email"}],
        provider="gemini-api",
        model="gemini-2.0-flash",
        tools=[
            {
                "name": "mcp__composio__COMPOSIO_SEARCH",
                "description": "Search tools",
                "parameters": {
                    "$schema": "http://json-schema.org/draft-07/schema#",
                    "type": "object",
                    "additionalProperties": False,
                    "title": "SearchArgs",
                    "properties": {
                        "queries": {
                            "type": "array",
                            "items": {
                                "type": "string",
                                "additionalProperties": False,
                                "default": "inbox",
                            },
                        }
                    },
                    "required": ["queries"],
                },
            }
        ],
    )

    events = [ev async for ev in engine.stream(req)]
    assert len(captured_payloads) == 1
    sent_payload = captured_payloads[0]

    decls = sent_payload["tools"][0]["functionDeclarations"]
    assert len(decls) == 1
    params = decls[0]["parameters"]

    # Verify Gemini-incompatible fields are completely stripped
    assert "$schema" not in params
    assert "additionalProperties" not in params
    assert "title" not in params
    assert "additionalProperties" not in params["properties"]["queries"]["items"]
    assert "default" not in params["properties"]["queries"]["items"]

    # Verify standard valid schema structure is preserved
    assert params["type"] == "object"
    assert "queries" in params["properties"]
    assert params["properties"]["queries"]["type"] == "array"
    assert params["properties"]["queries"]["items"]["type"] == "string"
    assert params["required"] == ["queries"]

    assert events[-1].type == "final"
    assert events[-1].content == "OK"



def test_engine_router_resolution_priority(tmp_path: Path) -> None:
    settings = SettingsStore(tmp_path, SecretStore(tmp_path))
    router = EngineRouter(settings)

    # Default main and aux roles
    assert router.resolve_target(role="main") == ("openrouter", "openrouter/auto")
    assert router.resolve_target(role="aux") == ("local-llama", "llama3.1:8b")

    # Session pinned beats main default
    assert router.resolve_target(pinned_provider="gemini-api", pinned_model="gemini-2.5-pro") == (
        "gemini-api",
        "gemini-2.5-pro",
    )

    # Explicit per-turn override beats pinned
    assert router.resolve_target(
        override_provider="local-llama",
        override_model="llama3.2:3b",
        pinned_provider="gemini-api",
    ) == ("local-llama", "llama3.2:3b")

    # When aux_provider is set to openrouter without a key, but gemini_api_key is configured,
    # aux gracefully falls back to main provider (gemini-api)
    settings.update({
        "gemini_api_key": "AIzaSyFakeKey",
        "model": {
            "main_provider": "gemini-api",
            "main_model": "gemini-3.8-flash",
            "aux_provider": "openrouter",
            "aux_model": "openrouter/auto",
        },
    })
    assert router.resolve_target(role="aux") == ("gemini-api", "gemini-3.8-flash")
    assert router.resolve_target(role="main") == ("gemini-api", "gemini-3.8-flash")


@pytest.mark.asyncio
async def test_local_llama_num_ctx_and_mcp_filtering() -> None:
    captured_payloads: list[dict] = []

    def handler(request: httpx.Request) -> httpx.Response:
        data = json.loads(request.read().decode())
        captured_payloads.append(data)
        sse = 'data: {"choices":[{"delta":{"content":"Привет"}}]}\n\ndata: [DONE]\n\n'
        return httpx.Response(200, content=sse.encode(), headers={"content-type": "text/event-stream"})

    engine = OpenAICompatEngine(
        provider_id="local-llama",
        base_url="http://127.0.0.1:11434/v1",
        num_ctx=16384,
        transport=httpx.MockTransport(handler),
    )

    req = EngineRequest(
        session_id="s_local",
        brain="Brain Default",
        system_prompt="You are Jarvis.",
        messages=[{"role": "user", "content": "Привет"}],
        provider="local-llama",
        model="hf.co/gguf/Qwen3.5-2B-GGUF:Q4_K_M",
        tools=[
            {"name": "vault_read", "description": "Read file", "parameters": {}},
            {"name": "mcp__composio__COMPOSIO_SEARCH", "description": "Huge remote schema", "parameters": {}},
        ],
    )

    events = [ev async for ev in engine.stream(req)]
    assert len(captured_payloads) == 1
    sent_payload = captured_payloads[0]

    # 1. num_ctx is configured in options
    assert sent_payload.get("options", {}).get("num_ctx") == 16384

    # 2. Remote MCP tool is filtered out to avoid context overflow for local models
    tool_names = [t["function"]["name"] for t in sent_payload.get("tools", [])]
    assert "vault_read" in tool_names
    assert "mcp__composio__COMPOSIO_SEARCH" not in tool_names

    # 3. Streamed result is received cleanly
    assert events[-1].type == "final"
    assert events[-1].content == "Привет"


@pytest.mark.asyncio
async def test_concurrent_tool_execution_parallel_speedup() -> None:
    turn = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal turn
        turn += 1
        if turn == 1:
            chunk = {
                "choices": [
                    {
                        "delta": {
                            "tool_calls": [
                                {
                                    "index": 0,
                                    "id": "c1",
                                    "function": {"name": "sleep_tool", "arguments": json.dumps({"tag": "A"})},
                                },
                                {
                                    "index": 1,
                                    "id": "c2",
                                    "function": {"name": "sleep_tool", "arguments": json.dumps({"tag": "B"})},
                                },
                            ]
                        }
                    }
                ]
            }
            body = f"data: {json.dumps(chunk)}\n\ndata: [DONE]\n\n"
            return httpx.Response(200, content=body.encode(), headers={"content-type": "text/event-stream"})

        chunk2 = {"choices": [{"delta": {"content": "Both finished"}}]}
        body2 = f"data: {json.dumps(chunk2)}\n\ndata: [DONE]\n\n"
        return httpx.Response(200, content=body2.encode(), headers={"content-type": "text/event-stream"})

    engine = OpenAICompatEngine(
        provider_id="openai",
        base_url="https://mock.local/v1",
        api_key="mock",
        transport=httpx.MockTransport(handler),
    )

    async def exec_tool(name: str, args: dict) -> str:
        await asyncio.sleep(0.08)
        return f"done_{args.get('tag')}"

    req = EngineRequest(
        session_id="s_parallel",
        brain="Brain Default",
        system_prompt="You are Jarvis.",
        messages=[{"role": "user", "content": "Run both"}],
        provider="openai",
        model="openrouter/auto",
        tools=[{"name": "sleep_tool", "description": "Sleep", "parameters": {}}],
        tool_executor=exec_tool,
    )

    t0 = time.perf_counter()
    events = [ev async for ev in engine.stream(req)]
    elapsed = time.perf_counter() - t0

    tool_calls = [ev for ev in events if ev.type == "tool_call"]
    tool_results = [ev for ev in events if ev.type == "tool_result"]

    assert len(tool_calls) == 2
    assert len(tool_results) == 2
    assert events[-1].type == "final"
    assert events[-1].content == "Both finished"
    # If sequential, 2 * 0.08s = 0.16s+. Because it's concurrent, elapsed should be well below 0.15s.
    assert elapsed < 0.15


@pytest.mark.asyncio
async def test_openai_compat_empty_after_tools_triggers_summary_pass() -> None:
    payloads: list[dict] = []

    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content.decode())
        payloads.append(body)
        turn = len(payloads)
        if turn == 1:
            sse = (
                'data: {"choices":[{"delta":{"tool_calls":[{"index":0,"id":"t1","function":{"name":"composio_gmail","arguments":"{\\"action\\":\\"trash\\",\\"message_id\\":\\"m1\\"}"}}]}}]}\n\n'
                "data: [DONE]\n\n"
            )
            return httpx.Response(200, content=sse.encode(), headers={"content-type": "text/event-stream"})
        if turn == 2:
            # Provider finishes with empty delta right after tool execution
            sse = 'data: {"choices":[{"delta":{},"finish_reason":"stop"}]}\n\ndata: [DONE]\n\n'
            return httpx.Response(200, content=sse.encode(), headers={"content-type": "text/event-stream"})
        # Third turn has tools stripped so model returns a clean text summary
        assert "tools" not in body
        sse3 = 'data: {"choices":[{"delta":{"content":"Письмо m1 перемещено в корзину."}}]}\n\ndata: [DONE]\n\n'
        return httpx.Response(200, content=sse3.encode(), headers={"content-type": "text/event-stream"})

    engine = OpenAICompatEngine(
        provider_id="openai",
        base_url="https://mock.local/v1",
        api_key="test",
        transport=httpx.MockTransport(handler),
    )

    async def exec_tool(_name: str, _args: dict) -> str:
        return "Письмо m1 перемещено в корзину."

    req = EngineRequest(
        session_id="s_empty_summary",
        brain="Brain Default",
        system_prompt="You are Jarvis.",
        messages=[{"role": "user", "content": "Удали письмо"}],
        provider="openai",
        model="openrouter/auto",
        tools=[{"name": "composio_gmail", "description": "Gmail", "parameters": {"type": "object"}}],
        tool_executor=exec_tool,
    )

    events = [ev async for ev in engine.stream(req)]
    assert len(payloads) == 3
    assert events[-1].type == "final"
    assert "перемещено в корзину" in events[-1].content


@pytest.mark.asyncio
async def test_openai_compat_inline_sse_error_surfaces_error() -> None:
    def handler(_request: httpx.Request) -> httpx.Response:
        sse = 'data: {"error":{"message":"Upstream provider timed out","code":504}}\n\ndata: [DONE]\n\n'
        return httpx.Response(200, content=sse.encode(), headers={"content-type": "text/event-stream"})

    engine = OpenAICompatEngine(
        provider_id="openai",
        base_url="https://mock.local/v1",
        api_key="test",
        transport=httpx.MockTransport(handler),
    )
    req = EngineRequest(
        session_id="s_sse_err",
        brain="Brain Default",
        system_prompt="You are Jarvis.",
        messages=[{"role": "user", "content": "Удали письма"}],
        provider="openai",
        model="openrouter/auto",
    )
    events = [ev async for ev in engine.stream(req)]
    assert len(events) == 1
    assert events[0].type == "error"
    assert "Upstream provider timed out" in events[0].content


@pytest.mark.asyncio
async def test_gemini_api_empty_after_tools_triggers_summary_pass() -> None:
    payloads: list[dict] = []

    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.read().decode())
        payloads.append(body)
        turn = len(payloads)
        if turn == 1:
            chunk = {"candidates": [{"content": {"parts": [{"functionCall": {"name": "composio_gmail", "args": {"action": "trash"}}}]}}]}
            return httpx.Response(200, content=f"data: {json.dumps(chunk)}\n\n".encode(), headers={"content-type": "text/event-stream"})
        if turn == 2:
            chunk = {"candidates": [{"finishReason": "MALFORMED_FUNCTION_CALL", "content": {"parts": []}}]}
            return httpx.Response(200, content=f"data: {json.dumps(chunk)}\n\n".encode(), headers={"content-type": "text/event-stream"})
        assert "tools" not in body
        chunk3 = {"candidates": [{"content": {"parts": [{"text": "Письма удалены в корзину."}]}}]}
        return httpx.Response(200, content=f"data: {json.dumps(chunk3)}\n\n".encode(), headers={"content-type": "text/event-stream"})

    engine = GeminiApiEngine(api_key="gem-key", transport=httpx.MockTransport(handler))

    async def exec_tool(_name: str, _args: dict) -> str:
        return "Готово"

    req = EngineRequest(
        session_id="s_gem_summary",
        brain="Brain Default",
        system_prompt="You are Jarvis.",
        messages=[{"role": "user", "content": "Удали письма"}],
        provider="gemini-api",
        model="gemini-2.0-flash",
        tools=[{"name": "composio_gmail", "description": "Gmail", "parameters": {"type": "object"}}],
        tool_executor=exec_tool,
    )
    events = [ev async for ev in engine.stream(req)]
    assert len(payloads) == 3
    assert events[-1].type == "final"
    assert events[-1].content == "Письма удалены в корзину."



