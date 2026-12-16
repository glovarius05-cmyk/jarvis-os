"""Explicit, single-owner, non-agent actions for a dictated row."""
from __future__ import annotations

import re

from fastapi import APIRouter, Depends, HTTPException, Response

from app.api.deps import get_container
from app.brain import calc_rows
from app.brain.voice_rows import (
    CALC_NAME, LABELS, CalcTarget, Confirmation, Draft, Row, SheetsTarget,
    claim, finish, issue_ticket, transaction, validate,
)
from app.container import AppContainer
from app.hub.permissions import ExecutionContext

router = APIRouter(prefix="/api/brain/rows", tags=["studio"])
MESSAGES = {
    "saved": "Записана одна строка.",
    "duplicate": "Эта строка уже записана. Повтора нет.",
    "failed": "Запись не выполнена. Черновик оставлен для проверки.",
    "uncertain": "Запись не подтверждена. Сверьте строки в таблице вручную. Автоповтора не будет.",
}


def _validate(container: AppContainer, draft: Draft):
    if isinstance(draft.target, SheetsTarget):
        # No OAuth refresh, table fetch, model call or provider request during preview.
        account = container.integrations.storage.get_account(draft.target.account_id)
        errors, values, destination = validate(draft, account)
        return errors, values, destination
    errors, values, destination = validate(draft)
    with transaction(container.paths.state_dir) as db:
        columns = calc_rows.schema(db)
        if columns and columns != draft.columns:
            errors["columns"] = "Порядок столбцов уже сохранён. Откройте форму заново."
    return errors, values, destination


@router.get("/calc-schema")
def get_schema(container: AppContainer = Depends(get_container)):
    with transaction(container.paths.state_dir) as db:
        return {"columns": calc_rows.schema(db)}


@router.get("/calc.ods")
def download(container: AppContainer = Depends(get_container)):
    state = container.paths.state_dir
    with transaction(state) as db:
        try:
            data = calc_rows.read_book(db, state)
        except calc_rows.CalcConflict:
            raise HTTPException(409, "Файл изменён вне Jarvis. Нужна ручная проверка.") from None
    if data is None:
        raise HTTPException(404, "Пока нет подтверждённых строк.")
    return Response(data, media_type=calc_rows.MIME, headers={
        "Content-Disposition": f'attachment; filename="{CALC_NAME}"',
        "Cache-Control": "private, no-store",
    })


@router.post("/preview")
def preview(draft: Draft, container: AppContainer = Depends(get_container)):
    errors, values, destination = _validate(container, draft)
    token = ""
    if not errors:
        token = issue_ticket(container.paths.state_dir, draft, destination)
        if not token:
            errors["target"] = "Этот черновик уже отправляли. Проверьте результат в таблице."
    return {"errors": errors, "values": [] if errors else values, "token": token, "destination": destination}


def _same_row(target: SheetsTarget, actual: object) -> int | None:
    if not isinstance(actual, str):
        return None
    tab, _, cells = actual.rpartition("!")
    quoted = target.a1().rsplit("!", 1)[0]
    if tab != quoted and (tab != target.sheet or tab.startswith("'") or tab.endswith("'")):
        return None
    match = re.fullmatch(r"\$?A\$?([1-9][0-9]{0,7}):\$?D\$?\1", cells)
    return int(match[1]) if match else None


async def _append_sheets(
    container: AppContainer, draft: Confirmation, values: Row, destination: str,
) -> tuple[str, str]:
    target = draft.target
    assert isinstance(target, SheetsTarget)
    service = container.integrations
    session_id = f"voice-row:{draft.draft_id}"
    settings = container.settings.load()
    brain = settings["active_brain"]
    cfg = settings.get("approval") or {}
    # Local preview is never a network read. The owner has now explicitly authorized
    # this exact target, header check and row via a single-use ticket.
    header_args = {"spreadsheet_id": target.spreadsheet_id, "range": target.a1()[:-3] + "A1:D1"}
    try:
        headers = await service.execute_action_structured(
            "sheets_get_values", header_args, account_id=target.account_id,
            run_mode="suggest", session_id=session_id, brain=brain, retry_reads=False,
        )
    except Exception:
        headers = None
    if not (headers and headers.status == "success" and isinstance(headers.result, dict)
            and headers.account_id == target.account_id
            and headers.result.get("spreadsheet_id") == target.spreadsheet_id
            and _same_row(target, headers.result.get("range")) == 1):
        return "failed", "Не удалось проверить лист и заголовки A1:D1. Записи не было."
    expected = [LABELS[field] for field in draft.columns]
    if headers.result.get("major_dimension") != "ROWS" or headers.result.get("values") != [expected]:
        return "failed", "Заголовки A1:D1 не совпадают с выбранными колонками. Записи не было."
    account = service.storage.get_account(target.account_id)
    if not account or validate(draft, account) != ({}, values, destination):
        return "failed", "Аккаунт или назначение изменились. Записи не было."
    parameters = {
        "spreadsheet_id": target.spreadsheet_id, "range": target.a1(),
        "values": [values], "value_input_option": "RAW",
    }
    approval_id = container.approvals.record_confirmed_sheet_row(
        session_id=session_id, brain=brain, account_id=account.id, account_identifier=account.account_identifier,
        args=parameters, timeout_s=float(cfg.get("timeout_s", 120.0)),
    )
    context = ExecutionContext.from_params(
        session_id=session_id, brain=brain, source="voice-row", run_mode="auto", operation_id=approval_id,
    )
    result = await service.executor.execute_structured(
        "sheets_append_values", parameters, account_id=target.account_id, run_mode="auto",
        session_id=session_id, brain=brain, approval_config=cfg, context=context, retry_reads=False,
    )
    if result.status == "denied":
        return "failed", "Запись отклонена. Проверьте разрешения и подтвердите новый черновик."
    if result.status == "success" and isinstance(result.result, dict):
        rows, cells = result.result.get("updated_rows"), result.result.get("updated_cells")
        row = _same_row(target, result.result.get("updated_range"))
        if (result.account_id == target.account_id and result.result.get("spreadsheet_id") == target.spreadsheet_id
                and type(rows) is int and rows == 1 and type(cells) is int and cells == len(values)
                and row is not None and row > 1):
            return "saved", f"Записана одна строка. Диапазон: {target.sheet}!A{row}:D{row}."
    return "uncertain", MESSAGES["uncertain"]


@router.post("/confirm")
async def confirm(draft: Confirmation, container: AppContainer = Depends(get_container)):
    state = container.paths.state_dir
    errors, values, destination = _validate(container, draft)
    status = "invalid" if errors or not draft.confirmed else claim(state, draft, destination)
    if status == "invalid":
        return {"status": "failed", "message": "Подтверждение устарело или поля изменились. Проверьте строку заново."}
    message = ""
    if status == "writing":
        # Neither a lost HTTP response nor a crash may silently repeat a write.
        try:
            if isinstance(draft.target, CalcTarget):
                with transaction(state) as db:
                    calc_rows.append(db, state, draft.columns, values)
                    finish(db, draft, "saved")
                status = "saved"
            else:
                status, message = await _append_sheets(container, draft, values, destination)
                with transaction(state) as db:
                    finish(db, draft, status)
        except calc_rows.CalcConflict:
            with transaction(state) as db:
                finish(db, draft, "failed")
            return {"status": "failed", "message": "Файл Calc или его столбцы изменились. Данные не перезаписаны."}
        except Exception:
            # Keep the durable reservation. Do not expose provider text, values, or secrets.
            status, message = "uncertain", ""
    return {"status": status, "message": message or MESSAGES[status]}
