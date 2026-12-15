"""Explicit, single-owner, non-agent actions for a dictated row."""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Response

from app.api.deps import get_container
from app.brain import calc_rows
from app.brain.voice_rows import (
    CALC_NAME, CalcTarget, Confirmation, Draft, Row, SheetsTarget,
    claim, finish, issue_ticket, transaction, validate,
)
from app.container import AppContainer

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
        approval = container.settings.load_public().get("approval") or {}
        if approval.get("require_for_write_tools") or approval.get("require_for_full_tools"):
            errors["target"] = "Для Google Sheets включено отдельное согласование записей. Эта форма его не поддерживает."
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


async def _append_sheets(container: AppContainer, target: SheetsTarget, values: Row, draft_id: str) -> str:
    result = await container.integrations.execute_action_structured(
        "sheets_append_values",
        {"spreadsheet_id": target.spreadsheet_id, "range": target.a1(),
         "values": [values], "value_input_option": "RAW"},
        account_id=target.account_id, run_mode="auto", session_id=f"voice-row:{draft_id}", retry_reads=False,
    )
    if result.status == "denied":
        return "failed"
    if result.status == "success" and isinstance(result.result, dict):
        rows, cells = result.result.get("updated_rows"), result.result.get("updated_cells")
        if type(rows) is int and rows == 1 and type(cells) is int and cells == len(values):
            return "saved"
    return "uncertain"


@router.post("/confirm")
async def confirm(draft: Confirmation, container: AppContainer = Depends(get_container)):
    state = container.paths.state_dir
    errors, values, destination = _validate(container, draft)
    status = "invalid" if errors or not draft.confirmed else claim(state, draft, destination)
    if status == "invalid":
        return {"status": "failed", "message": "Подтверждение устарело или поля изменились. Проверьте строку заново."}
    if status == "writing":
        # Neither a lost HTTP response nor a crash may silently repeat a write.
        try:
            if isinstance(draft.target, CalcTarget):
                with transaction(state) as db:
                    calc_rows.append(db, state, draft.columns, values)
                    finish(db, draft, "saved")
                status = "saved"
            else:
                status = await _append_sheets(container, draft.target, values, str(draft.draft_id))
                with transaction(state) as db:
                    finish(db, draft, status)
        except calc_rows.CalcConflict:
            with transaction(state) as db:
                finish(db, draft, "failed")
            return {"status": "failed", "message": "Файл Calc или его столбцы изменились. Данные не перезаписаны."}
        except Exception:
            # Keep the durable reservation. Do not expose provider text, values, or secrets.
            status = "uncertain"
    return {"status": status, "message": MESSAGES[status]}
