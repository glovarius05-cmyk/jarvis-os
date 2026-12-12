"""Bounded, proposal-only orchestration. No model in this mode has tools."""
from __future__ import annotations

import asyncio
import json
import logging
import re
from contextlib import aclosing

from app.engines.base import EngineEvent, EngineRequest
from app.engines.data_boundary import valid_public_text

_PLAN = """You are a coordinator, never write code. Plan 3-6 narrow steps, using cheap workers
by default. Classify each step independently. Set strong_step to the 1-based position of
the single hardest non-routine step, or 0 if none needs a strong model. Choosing a strong
step does not change the other steps' difficulty or risk labels. If unsure mark routine.
Label money, data, server and security impact. Output JSON only:
{"strong_step":0, "steps":[{"goal":"...", "files":["relative/path"],
"verify":"concrete check to run", "level":"routine|architecture|logic|math",
"risk":"none|money|data|server|security"}]}. Use [] if no files. Answer in the user's language."""
_WORK = """You are a proposal-only worker. Never claim to have read or changed files or run
checks. Work only on the given step and permitted files. Produce a useful draft, text or
patch proposal, not operational actions. If more input is needed, report blocked. Use
the user's language and output JSON only: {"status":"ready|blocked","proposal":"..."}."""
_REVIEW = """You are a coordinator, never write code. Independently review the proposal for
expensive errors concerning money, data, server or security. No tools, no real verification.
Return JSON only: {"status":"ready|blocked","proposal":"brief assessment in user's language"}."""
_PRIMARY = ("deepseek", "deepseek-v4-pro")
_WORKER = ("gemini-api", "gemini-3.5-flash-lite")
_LEVELS = ("routine", "architecture", "logic", "math")
_RISKS = ("none", "money", "data", "server", "security")
_STATUSES = ("ready", "blocked")

_LOG = logging.getLogger(__name__)
_GEMINI_ERRORS = {
    "api_http": "ошибка Gemini API",
    "api_stream": "ошибка Gemini API внутри потока",
    "max_tokens": "Gemini не завершил ответ: достигнут лимит вывода (MAX_TOKENS)",
    "incomplete": "Gemini не завершил ответ: нет подтверждения завершения",
    "empty": "Gemini завершил генерацию, но вернул пустой ответ",
    "blocked": "Gemini заблокировал запрос или ответ",
    "unexpected_tools": "Gemini запросил недопустимый вызов инструмента",
    "invalid_stream": "Gemini вернул некорректный поток данных",
    "transport": "сбой соединения с Gemini API",
    "timeout": "истекло время ожидания Gemini API",
    "not_configured": "доступ к Gemini API не настроен",
    "unknown": "вызов Gemini не удался: точная причина недоступна",
}


def _object_schema(**properties):
    return {"type": "object", "properties": properties, "required": list(properties)}


def _string_schema(*values):
    return {"type": "string", **({"enum": list(values)} if values else {})}


_PLAN_SCHEMA = _object_schema(strong_step={"type": "integer", "minimum": 0, "maximum": 6}, steps={
    "type": "array", "minItems": 3, "maxItems": 6,
    "items": _object_schema(
        goal=_string_schema(),
        files={"type": "array", "items": _string_schema(), "maxItems": 3},
        verify=_string_schema(), level=_string_schema(*_LEVELS), risk=_string_schema(*_RISKS),
    ),
})
_REPORT_SCHEMA = _object_schema(status=_string_schema(*_STATUSES), proposal=_string_schema())


class Invalid(ValueError):
    pass


class Stop(RuntimeError):
    pass


def _gemini_stop(stage: str, code: str, http_status: int | None = None) -> Stop:
    # Only application-owned categories and a bounded HTTP status may reach the log/UI.
    code = code if code in _GEMINI_ERRORS else "unknown"
    status = http_status if code == "api_http" and type(http_status) is int and 100 <= http_status <= 599 else None
    _LOG.warning("Orchestrator Gemini: stage=%s code=%s http_status=%s", stage, code, status)
    suffix = f" (HTTP {status})" if status is not None else ""
    return Stop(f"{stage}: {_GEMINI_ERRORS[code]}{suffix}.")


def _string(s, limit):
    if not isinstance(s, str) or not s.strip() or len(s) > limit:
        raise Invalid("Некорректное текстовое поле.")
    return s.strip()


def _plan(obj):
    steps = obj.get("steps")
    if not isinstance(steps, list) or not 3 <= len(steps) <= 6:
        raise Invalid("В плане должно быть 3–6 шагов.")
    clean = []
    for s in steps:
        if not isinstance(s, dict):
            raise Invalid("Некорректный шаг.")
        files = s.get("files")
        if not isinstance(files, list) or len(files) > 3:
            raise Invalid("На шаг разрешено до трёх файлов.")
        for f in files:
            if not isinstance(f, str) or len(f) > 220 or not re.fullmatch(r"[\w.-]+(?:/[\w.-]+)*", f) or any(
                x in (".", "..") or x.startswith(".") for x in f.split("/")
            ):
                raise Invalid("Недопустимый относительный путь.")
        if s.get("level") not in _LEVELS or s.get("risk") not in _RISKS:
            raise Invalid("Не указан уровень сложности или риска.")
        clean.append(dict(goal=_string(s.get("goal"), 400), files=files, verify=_string(s.get("verify"), 400),
                          level=s["level"], risk=s["risk"]))
    strong_step = obj.get("strong_step")
    if (type(strong_step) is not int or not 0 <= strong_step <= len(clean)
            or (strong_step and clean[strong_step - 1]["level"] == "routine")):
        # Unusable routing metadata must neither reject a valid plan nor authorize a paid call.
        strong_step = None
    return clean, strong_step


def _report(obj):
    if obj.get("status") not in _STATUSES:
        raise Invalid("Не указан итог исполнителя.")
    return obj["status"], _string(obj.get("proposal"), 4500)


class OrchestratorEngine:
    call_timeout = 50
    run_timeout = 240
    def __init__(self, *, router, primary_provider, primary_model, worker_provider, worker_model):
        self.router = router
        self.primary = primary_provider, primary_model
        self.worker = worker_provider, worker_model
        if self.primary != _PRIMARY or self.worker != _WORKER:
            raise ValueError("Оркестратор требует Gemini Flash-Lite и прямой DeepSeek V4 Pro.")

    async def _call(self, target, request, role, prompt, payload, deadline):
        remaining = deadline - asyncio.get_running_loop().time()
        if remaining <= 0:
            raise Stop("Истекло время работы оркестратора.")
        p, m = target
        stage = "Планирование" if role == "plan" else (
            "Проверка предложения" if role.startswith("review") else "Подготовка предложения"
        )
        engine = self.router.build_engine(p, brain=request.brain, model=m, run_mode="full", allow_fallback=False)
        req = EngineRequest(session_id=request.session_id + ":" + role, brain=request.brain,
                            provider=p, model=m, system_prompt=prompt,
                            messages=[{"role":"user","content":json.dumps(payload, ensure_ascii=False)}],
                            max_tool_rounds=1, cancel_event=request.cancel_event,
                            response_json_schema=_PLAN_SCHEMA if role == "plan" else _REPORT_SCHEMA)

        async def collect():
            parts, size, result = [], 0, None
            async with aclosing(engine.stream(req)) as events:
                async for ev in events:
                    if ev.type in ("tool_call", "tool_result"):
                        raise Stop("Инструменты не разрешены.")
                    if ev.type == "error":
                        # Never re-route provider, auth, budget or transport errors.
                        if p == "gemini-api":
                            raise _gemini_stop(stage, ev.error_code, ev.http_status)
                        raise Stop(f"{stage}: модель {m} не вернула завершённый ответ.")
                    if ev.type == "text":
                        size += len(ev.content)
                        if size > 12000:
                            raise Invalid("Ответ превысил лимит.")
                        parts.append(ev.content)
                    elif ev.type == "final":
                        if len(ev.content) > 12000:
                            raise Invalid("Ответ превысил лимит.")
                        result = ev.content or "".join(parts)
            if result is None:
                if p == "gemini-api":
                    raise _gemini_stop(stage, "incomplete")
                raise Invalid("Нет завершённого ответа.")
            try:
                obj = json.loads(result)
            except (ValueError, RecursionError):
                if p == "gemini-api":
                    _LOG.warning("Orchestrator Gemini: stage=%s code=invalid_json", stage)
                raise Invalid(f"{stage}: ответ модели не соответствует формату JSON.") from None
            if not isinstance(obj, dict):
                raise Invalid("Ожидался объект JSON.")
            return obj

        if request.cancel_event and request.cancel_event.is_set():
            raise Stop("Остановлено пользователем.")
        work = asyncio.create_task(collect())
        cancel = asyncio.create_task(request.cancel_event.wait()) if request.cancel_event else None
        tasks = [work, cancel] if cancel else [work]
        try:
            done, _ = await asyncio.wait(tasks, timeout=min(self.call_timeout, remaining), return_when=asyncio.FIRST_COMPLETED)
            if cancel and cancel in done:
                raise Stop("Остановлено пользователем.")
            if work not in done:
                if p == "gemini-api":
                    raise _gemini_stop(stage, "timeout")
                raise Stop("Истекло время ожидания модели.")
            return work.result()
        finally:
            for task in tasks:
                task.cancel()
            await asyncio.gather(*tasks, return_exceptions=True)

    async def stream(self, request):
        text = request.public_chat_text
        if not valid_public_text(text) or len(text) > 12000:
            yield EngineEvent(type="error", provider="orchestrator", content="Нужен текущий текст без вложений, до 12000 знаков.")
            return
        output = []
        try:
            deadline = asyncio.get_running_loop().time() + self.run_timeout
            yield EngineEvent(type="status", provider="orchestrator", content="Планирование: " + self.worker[1])
            steps, strong_step = _plan(await self._call(self.worker, request, "plan", _PLAN, {"task":text}, deadline))
            heading = "План (только предложения, без исполнения):" + "".join(
                f"\n{i+1}. {s['goal']}. Файлы: {', '.join(s['files']) or 'нет'}. Проверка: {s['verify']}"
                for i, s in enumerate(steps)
            )
            yield EngineEvent(type="text", content=heading, provider="orchestrator")
            strong_used = False
            for i, s in enumerate(steps):
                feedback = ""
                for attempt in range(2):
                    use_strong = not strong_used and (strong_step == i + 1 or (attempt == 1 and strong_step == 0))
                    target = self.primary if use_strong else self.worker
                    strong_used |= use_strong
                    yield EngineEvent(type="status", provider="orchestrator", content=f"Шаг {i+1}/{len(steps)}: {s['goal']} · {target[1]}")
                    payload = {"task":text, "step":s, "previous_step_proposals":output, "feedback":feedback}
                    try:
                        status, detail = _report(await self._call(target, request, f"step{i+1}-{attempt+1}", _WORK, payload, deadline))
                        if status != "ready":
                            raise Invalid(detail)
                        review = ""
                        if s["risk"] != "none":
                            status, review = _report(await self._call(self.worker, request, f"review{i+1}-{attempt+1}",
                                                                      _REVIEW, {"task":text,"step":s,"proposal":detail}, deadline))
                            if status != "ready":
                                raise Invalid(review)
                        break
                    except Invalid as exc:
                        feedback = str(exc)
                        if attempt:
                            raise Stop(f"Шаг {i+1}: две неудачи подряд. Причина: {feedback}") from None
                output.append(f"{i+1}. {s['goal']} ({target[1]})\nРазрешённые файлы: {', '.join(s['files']) or 'нет'}. "
                              f"Изменено: ничего.\nПредложение: {detail}\nПроверка (не запускалась): {s['verify']}"
                              + (f"\nОценка риска моделью: {review}" if review else ""))
                yield EngineEvent(type="text", content="\n\n" + output[-1], provider="orchestrator")
        except (Stop, Invalid) as exc:
            yield EngineEvent(type="error", provider="orchestrator", content=str(exc))
            return
        except Exception:
            yield EngineEvent(type="error", provider="orchestrator", content="Оркестратор остановлен: модель или её настройки недоступны.")
            return
        footer = "\n\nПредложения готовы. Файлы не изменялись, команды не выполнялись."
        yield EngineEvent(type="text", content=footer, provider="orchestrator")
        report = heading + "".join("\n\n" + item for item in output) + footer
        yield EngineEvent(type="final", content=report, provider="orchestrator")
