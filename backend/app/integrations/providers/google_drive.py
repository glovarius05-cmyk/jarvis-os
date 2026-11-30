"""First-party Google Drive Integration Provider using official Google Drive API v3."""

from __future__ import annotations

from typing import Any

import httpx

from app.integrations.models import (
    ActionDef,
    AuthType,
    ConnectedAccount,
    ProviderMeta,
    RiskLevel,
)
from app.integrations.oauth import OAuthClientConfig
from app.integrations.policy import sanitize_untrusted_content
from app.integrations.providers.base import BaseProvider
from app.integrations.providers.google_base import build_google_oauth_config

DRIVE_API_BASE = "https://www.googleapis.com/drive/v3"

DRIVE_SCOPES = [
    "https://www.googleapis.com/auth/drive.readonly",
    "https://www.googleapis.com/auth/drive.file",
    "https://www.googleapis.com/auth/userinfo.email",
]

DEFAULT_DRIVE_SCOPES = [
    "https://www.googleapis.com/auth/drive.readonly",
    "https://www.googleapis.com/auth/drive.file",
    "https://www.googleapis.com/auth/userinfo.email",
]

MAX_EXPORT_CHARS = 30000


class GoogleDriveProvider(BaseProvider):
    """Native Google Drive integration provider."""

    @property
    def meta(self) -> ProviderMeta:
        return ProviderMeta(
            id="google_drive",
            name="Google Drive",
            description="Поиск файлов, чтение документов Google Docs, таблиц и организация папок на Google Диске.",
            category="storage",
            auth_type=AuthType.OAUTH2,
            supported_scopes=DRIVE_SCOPES,
            default_scopes=DEFAULT_DRIVE_SCOPES,
            icon="HardDrive",
            docs_url="https://developers.google.com/drive/api",
        )

    def list_actions(self) -> list[ActionDef]:
        return [
            ActionDef(
                id="drive_list_files",
                provider_id="google_drive",
                name="Список файлов Google Диска",
                description="Получить список последних файлов и папок с метаданными.",
                parameters={
                    "type": "object",
                    "properties": {
                        "page_size": {"type": "integer", "description": "Количество файлов", "default": 20},
                        "query": {"type": "string", "description": "Поисковый фильтр Google Drive Q (например: 'trashed = false')"},
                    },
                },
                risk_level=RiskLevel.READ,
                tags=["drive", "list", "read"],
            ),
            ActionDef(
                id="drive_search_files",
                provider_id="google_drive",
                name="Поиск файлов по названию",
                description="Найти файлы по ключевым словам в названии или содержимом.",
                parameters={
                    "type": "object",
                    "properties": {
                        "query": {"type": "string", "description": "Название или фрагмент названия файла"},
                        "mime_type": {"type": "string", "description": "Тип файла: 'document', 'spreadsheet', 'folder', 'pdf'"},
                        "max_results": {"type": "integer", "default": 10},
                    },
                    "required": ["query"],
                },
                risk_level=RiskLevel.READ,
                tags=["drive", "search", "read"],
            ),
            ActionDef(
                id="drive_get_file_metadata",
                provider_id="google_drive",
                name="Метаданные файла",
                description="Получить размер, дату изменения, владельцев и прямую ссылку на файл.",
                parameters={
                    "type": "object",
                    "properties": {
                        "file_id": {"type": "string", "description": "ID файла на Google Диске"},
                    },
                    "required": ["file_id"],
                },
                risk_level=RiskLevel.READ,
                tags=["drive", "metadata", "read"],
            ),
            ActionDef(
                id="drive_read_supported_document",
                provider_id="google_drive",
                name="Прочитать текстовый документ",
                description="Прочитать текстовое содержимое Google Документа (Docs), текстового файла или таблицы с защитой от бинарных данных.",
                parameters={
                    "type": "object",
                    "properties": {
                        "file_id": {"type": "string", "description": "ID документа на Диске"},
                    },
                    "required": ["file_id"],
                },
                risk_level=RiskLevel.READ,
                tags=["drive", "document", "read"],
            ),
            ActionDef(
                id="drive_create_folder",
                provider_id="google_drive",
                name="Создать папку на Диске",
                description="Создать новую директорию для документов на Google Диске.",
                parameters={
                    "type": "object",
                    "properties": {
                        "name": {"type": "string", "description": "Название новой папки"},
                        "parent_folder_id": {"type": "string", "description": "ID родительской папки (необязательно)"},
                    },
                    "required": ["name"],
                },
                risk_level=RiskLevel.WRITE,
                tags=["drive", "folder", "write"],
            ),
        ]

    def get_oauth_config(self, settings: dict[str, Any]) -> OAuthClientConfig:
        return build_google_oauth_config("google_drive", settings)

    async def test_connection(
        self,
        account: ConnectedAccount,
        credentials: dict[str, Any],
    ) -> tuple[bool, str, dict[str, Any]]:
        access_token = credentials.get("access_token", "")
        if not access_token:
            return False, "Access token отсутствует.", {}

        headers = {"Authorization": f"Bearer {access_token}", "Accept": "application/json"}
        try:
            async with httpx.AsyncClient(timeout=10.0, transport=self._http_transport) as client:
                res = await client.get(f"{DRIVE_API_BASE}/about?fields=user,storageQuota", headers=headers)
                if res.status_code == 200:
                    data = res.json()
                    user = data.get("user", {})
                    email_addr = user.get("emailAddress", account.account_identifier)
                    quota = data.get("storageQuota", {})
                    meta = {
                        "email": email_addr,
                        "display_name": user.get("displayName", ""),
                        "limit_bytes": quota.get("limit"),
                        "usage_bytes": quota.get("usage"),
                    }
                    return True, f"Google Диск подключен ({email_addr})", meta
                if res.status_code in (401, 403):
                    return False, f"Ошибка авторизации Google ({res.status_code}): токен недействителен.", {}
                return False, f"Google API вернул HTTP {res.status_code}: {res.text[:200]}", {}
        except Exception as exc:
            return False, f"Ошибка соединения с Google Диском: {exc}", {}

    async def execute_action(
        self,
        action_id: str,
        args: dict[str, Any],
        account: ConnectedAccount,
        credentials: dict[str, Any],
    ) -> Any:
        access_token = credentials.get("access_token", "")
        headers = {"Authorization": f"Bearer {access_token}", "Accept": "application/json"}

        async with httpx.AsyncClient(timeout=20.0, transport=self._http_transport) as client:
            if action_id == "drive_list_files":
                page_size = min(max(1, int(args.get("page_size") or 20)), 100)
                q_filter = str(args.get("query") or "trashed = false").strip()
                params = {
                    "pageSize": page_size,
                    "q": q_filter,
                    "fields": "files(id, name, mimeType, modifiedTime, size, webViewLink)",
                }
                res = await client.get(f"{DRIVE_API_BASE}/files", headers=headers, params=params)
                self._check_response(res, "drive_list_files")
                data = res.json()
                return {"total": len(data.get("files", [])), "files": data.get("files", [])}

            elif action_id == "drive_search_files":
                query_str = str(args.get("query") or "").strip().replace("'", "\\'")
                mime_type = str(args.get("mime_type") or "").strip().lower()
                max_results = min(max(1, int(args.get("max_results") or 10)), 50)

                q_parts = [f"name contains '{query_str}'", "trashed = false"]
                if mime_type == "document":
                    q_parts.append("mimeType = 'application/vnd.google-apps.document'")
                elif mime_type == "spreadsheet":
                    q_parts.append("mimeType = 'application/vnd.google-apps.spreadsheet'")
                elif mime_type == "folder":
                    q_parts.append("mimeType = 'application/vnd.google-apps.folder'")
                elif mime_type == "pdf":
                    q_parts.append("mimeType = 'application/pdf'")

                params = {
                    "pageSize": max_results,
                    "q": " and ".join(q_parts),
                    "fields": "files(id, name, mimeType, modifiedTime, size, webViewLink)",
                }
                res = await client.get(f"{DRIVE_API_BASE}/files", headers=headers, params=params)
                self._check_response(res, "drive_search_files")
                data = res.json()
                return {"query": args.get("query"), "total": len(data.get("files", [])), "files": data.get("files", [])}

            elif action_id == "drive_get_file_metadata":
                fid = str(args.get("file_id") or "").strip()
                if not fid:
                    raise ValueError("'file_id' обязателен для получения метаданных.")
                fields = "id, name, mimeType, description, modifiedTime, createdTime, size, owners, webViewLink, shared"
                res = await client.get(f"{DRIVE_API_BASE}/files/{fid}", headers=headers, params={"fields": fields})
                self._check_response(res, "drive_get_file_metadata")
                return res.json()

            elif action_id == "drive_read_supported_document":
                fid = str(args.get("file_id") or "").strip()
                if not fid:
                    raise ValueError("'file_id' обязателен для чтения документа.")

                # Check file type first
                meta_res = await client.get(f"{DRIVE_API_BASE}/files/{fid}", headers=headers, params={"fields": "id, name, mimeType, size"})
                self._check_response(meta_res, "drive_read_supported_document:meta")
                meta = meta_res.json()
                mime = meta.get("mimeType", "")
                name = meta.get("name", "document")

                # Google Docs: export to text/plain
                if mime == "application/vnd.google-apps.document":
                    exp_res = await client.get(f"{DRIVE_API_BASE}/files/{fid}/export", headers=headers, params={"mimeType": "text/plain"})
                    self._check_response(exp_res, "drive_read_supported_document:export_doc")
                    content_text = exp_res.text[:MAX_EXPORT_CHARS]
                    return {
                        "file_id": fid,
                        "name": name,
                        "mime_type": mime,
                        "content": sanitize_untrusted_content(content_text),
                    }
                # Google Sheets: export to text/csv
                elif mime == "application/vnd.google-apps.spreadsheet":
                    exp_res = await client.get(f"{DRIVE_API_BASE}/files/{fid}/export", headers=headers, params={"mimeType": "text/csv"})
                    self._check_response(exp_res, "drive_read_supported_document:export_sheet")
                    content_text = exp_res.text[:MAX_EXPORT_CHARS]
                    return {
                        "file_id": fid,
                        "name": name,
                        "mime_type": mime,
                        "content": sanitize_untrusted_content(content_text),
                    }
                # Text/JSON/Markdown/Code: download directly
                elif any(m in mime for m in ("text/", "json", "markdown", "csv", "xml")):
                    down_res = await client.get(f"{DRIVE_API_BASE}/files/{fid}?alt=media", headers=headers)
                    self._check_response(down_res, "drive_read_supported_document:download_text")
                    content_text = down_res.text[:MAX_EXPORT_CHARS]
                    return {
                        "file_id": fid,
                        "name": name,
                        "mime_type": mime,
                        "content": sanitize_untrusted_content(content_text),
                    }
                else:
                    return {
                        "file_id": fid,
                        "name": name,
                        "mime_type": mime,
                        "error": f"Файл имеет бинарный тип ({mime}) и не может быть безопасно прочитан как текст. Доступна веб-ссылка на файл.",
                        "web_link": f"https://drive.google.com/file/d/{fid}/view",
                    }

            elif action_id == "drive_create_folder":
                name = str(args.get("name") or "").strip()
                if not name:
                    raise ValueError("'name' обязателен для создания папки.")
                folder_payload: dict[str, Any] = {
                    "name": name,
                    "mimeType": "application/vnd.google-apps.folder",
                }
                parent_id = str(args.get("parent_folder_id") or "").strip()
                if parent_id:
                    folder_payload["parents"] = [parent_id]

                res = await client.post(
                    f"{DRIVE_API_BASE}/files",
                    headers={"Content-Type": "application/json", **headers},
                    json=folder_payload,
                )
                self._check_response(res, "drive_create_folder")
                created = res.json()
                return {
                    "success": True,
                    "folder_id": created.get("id"),
                    "name": created.get("name"),
                    "web_view_link": created.get("webViewLink"),
                }

            else:
                raise ValueError(f"Неизвестное действие Google Drive: '{action_id}'")

    def _check_response(self, resp: httpx.Response, action_label: str) -> None:
        if resp.status_code >= 400:
            raise RuntimeError(
                f"Google Drive API error in {action_label} (HTTP {resp.status_code}): {resp.text[:300]}"
            )
