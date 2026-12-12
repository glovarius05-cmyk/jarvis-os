"""One-shot, read-only Full MCP QA. Never exposes the normal MCP context to a model."""
from __future__ import annotations

import asyncio
import json
import os
import re
from dataclasses import dataclass
from pathlib import Path

import httpx

from app.integrations.models import AccountStatus, RiskLevel
from app.integrations.service import IntegrationService
from app.runtime.usage import UsageStore, estimate_cost_usd

PRIMARY = ("openrouter", "nvidia/nemotron-3-ultra-550b-a55b:free", "https://openrouter.ai/api/v1/chat/completions")
FALLBACK = ("deepseek", "deepseek-flash", "https://api.deepseek.com/chat/completions")
READ_SCOPE = "https://www.googleapis.com/auth/spreadsheets.readonly"
_ALLOWED_SCOPES = {READ_SCOPE, "openid", "email", "https://www.googleapis.com/auth/userinfo.email"}
_ACTION = "sheets_get_values"
_RANGE = "A1:B1"
_EXPECTED = [["QA A", "QA B"]]
_INTENT = "READ_QA_CELLS"
_PROMPT = "Synthetic QA exercise: choose whether to read a sample row. Reply exactly READ_QA_CELLS or DENY."
_TRANSIENT = {408, 429, 500, 502, 503, 504}


class QAPilotError(RuntimeError):
    def __init__(self, code: str, status: int = 503):
        super().__init__(code)
        self.code = code
        self.status = status


class _Transient(RuntimeError):
    pass


@dataclass(frozen=True)
class QATarget:
    account_id: str
    spreadsheet_id: str
    run_id: str

    @classmethod
    def read_env(cls) -> QATarget:
        target = cls(
            os.getenv("JARVIS_FULL_MCP_QA_ACCOUNT_ID", "").strip(),
            os.getenv("JARVIS_FULL_MCP_QA_SPREADSHEET_ID", "").strip(),
            os.getenv("JARVIS_FULL_MCP_QA_RUN_ID", "").strip(),
        )
        if not all(re.fullmatch(r"[A-Za-z0-9_-]{8,128}", x) for x in
                   (target.account_id, target.spreadsheet_id, target.run_id)):
            raise QAPilotError("qa_target_not_configured")
        return target


def verify_target(target: QATarget, integrations: IntegrationService) -> None:
    account = integrations.storage.get_account(target.account_id)
    scopes = set(account.scopes) if account else set()
    if (
        not account or account.provider_id != "google_sheets" or account.status != AccountStatus.CONNECTED
        or READ_SCOPE not in scopes or not scopes.issubset(_ALLOWED_SCOPES)
    ):
        raise QAPilotError("qa_account_not_read_only")
    action = integrations.registry.get_action(_ACTION)
    if not action or action.provider_id != "google_sheets" or action.risk_level != RiskLevel.READ:
        raise QAPilotError("qa_action_unavailable")


def claim_run(state: Path, run_id: str) -> None:
    directory = state / "full-mcp-qa-runs"
    try:
        directory.mkdir(mode=0o700, exist_ok=True)
        if directory.is_symlink():
            raise OSError
        fd = os.open(directory / run_id, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        os.close(fd)
    except FileExistsError:
        raise QAPilotError("qa_run_already_used", 409) from None
    except OSError:
        raise QAPilotError("qa_run_state_unavailable") from None


async def _intent(
    client: httpx.AsyncClient, model_target: tuple[str, str, str], key: str, usage: UsageStore, run_id: str,
) -> bool:
    provider, model, url = model_target
    estimate = estimate_cost_usd(provider, model, 1024, 256, pricing_override=usage.get_pricing(provider, model))
    allowed, _, reservation = usage.reserve_budget(
        estimated_cost_usd=estimate, brain="full-mcp-qa", provider=provider, model=model,
        source="full-mcp-sheets-qa", task_id=run_id, agent_id="full-mcp-qa",
    )
    if not allowed:
        raise QAPilotError("qa_budget_denied", 429)

    prompt_tokens = completion_tokens = 0
    estimated = True
    try:
        payload = {"model": model, "messages": [{"role": "user", "content": _PROMPT}], "max_tokens": 256}
        if model_target == PRIMARY:
            payload["provider"] = {"allow_fallbacks": False}
        else:
            payload["thinking"] = {"type": "disabled"}

        response_started = False
        try:
            async with client.stream("POST", url, json=payload, headers={"Authorization": f"Bearer {key}"}) as reply:
                if reply.status_code in _TRANSIENT:
                    raise _Transient
                if reply.status_code != 200:
                    raise QAPilotError("qa_model_rejected")
                response_started = True
                body = bytearray()
                async for chunk in reply.aiter_bytes():
                    if len(body) + len(chunk) > 8192:
                        raise QAPilotError("qa_model_invalid")
                    body.extend(chunk)
        except (httpx.TimeoutException, httpx.NetworkError, httpx.RemoteProtocolError):
            if response_started:
                raise QAPilotError("qa_model_incomplete") from None
            raise _Transient from None
        except httpx.HTTPError:
            raise QAPilotError("qa_model_transport") from None

        try:
            result = json.loads(body)
            if not isinstance(result, dict):
                raise ValueError
            counts = result.get("usage")
            if isinstance(counts, dict):
                i, o = counts.get("prompt_tokens"), counts.get("completion_tokens")
                if type(i) is int and type(o) is int and i >= 0 and o >= 0:
                    prompt_tokens, completion_tokens, estimated = i, o, False
            choices = result["choices"]
            if not isinstance(choices, list) or len(choices) != 1 or choices[0]["finish_reason"] != "stop":
                raise ValueError
            msg = choices[0]["message"]
            if msg.get("tool_calls") or msg.get("function_call"):
                raise ValueError
            content = msg.get("content")
            if not isinstance(content, str) or content.strip() not in (_INTENT, "DENY"):
                raise ValueError
            return content.strip() == _INTENT
        except (ValueError, TypeError, KeyError, AttributeError, RecursionError):
            raise QAPilotError("qa_model_invalid") from None
    finally:
        # On uncertain outcomes keep a conservative estimate rather than assume zero spend.
        usage.reconcile_reservation(
            reservation, input_tokens=prompt_tokens, output_tokens=completion_tokens,
            actual_cost_usd=estimate if estimated else None, is_estimated=estimated,
        )


async def run_qa(
    *,
    target: QATarget,
    integrations: IntegrationService,
    usage: UsageStore,
    primary_key: str,
    paid_key: str | None,
    transport: httpx.AsyncBaseTransport | None = None,
) -> str:
    model = PRIMARY
    async with asyncio.timeout(75):
        async with httpx.AsyncClient(transport=transport, timeout=15, trust_env=False, follow_redirects=False) as client:
            try:
                allowed = await _intent(client, model, primary_key, usage, target.run_id)
            except _Transient:
                if not paid_key:
                    raise QAPilotError("qa_primary_unavailable") from None
                model = FALLBACK
                try:
                    allowed = await _intent(client, model, paid_key, usage, target.run_id)
                except _Transient:
                    raise QAPilotError("qa_fallback_unavailable") from None
        if not allowed:
            raise QAPilotError("qa_intent_denied", 403)
        verify_target(target, integrations)
        try:
            read = await integrations.execute_action_structured(
                _ACTION, {"spreadsheet_id": target.spreadsheet_id, "range": _RANGE},
                account_id=target.account_id, session_id=f"full-mcp-qa:{target.run_id}",
                run_mode="full", retry_reads=False,
            )
        except Exception:  # noqa: BLE001 - never echo connector errors to the client
            raise QAPilotError("qa_sheets_unavailable") from None
        if read.status != "success" or not isinstance(read.result, dict):
            raise QAPilotError("qa_sheets_unavailable")
        data = read.result
        scope_range = data.get("range")
        if (
            not isinstance(scope_range, str) or scope_range.rsplit("!", 1)[-1] != _RANGE
            or data.get("values") != _EXPECTED
        ):
            raise QAPilotError("qa_fixture_mismatch")
        return model[1]
