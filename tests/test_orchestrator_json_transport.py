"""Provider wire contract for proposal-only Orchestrator (offline, no real keys)."""
import json
import logging

import httpx
import pytest

from app.engines.api_engine import GeminiApiEngine, OpenAICompatEngine
from app.engines.base import EngineRequest
from app.engines.orchestrator import OrchestratorEngine

_TEST_KEY = "local-test-credential-never-log"
_TEST_PROMPT = "Вымышленный каталог"
_TEST_RESPONSE = "diagnostic-response-must-not-leak"


def sse(*chunks):
    return httpx.Response(
        200, headers={"content-type": "text/event-stream"},
        text="".join(f"data: {json.dumps(chunk)}\n\n" for chunk in chunks),
    )


def gemini(content, finish="STOP"):
    parts = [{"text": "thought is not part of JSON", "thought": True}, {"text": content[:12]}]
    return sse(
        {"candidates": [{"content": {"parts": parts}}]},
        {"candidates": [{"content": {"parts": [{"text": content[12:]}]}, "finishReason": finish}]},
    )


class Router:
    def __init__(self, on_gemini, on_deepseek):
        self.engines = {
            "gemini-api": GeminiApiEngine(api_key=_TEST_KEY, transport=httpx.MockTransport(on_gemini)),
            "deepseek": OpenAICompatEngine(
                provider_id="deepseek", api_key="test", base_url="https://api.deepseek.com",
                transport=httpx.MockTransport(on_deepseek),
            ),
        }

    def build_engine(self, provider, **kwargs):
        assert kwargs["allow_fallback"] is False
        return self.engines[provider]


def no_request(request):
    pytest.fail(f"Unexpected request to {request.url.host}")


def orchestrator(gemini_handler, deepseek_handler=no_request):
    return OrchestratorEngine(
        router=Router(gemini_handler, deepseek_handler),
        primary_provider="deepseek", primary_model="deepseek-v4-pro",
        worker_provider="gemini-api", worker_model="gemini-3.5-flash-lite",
    )


def user_request():
    return EngineRequest(
        session_id="test", brain="test", system_prompt="must not be reused", provider="", model="",
        messages=[{"role": "user", "content": "must not be reused"}],
        public_chat_text=_TEST_PROMPT,
    )


def assert_gemini(request, field):
    assert request.url.path.endswith("/gemini-3.5-flash-lite:streamGenerateContent")
    assert request.url.params == httpx.QueryParams(alt="sse")
    assert request.headers["x-goog-api-key"] == _TEST_KEY
    body = json.loads(request.content)
    assert "tools" not in body
    assert "must not be reused" not in request.content.decode()
    cfg = body["generationConfig"]
    assert cfg["responseMimeType"] == "application/json"
    assert field in cfg["responseJsonSchema"]["required"]


@pytest.mark.asyncio
async def test_catalog_uses_native_json_in_all_steps_without_thoughts():
    calls = []
    steps = [
        {"goal": f"Шаг {i}", "files": [], "verify": "Проверить", "level": level, "risk": risk}
        for i, (level, risk) in enumerate(
            [("math", "none"), ("architecture", "none"), ("logic", "data")], 1
        )
    ]

    def on_gemini(request):
        field = "steps" if not calls else "proposal"
        assert_gemini(request, field)
        calls.append("gemini")
        if field == "steps":
            schema = json.loads(request.content)["generationConfig"]["responseJsonSchema"]
            assert "strong_step" in schema["required"]
            assert schema["properties"]["strong_step"]["type"] == "integer"
            data = {"steps": steps, "strong_step": 2}
        else:
            data = {"status": "ready", "proposal": "Черновик"}
        return gemini(json.dumps(data))

    def on_deepseek(request):
        body = json.loads(request.content)
        calls.append("deepseek")
        assert "tools" not in body
        assert body["model"] == "deepseek-v4-pro"
        assert body["response_format"] == {"type": "json_object"}
        return sse(
            {"choices": [{"delta": {"reasoning_content": "not JSON"}}]},
            {"choices": [{"delta": {"content": '{"status":"ready","proposal":"Architecture"}'}}]},
            {"choices": [{"delta": {}, "finish_reason": "stop"}]},
        )

    events = [ev async for ev in orchestrator(on_gemini, on_deepseek).stream(user_request())]
    assert calls == ["gemini", "gemini", "deepseek", "gemini", "gemini"]
    assert not any(ev.type in ("error", "tool_call", "tool_result") for ev in events)
    assert events[-1].type == "final"
    assert "Architecture" in events[-1].content and "not JSON" not in events[-1].content


@pytest.mark.asyncio
@pytest.mark.parametrize("reply,error_fragment", [
    ("malformed", "не соответствует формату JSON"),
    ("truncated", "MAX_TOKENS"),
    ("unavailable", "ошибка Gemini API (HTTP 404)"),
    ("invalid_plan", "3–6 шагов"),
])
async def test_bad_planning_response_stops_after_one_call(reply, error_fragment):
    calls = []

    def on_gemini(request):
        assert_gemini(request, "steps")
        calls.append(request)
        if reply == "unavailable":
            return httpx.Response(404, json={"error": "synthetic raw provider error"})
        if reply == "invalid_plan":
            return gemini('{"steps":[]}')
        if reply == "truncated":
            return gemini('{"steps":', finish="MAX_TOKENS")
        return gemini('ordinary prose')

    events = [ev async for ev in orchestrator(on_gemini).stream(user_request())]
    assert len(calls) == 1
    assert [ev.type for ev in events] == ["status", "error"]
    assert error_fragment in events[-1].content
    assert "ordinary prose" not in events[-1].content
    assert "synthetic raw provider error" not in events[-1].content


class UnreadableErrorBody(httpx.AsyncByteStream):
    async def __aiter__(self):
        pytest.fail("The HTTP error body must not be read")
        yield b""


@pytest.mark.asyncio
@pytest.mark.parametrize(("scenario", "code", "detail"), [
    (400, "api_http", "HTTP 400"),
    (429, "api_http", "HTTP 429"),
    (503, "api_http", "HTTP 503"),
    ("embedded_error", "api_stream", "ошибка Gemini API внутри потока"),
    ("truncated", "max_tokens", "MAX_TOKENS"),
    ("missing_finish", "incomplete", "не завершил ответ"),
    ("unknown_finish", "incomplete", "не завершил ответ"),
    ("blocked", "blocked", "заблокировал"),
    ("invalid_stream", "invalid_stream", "некорректный поток"),
    ("invalid_json", "invalid_json", "не соответствует формату JSON"),
    ("empty", "empty", "пустой ответ"),
    ("timeout", "timeout", "истекло время"),
    ("transport", "transport", "сбой соединения"),
])
async def test_diagnostics_are_safe_and_stop_without_retry(scenario, code, detail, caplog):
    calls = []

    def on_gemini(request):
        assert_gemini(request, "steps")
        calls.append(request)
        if isinstance(scenario, int):
            return httpx.Response(scenario, stream=UnreadableErrorBody())
        if scenario == "embedded_error":
            return sse({"error": {"message": f"{_TEST_KEY}: {_TEST_PROMPT}: {_TEST_RESPONSE}"}})
        if scenario == "truncated":
            return gemini(_TEST_RESPONSE, finish="MAX_TOKENS")
        if scenario == "unknown_finish":
            return gemini(_TEST_RESPONSE, finish=_TEST_KEY)
        if scenario == "blocked":
            return sse({"promptFeedback": {"blockReason": "SAFETY", "blockReasonMessage": _TEST_PROMPT}})
        if scenario == "invalid_stream":
            return httpx.Response(200, text=f"data: {_TEST_RESPONSE}\n\n")
        if scenario == "invalid_json":
            return gemini(_TEST_RESPONSE)
        if scenario == "empty":
            return sse({"candidates": [{"finishReason": "STOP"}]})
        if scenario == "timeout":
            raise httpx.ReadTimeout(f"{_TEST_KEY} {_TEST_RESPONSE}", request=request)
        if scenario == "transport":
            raise httpx.ReadError(f"{_TEST_PROMPT} {_TEST_RESPONSE}", request=request)
        return sse({"candidates": [{"content": {"parts": [{"text": _TEST_RESPONSE}]}}]})

    with caplog.at_level(logging.INFO):
        events = [ev async for ev in orchestrator(on_gemini).stream(user_request())]
    assert len(calls) == 1
    assert [ev.type for ev in events] == ["status", "error"]
    assert events[-1].content.startswith("Планирование: ")
    assert detail in events[-1].content
    assert f"code={code}" in caplog.text
    if isinstance(scenario, int):
        assert f"http_status={scenario}" in caplog.text
    for secret in (_TEST_KEY, _TEST_PROMPT, _TEST_RESPONSE):
        assert secret not in caplog.text
        assert all(secret not in ev.content for ev in events)
