import asyncio
import json

import pytest

from app.engines.base import EngineEvent, EngineRequest
from app.engines.orchestrator import OrchestratorEngine


def step(level="routine", risk="none"):
    return dict(goal="Изменить заголовок", files=["src/title.py"], verify="pytest", level=level, risk=risk)


def plan(*steps, strong_step=0):
    return {"steps": list(steps), "strong_step": strong_step}


OK = {"status":"ready","proposal":"Предложение для заголовка"}
NO = {"status":"blocked","proposal":"Недостаточно входных данных"}


class Router:
    def __init__(self, replies):
        self.replies, self.requests, self.targets = list(replies), [], []

    def build_engine(self, provider, **kwargs):
        assert not kwargs["allow_fallback"]
        assert kwargs["run_mode"] == "full"
        self.targets.append((provider, kwargs["model"]))
        return self

    async def stream(self, req):
        self.requests.append(req)
        reply = self.replies.pop(0)
        if reply == "idle":
            await asyncio.sleep(600)
        if isinstance(reply, EngineEvent):
            yield reply
        else:
            yield EngineEvent(type="final", content=json.dumps(reply))


def setup(replies, **override):
    r = Router(replies)
    args = dict(router=r, primary_provider="deepseek", primary_model="deepseek-v4-pro",
                worker_provider="gemini-api", worker_model="gemini-3.5-flash-lite")
    args.update(override)
    return r, OrchestratorEngine(**args)


def req(text="Составь предложение"):
    return EngineRequest(session_id="turn", brain="Owner", provider="ignored", model="ignored", system_prompt="SECRET",
                         messages=[{"role":"user","content":"PRIVATE_HISTORY"}], tools=[{"secret":"SECRET"}],
                         tool_executor=lambda *_: 1/0, public_chat_text=text)


async def collect(e,r):
    return [ev async for ev in e.stream(r)]


def run(e,r=None):
    return asyncio.run(collect(e, r or req()))


def test_execution_routes_and_privacy():
    r,e = setup([plan(step(),step("architecture","server"),step(), strong_step=2),OK,OK,OK,OK])
    result = run(e)
    assert result[-1].type == "final"
    assert result[-1].content == "".join(ev.content for ev in result if ev.type == "text")
    assert "Файлы не изменялись" in result[-1].content
    assert [p for p,m in r.targets] == ["gemini-api","gemini-api","deepseek","gemini-api","gemini-api"]
    for inner in r.requests:
        assert not inner.tools and inner.tool_executor is None and inner.public_chat_text is None
        assert "SECRET" not in str(inner) and "PRIVATE_HISTORY" not in str(inner)
    assert not r.replies


def test_two_failures_stop_entire_run():
    r,e = setup([plan(step(),step(),step()),NO,NO])
    result = run(e)
    assert result[-1].type == "error" and "две неудачи" in result[-1].content
    assert [p for p,m in r.targets] == ["gemini-api","gemini-api","deepseek"]


def test_reserved_hardest_does_not_escalate_other_step():
    r,e = setup([plan(step(),step(),step("math"), strong_step=3),NO,OK,OK,OK])
    assert run(e)[-1].type == "final"
    assert [p for p,m in r.targets] == ["gemini-api"] * 4 + ["deepseek"]


def test_multiple_difficult_steps_use_only_the_nominated_step_for_pro():
    p = plan(step("architecture", "security"), step("logic", "data"), step("math"), strong_step=2)
    r,e = setup([p, OK, OK, NO, OK, OK, OK])
    assert run(e)[-1].type == "final"
    assert [(req.session_id.split(":")[-1], req.provider) for req in r.requests] == [
        ("plan", "gemini-api"), ("step1-1", "gemini-api"), ("review1-1", "gemini-api"),
        ("step2-1", "deepseek"), ("step2-2", "gemini-api"), ("review2-2", "gemini-api"),
        ("step3-1", "gemini-api"),
    ]


@pytest.mark.parametrize("selection", [None, True, "2", 2.0, -1, 4, [2, 3], 1])
def test_invalid_selection_never_authorizes_pro_even_if_worker_needs_retry(selection):
    r,e = setup([plan(step(), step("logic"), step("math"), strong_step=selection), NO, OK, OK, OK])
    assert run(e)[-1].type == "final"
    assert [p for p,m in r.targets] == ["gemini-api"] * 5


def test_missing_selection_does_not_charge_for_an_ambiguous_plan():
    r,e = setup([{"steps": [step("architecture"), step("logic"), step()]}, OK, OK, OK])
    assert run(e)[-1].type == "final"
    assert [p for p,m in r.targets] == ["gemini-api"] * 4


def test_no_preselected_step_allows_one_escalation_on_retry():
    r,e = setup([plan(step(), step(), step()), NO, OK, NO, OK, OK])
    assert run(e)[-1].type == "final"
    assert [p for p,m in r.targets] == ["gemini-api", "gemini-api", "deepseek", "gemini-api", "gemini-api", "gemini-api"]


@pytest.mark.parametrize("txt", [None, "", "a"*12001, "[Вложение notes.md]"])
def test_invalid_input_never_sent(txt):
    r,e = setup([])
    assert run(e,req(txt))[-1].type == "error" and not r.requests


@pytest.mark.parametrize("over", [{"primary_provider":"codex-cli"}, {"worker_provider":"dashscope"},
                                  {"worker_provider":"openrouter"}, {"primary_model":"deepseek-flash"}])
def test_unapproved_route_rejected(over):
    with pytest.raises(ValueError):
        setup([],**over)


@pytest.mark.parametrize("bad", [plan(step()),
                                 plan(dict(step(),files=["../x"]),step(),step()), plan({},step(),step())])
def test_invalid_plan_stops_before_dispatch(bad):
    r,e = setup([bad])
    assert run(e)[-1].type == "error" and len(r.targets) == 1


def test_tool_and_budget_errors_not_retried_or_forwarded():
    for typ in ["tool_call","error"]:
        r,e = setup([plan(step(),step(),step()),EngineEvent(type=typ, content="SECRET")])
        last = run(e)[-1]
        assert last.type == "error" and "SECRET" not in last.content and len(r.targets) == 2


def test_cancel_interrupts_stalled_call():
    async def check():
        r,e = setup(["idle"])
        request = req()
        request.cancel_event = asyncio.Event()
        asyncio.get_running_loop().call_later(.01, request.cancel_event.set)
        result = await asyncio.wait_for(collect(e, request), 1)
        assert result[-1].type == "error" and "пользователем" in result[-1].content
        assert len(r.targets) == 1
    asyncio.run(check())


def test_call_timeout():
    r,e = setup(["idle"])
    e.call_timeout = .01
    assert "время" in run(e)[-1].content and len(r.targets) == 1
