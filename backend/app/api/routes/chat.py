"""Chat WebSocket and HTTP turn endpoints backed by ChatRuntime."""

from __future__ import annotations

import base64
import json
import os
from datetime import datetime, timezone
from pathlib import Path
import re
from urllib.parse import quote_plus
import uuid

import httpx
from fastapi import APIRouter, Depends, File, Form, HTTPException, Request, Response, UploadFile, WebSocket, WebSocketDisconnect
from pydantic import BaseModel, Field
from starlette.concurrency import run_in_threadpool
from app.ingest_office import office_available, office_kind, read_upload

from app.api.deps import get_container
from app.engines.base import sanitize_text
from app.container import AppContainer
from app.hub.public_web_context import public_web_context_enabled
from app.integrations import full_mcp_sheets_qa
from app.security.auth import SESSION_COOKIE_NAME, extract_request_session_token
from app.security.middleware import is_websocket_origin_allowed

router = APIRouter(tags=["chat"])

MAX_UPLOAD_SIZE = 50 * 1024 * 1024  # 50 MB
TEXT_EXTENSIONS = {
    ".txt", ".md", ".py", ".js", ".ts", ".tsx", ".jsx", ".json", ".csv",
    ".tsv", ".html", ".css", ".yaml", ".yml", ".xml", ".sh", ".bash",
    ".sql", ".log", ".env", ".toml", ".ini", ".conf", ".rs", ".go",
    ".java", ".c", ".cpp", ".h", ".hpp",
}
IMAGE_EXTENSIONS = {".png", ".jpg", ".jpeg", ".webp", ".gif", ".svg", ".bmp"}


class ConsensusPeerPayload(BaseModel):
    provider: str = Field(min_length=1, max_length=40, pattern=r"^[a-z0-9-]+$")
    model: str = Field(min_length=1, max_length=200, pattern=r"^[A-Za-z0-9][A-Za-z0-9_.:/@+\-]*$")


class SendChatPayload(BaseModel):
    session_id: str | None = None
    content: str = Field(..., min_length=1)
    provider: str = ""
    model: str = ""
    mode: str = Field(default="suggest", pattern="^(suggest|auto|full|consensus|debate|orchestrator)$")
    consensus_peer: ConsensusPeerPayload | None = None
    public_text_only: bool = Field(default=False, strict=True)


class UploadBase64Payload(BaseModel):
    filename: str = Field(..., min_length=1)
    content_base64: str = Field(..., min_length=1)
    content_type: str = ""
    brain: str | None = None


def _process_uploaded_file(
    container: AppContainer,
    filename: str,
    raw_bytes: bytes,
    content_type: str,
    brain: str | None = None,
) -> dict:
    if len(raw_bytes) > MAX_UPLOAD_SIZE:
        raise HTTPException(status_code=413, detail=f"File exceeds maximum allowed size of {MAX_UPLOAD_SIZE // (1024 * 1024)}MB")

    active_brain = brain or container.settings.load_public()["active_brain"]
    clean_filename = re.sub(r"[^\w\.\-\_ ]", "_", Path(filename).name).strip() or "file"
    ext = Path(clean_filename).suffix.lower()

    date_str = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    unique_prefix = uuid.uuid4().hex[:8]
    rel_path = f"uploads/{date_str}/{unique_prefix}_{clean_filename}"

    container.vaults.write_bytes(active_brain, rel_path, raw_bytes)

    is_image = content_type.startswith("image/") or ext in IMAGE_EXTENSIONS
    text_content: str | None = None
    processing_error: str | None = None
    kind = office_kind(ext, content_type, raw_bytes)
    if kind is not None and (not is_image or ext == '.pdf'):
        if office_available():
            text_content, processing_error = read_upload(*kind, raw_bytes)
        elif kind[0] == "plain":
            # Retain plain-text uploads on hosts where the optional Office worker is not installed.
            text_content = raw_bytes.decode("utf-8", errors="replace")[:100_000]
        else:
            processing_error = "office_not_configured"
    elif not is_image:
        processing_error = 'unsupported'
    is_text = bool(text_content)

    # Index in hybrid index if text/markdown
    if ext in {".md", ".txt", ".json", ".yaml", ".yml", ".py", ".js", ".ts", ".csv"}:
        try:
            container.hybrid_index.index_brain(container.vaults, active_brain)
        except Exception:  # noqa: BLE001
            pass

    return {
        "ok": True,
        "filename": clean_filename,
        "path": rel_path,
        "size": len(raw_bytes),
        "is_image": is_image,
        "is_text": is_text,
        "text_content": text_content,
        "processing_error": processing_error,
        "url": f"/api/brain/raw?path={quote_plus(rel_path)}",
    }


@router.get("/api/chat/active")
def active_turns(container: AppContainer = Depends(get_container)) -> dict:
    return {"active": container.chat_runtime.active_snapshot()}


@router.post("/api/chat/send")
async def send_chat(payload: SendChatPayload, container: AppContainer = Depends(get_container)) -> dict:
    sid = payload.session_id
    if not sid:
        brain = container.settings.load_public()["active_brain"]
        session = container.sessions.create_session(brain=brain, title="New chat", channel="web")
        sid = session.id

    try:
        job = container.chat_runtime.start_turn(
            session_id=sid,
            user_text=payload.content,
            provider=payload.provider,
            model=payload.model,
            run_mode=payload.mode,
            **({"public_text_only": True} if payload.public_text_only else {}),
            consensus_peer=(payload.consensus_peer.provider, payload.consensus_peer.model) if payload.consensus_peer else None,
        )
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except RuntimeError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc

    return {
        "ok": True,
        "session_id": job.session_id,
        "provider": job.provider,
        "model": job.model,
    }


@router.post("/api/chat/full-mcp/sheets-qa")
async def full_mcp_sheets_qa_read(
    request: Request, response: Response, container: AppContainer = Depends(get_container),
) -> dict:
    """Explicit, single-use QA route, independent of ordinary chat and private mode."""
    no_store = {"Cache-Control": "no-store"}
    if os.getenv("JARVIS_FULL_MCP_QA_ENABLED") != "1":
        raise HTTPException(status_code=404, detail="qa_disabled", headers=no_store)
    token = extract_request_session_token(request.headers, request.cookies)
    if not container.auth.validate_session(token):
        raise HTTPException(status_code=401, detail="Authentication required", headers=no_store)
    body = bytearray()
    async for chunk in request.stream():
        if len(body) + len(chunk) > 2048:
            raise HTTPException(status_code=413, detail="qa_request_too_large", headers=no_store)
        body.extend(chunk)
    try:
        data = json.loads(body)
    except (ValueError, RecursionError):
        data = None
    if (not isinstance(data, dict) or set(data) != {"confirm", "allow_paid_fallback"}
            or data["confirm"] is not True or type(data["allow_paid_fallback"]) is not bool):
        raise HTTPException(status_code=400, detail="qa_confirmation_required", headers=no_store)
    paid = data["allow_paid_fallback"]
    if paid and os.getenv("JARVIS_FULL_MCP_QA_PAID_FALLBACK") != "1":
        raise HTTPException(status_code=403, detail="qa_paid_fallback_disabled", headers=no_store)
    qa = full_mcp_sheets_qa
    try:
        target = qa.QATarget.read_env()
        qa.verify_target(target, container.integrations)
        config = container.settings.load()
        primary_key = str(config.get("openrouter_api_key") or "").strip()
        paid_key = str(config.get("deepseek_api_key") or "").strip() if paid else None
        if not primary_key or (paid and not paid_key):
            raise qa.QAPilotError("qa_model_not_configured")
        qa.claim_run(container.paths.state_dir, target.run_id)
        model = await qa.run_qa(
            target=target, integrations=container.integrations, usage=container.usage,
            primary_key=primary_key, paid_key=paid_key,
        )
    except qa.QAPilotError as exc:
        raise HTTPException(status_code=exc.status, detail=exc.code, headers=no_store) from None
    except TimeoutError:
        raise HTTPException(status_code=504, detail="qa_timeout", headers=no_store) from None
    except Exception:  # noqa: BLE001 - never echo outbound requests or provider error bodies
        raise HTTPException(status_code=503, detail="qa_unavailable", headers=no_store) from None
    response.headers.update(no_store)
    return {"ok": True, "model": model, "matched": True}


PRIVATE_CHAT_MODEL = "deepseek-r1:1.5b"
PRIVATE_CHAT_URL = "http://127.0.0.1:11434/api/chat"


@router.post("/api/chat/private")
async def private_chat(
    request: Request, response: Response, container: AppContainer = Depends(get_container),
) -> dict:
    """One isolated text turn. Never route through the shared chat/agent pipeline."""
    if os.getenv("JARVIS_PRIVATE_CHAT_ENABLED") != "1":
        raise HTTPException(status_code=503, detail="Локальный режим не включён.", headers={"Cache-Control": "no-store"})

    token = extract_request_session_token(request.headers, request.cookies)
    if not container.auth.validate_session(token):
        raise HTTPException(status_code=401, detail="Authentication required", headers={"Cache-Control": "no-store"})

    # Read at most 64 KiB and never echo the prompt in validation errors.
    raw = bytearray()
    async for chunk in request.stream():
        if len(raw) + len(chunk) > 65_536:
            raise HTTPException(status_code=413, detail="Слишком длинный запрос.", headers={"Cache-Control": "no-store"})
        raw.extend(chunk)

    try:
        data = json.loads(raw)
    except (ValueError, RecursionError):
        data = None
    text = data.get("content") if isinstance(data, dict) and set(data) == {"content"} else None
    if not isinstance(text, str) or not text.strip() or len(text) > 12_000:
        raise HTTPException(status_code=400, detail="Нужен только текст до 12 000 символов.", headers={"Cache-Control": "no-store"})
    try:
        payload = {
            "model": PRIVATE_CHAT_MODEL,
            "stream": False,
            "messages": [{"role": "user", "content": text}],
            "options": {"num_predict": 768},
        }
        async with httpx.AsyncClient(
            timeout=httpx.Timeout(75.0, connect=2.0), trust_env=False, follow_redirects=False,
        ) as client:
            result = await client.post(PRIVATE_CHAT_URL, json=payload)
            result.raise_for_status()
            reply = result.json()
        if not isinstance(reply, dict) or reply.get("done") is not True or reply.get("model") != PRIVATE_CHAT_MODEL:
            raise ValueError("unexpected local response")
        message = reply.get("message")
        answer = message.get("content") if isinstance(message, dict) and not message.get("tool_calls") else None
        if not isinstance(answer, str) or not answer.strip():
            raise ValueError("empty local answer")
        answer = sanitize_text(answer)
    except (httpx.HTTPError, ValueError):
        raise HTTPException(
            status_code=503, detail="Локальная модель не ответила. Запрос в облако не отправлен.",
            headers={"Cache-Control": "no-store"},
        ) from None
    response.headers["Cache-Control"] = "no-store"
    return {"model": PRIVATE_CHAT_MODEL, "answer": answer}


@router.post("/api/chat/stop/{session_id}")
def stop_chat(session_id: str, container: AppContainer = Depends(get_container)) -> dict:
    stopped = container.chat_runtime.stop_turn(session_id)
    return {"ok": True, "stopped": stopped}


@router.post("/api/chat/upload")
async def upload_chat_file(
    file: UploadFile = File(...),
    brain: str | None = Form(default=None),
    container: AppContainer = Depends(get_container),
) -> dict:
    buf = bytearray()
    while True:
        chunk = await file.read(1024 * 1024)
        if not chunk:
            break
        if len(buf) + len(chunk) > MAX_UPLOAD_SIZE:
            raise HTTPException(
                status_code=413,
                detail=f"File exceeds maximum allowed size of {MAX_UPLOAD_SIZE // (1024 * 1024)}MB",
            )
        buf.extend(chunk)
    filename = file.filename or "file"
    content_type = file.content_type or ""
    return await run_in_threadpool(_process_uploaded_file, container, filename, bytes(buf), content_type, brain=brain)


@router.post("/api/chat/upload-base64")
async def upload_chat_file_base64(
    payload: UploadBase64Payload,
    container: AppContainer = Depends(get_container),
) -> dict:
    try:
        b64 = payload.content_base64
        if "," in b64:
            b64 = b64.split(",", 1)[1]
        if len(b64) > 4 * ((MAX_UPLOAD_SIZE + 2) // 3):
            raise HTTPException(
                status_code=413,
                detail=f"File exceeds maximum allowed size of {MAX_UPLOAD_SIZE // (1024 * 1024)}MB",
            )
        raw_bytes = base64.b64decode(b64, validate=True)
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(status_code=400, detail="Invalid base64 payload") from exc
    return await run_in_threadpool(_process_uploaded_file, container, payload.filename, raw_bytes, payload.content_type, brain=payload.brain)


@router.websocket("/ws/chat")
async def ws_chat(websocket: WebSocket) -> None:
    container: AppContainer = websocket.app.state.container

    if not is_websocket_origin_allowed(websocket):
        await websocket.close(code=4403, reason="WebSocket origin rejected")
        return

    token = None
    if container.auth.login_required():
        token = extract_request_session_token(
            websocket.headers,
            websocket.cookies,
            websocket.query_params,
        )
        if not container.auth.validate_session(token):
            await websocket.close(code=4401, reason="Authentication required")
            return

    await websocket.accept()
    client_id = uuid.uuid4().hex

    async def _send(event: dict) -> None:
        await websocket.send_json(event)

    def _on_drop() -> None:
        try:
            websocket._send  # noqa: B018
        except Exception:  # noqa: BLE001
            pass

    container.chat_runtime.add_client(client_id, _send, on_drop=_on_drop)
    try:
        # Immediately resync browser with any turns still running on the server
        await websocket.send_json(
            {
                "type": "hello",
                "active_jobs": container.chat_runtime.active_snapshot(),
            }
        )

        while True:
            msg = await websocket.receive_json()
            if not isinstance(msg, dict):
                continue
            action = str(msg.get("type") or "")

            if action == "ping":
                await websocket.send_json({"type": "pong"})
            elif action == "stop":
                sid = str(msg.get("session_id") or "")
                container.chat_runtime.stop_turn(sid)
            elif action == "send":
                sid = str(msg.get("session_id") or "")
                content = str(msg.get("content") or "")
                provider = str(msg.get("provider") or "")
                model = str(msg.get("model") or "")
                mode = str(msg.get("mode") or "suggest")
                language = msg.get("language")
                language = language if language in ("ru", "en", "pl") else ""
                if not sid:
                    brain = container.settings.load_public()["active_brain"]
                    sid = container.sessions.create_session(brain=brain, title="New chat", channel="web").id
                try:
                    raw_peer = msg.get("consensus_peer")
                    peer = ConsensusPeerPayload.model_validate(raw_peer) if raw_peer is not None else None
                    # Identity comes from a validated owner cookie/token, never from send payloads.
                    public_web_owner = (
                        container.auth.validate_session(token)
                        if token
                        and websocket.cookies.get(SESSION_COOKIE_NAME) == token
                        and not websocket.headers.get("authorization")
                        and not websocket.query_params.get("token")
                        and (websocket.headers.get("origin") or "").startswith(("https://", "http://"))
                        and public_web_context_enabled()
                        else None
                    )
                    container.chat_runtime.start_turn(
                        session_id=sid,
                        user_text=content,
                        provider=provider,
                        model=model,
                        run_mode=mode,
                        **({"public_text_only": True} if msg.get("public_text_only") is True else {}),
                        **({"consensus_peer": (peer.provider, peer.model)} if peer else {}),
                        **({"language": language} if language else {}),
                        **({"public_web_owner": public_web_owner} if public_web_owner else {}),
                    )
                except Exception as exc:  # noqa: BLE001
                    await websocket.send_json(
                        {
                            "type": "error",
                            "session_id": sid,
                            "content": str(exc),
                        }
                    )
    except WebSocketDisconnect:
        pass
    finally:
        # Removing subscriber NEVER cancels running server-side turns
        container.chat_runtime.remove_client(client_id)
