"""Personal workbench: explicit owner requests, no models, tools or network writers."""
from __future__ import annotations

import sqlite3
from contextlib import contextmanager

from fastapi import APIRouter, Depends, HTTPException, Response

from app.api.deps import get_container
from app.api.personal_private import PrivateRoute
from app.brain import personal_documents, personal_finance, personal_receipts
from app.container import AppContainer


class _FinanceRoute(PrivateRoute):
    def body_limit(self) -> int:
        if self.path.endswith("/receipt/draft"):
            return personal_receipts.MAX_BASE64 + 4096
        return super().body_limit()


@contextmanager
def _local_errors():
    try:
        yield
    except personal_documents.InvalidImage:
        raise HTTPException(422, "Нужно фото PNG или JPEG до 8 МБ и 24 мегапикселей.") from None
    except personal_documents.LocalDocumentsUnavailable:
        raise HTTPException(503, "Локальная обработка недоступна. Проверь установку компонентов распознавания на сервере. Данные не отправлены.") from None
    except personal_receipts.Expired:
        raise HTTPException(409, "Срок проверки истёк. Сверьте журнал и загрузите чек заново.") from None
    except (OSError, sqlite3.Error):
        raise HTTPException(503, "Не удалось проверить журнал. Сверьте запись перед повтором.") from None


router = APIRouter(prefix="/api/personal", tags=["studio"], route_class=_FinanceRoute)


@router.post("/estimate/draft")
def estimate(body: personal_finance.Measurement | personal_finance.Estimate):
    try:
        return personal_finance.calculate(body)
    except ValueError:
        raise HTTPException(422, "Сократите замер до 50 позиций, не более 500 знаков каждая.") from None


@router.post("/estimate/pdf")
def estimate_pdf(body: personal_finance.Estimate):
    # Only editable fields come back; recompute all totals rather than trusting the client.
    quote = personal_finance.calculate(body)
    if quote["issues"]:
        raise HTTPException(422, quote["issues"][0])
    with _local_errors():
        return Response(personal_documents.render(quote), media_type="application/pdf",
                        headers={"Content-Disposition": 'attachment; filename="estimate.pdf"'})


@router.post("/receipt/draft")
def receipt(body: personal_receipts.ReceiptImage, container: AppContainer = Depends(get_container)):
    with _local_errors():
        return personal_receipts.preview(container.paths.state_dir, body)


@router.post("/receipt/confirm")
def confirm(body: personal_receipts.Confirmation, container: AppContainer = Depends(get_container)):
    try:
        with _local_errors():
            return personal_receipts.confirm(container.paths.state_dir, body)
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from None


@router.get("/receipt/expenses")
def expenses(container: AppContainer = Depends(get_container)):
    with _local_errors():
        return {"items": personal_receipts.recent(container.paths.state_dir)}
