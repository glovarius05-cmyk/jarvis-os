"""Persistent SQLite storage for the Jarvis Integration Engine with encryption at rest."""

from __future__ import annotations

import json
import sqlite3
import threading
import time
import uuid
from pathlib import Path
from typing import Any

from app.integrations.models import (
    AccountStatus,
    ConnectedAccount,
    ExecutionRecord,
    OAuthSession,
    RiskLevel,
    TriggerEvent,
    TriggerSubscription,
)
from app.integrations.whatsapp_contacts import normalize_name, normalize_phone
from app.security.secrets import SecretStore

CURRENT_SCHEMA_VERSION = 2


class IntegrationStorage:
    """Manages SQLite tables for accounts, encrypted credentials, oauth sessions, and audit records."""

    def __init__(self, db_path: Path, secrets: SecretStore) -> None:
        self._db_path = db_path
        self._secrets = secrets
        self._lock = threading.Lock()
        self._db_path.parent.mkdir(parents=True, exist_ok=True)
        self._init_db()

    def _get_connection(self) -> sqlite3.Connection:
        conn = sqlite3.connect(str(self._db_path), timeout=20.0)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA journal_mode=WAL")
        conn.execute("PRAGMA synchronous=NORMAL")
        conn.execute("PRAGMA foreign_keys=ON")
        return conn

    def _init_db(self) -> None:
        with self._lock, self._get_connection() as conn:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS schema_version (
                    version INTEGER PRIMARY KEY,
                    applied_at REAL NOT NULL
                )
                """
            )
            row = conn.execute("SELECT MAX(version) AS ver FROM schema_version").fetchone()
            current_ver = row["ver"] if row and row["ver"] is not None else 0

            if current_ver < 1:
                conn.execute(
                    """
                    CREATE TABLE IF NOT EXISTS connected_accounts (
                        id TEXT PRIMARY KEY,
                        provider_id TEXT NOT NULL,
                        account_identifier TEXT NOT NULL,
                        account_name TEXT NOT NULL DEFAULT '',
                        status TEXT NOT NULL,
                        scopes_json TEXT NOT NULL DEFAULT '[]',
                        created_at REAL NOT NULL,
                        updated_at REAL NOT NULL,
                        last_verified_at REAL NOT NULL DEFAULT 0.0,
                        error_message TEXT NOT NULL DEFAULT '',
                        metadata_json TEXT NOT NULL DEFAULT '{}'
                    )
                    """
                )
                conn.execute(
                    """
                    CREATE TABLE IF NOT EXISTS credentials (
                        account_id TEXT PRIMARY KEY REFERENCES connected_accounts(id) ON DELETE CASCADE,
                        access_token TEXT NOT NULL,
                        refresh_token TEXT NOT NULL DEFAULT '',
                        token_type TEXT NOT NULL DEFAULT 'Bearer',
                        expires_at REAL NOT NULL DEFAULT 0.0,
                        raw_data TEXT NOT NULL DEFAULT ''
                    )
                    """
                )
                conn.execute(
                    """
                    CREATE TABLE IF NOT EXISTS oauth_sessions (
                        state TEXT PRIMARY KEY,
                        provider_id TEXT NOT NULL,
                        code_verifier TEXT NOT NULL DEFAULT '',
                        redirect_uri TEXT NOT NULL DEFAULT '',
                        requested_scopes_json TEXT NOT NULL DEFAULT '[]',
                        account_name TEXT NOT NULL DEFAULT '',
                        created_at REAL NOT NULL,
                        expires_at REAL NOT NULL
                    )
                    """
                )
                conn.execute(
                    """
                    CREATE TABLE IF NOT EXISTS executions (
                        id TEXT PRIMARY KEY,
                        action_id TEXT NOT NULL,
                        provider_id TEXT NOT NULL,
                        account_id TEXT NOT NULL,
                        session_id TEXT NOT NULL,
                        risk_level TEXT NOT NULL,
                        status TEXT NOT NULL,
                        created_at REAL NOT NULL,
                        duration_ms REAL NOT NULL,
                        error_message TEXT NOT NULL DEFAULT '',
                        args_summary TEXT NOT NULL DEFAULT ''
                    )
                    """
                )
                conn.execute("CREATE INDEX IF NOT EXISTS idx_accounts_provider ON connected_accounts(provider_id)")
                conn.execute("CREATE INDEX IF NOT EXISTS idx_executions_created ON executions(created_at DESC)")
                conn.execute(
                    "INSERT INTO schema_version (version, applied_at) VALUES (?, ?)",
                    (1, time.time()),
                )

            if current_ver < 2:
                conn.execute(
                    """
                    CREATE TABLE IF NOT EXISTS trigger_subscriptions (
                        id TEXT PRIMARY KEY,
                        trigger_id TEXT NOT NULL,
                        provider_id TEXT NOT NULL,
                        account_id TEXT NOT NULL,
                        config_json TEXT NOT NULL DEFAULT '{}',
                        enabled INTEGER NOT NULL DEFAULT 1,
                        last_polled_at REAL NOT NULL DEFAULT 0.0,
                        created_at REAL NOT NULL
                    )
                    """
                )
                conn.execute(
                    """
                    CREATE TABLE IF NOT EXISTS trigger_events (
                        id TEXT PRIMARY KEY,
                        subscription_id TEXT NOT NULL,
                        provider_id TEXT NOT NULL,
                        event_type TEXT NOT NULL,
                        dedup_key TEXT NOT NULL UNIQUE,
                        payload_json TEXT NOT NULL DEFAULT '{}',
                        processed INTEGER NOT NULL DEFAULT 0,
                        received_at REAL NOT NULL,
                        processed_at REAL NOT NULL DEFAULT 0.0
                    )
                    """
                )
                conn.execute("CREATE INDEX IF NOT EXISTS idx_triggers_provider ON trigger_subscriptions(provider_id)")
                conn.execute("CREATE INDEX IF NOT EXISTS idx_events_received ON trigger_events(received_at DESC)")
                conn.execute(
                    "INSERT INTO schema_version (version, applied_at) VALUES (?, ?)",
                    (2, time.time()),
                )

            if current_ver < 3:
                conn.execute(
                    "CREATE TABLE IF NOT EXISTS whatsapp_contacts "
                    "(id TEXT PRIMARY KEY, encrypted_data TEXT NOT NULL)"
                )
                conn.execute("INSERT INTO schema_version (version, applied_at) VALUES (?, ?)", (3, time.time()))

    def _decode_whatsapp_contact(self, row: sqlite3.Row) -> dict[str, str]:
        payload = json.loads(self._secrets.decrypt(row["encrypted_data"]))
        return {"id": row["id"], "name": payload["name"], "phone": payload["phone"]}

    def list_whatsapp_contacts(self) -> list[dict[str, str]]:
        with self._lock, self._get_connection() as conn:
            rows = conn.execute("SELECT id, encrypted_data FROM whatsapp_contacts").fetchall()
            return sorted(
                (self._decode_whatsapp_contact(row) for row in rows),
                key=lambda c: (c["name"].casefold(), c["id"]),
            )

    def get_whatsapp_contact(self, contact_id: str) -> dict[str, str] | None:
        with self._lock, self._get_connection() as conn:
            row = conn.execute(
                "SELECT id, encrypted_data FROM whatsapp_contacts WHERE id = ?", (contact_id,)
            ).fetchone()
            return self._decode_whatsapp_contact(row) if row else None

    def save_whatsapp_contact(self, name: str, phone: str, *, contact_id: str | None = None) -> dict[str, str]:
        name, phone = normalize_name(name), normalize_phone(phone)
        encrypted = self._secrets.encrypt(json.dumps({"name": name, "phone": phone}, ensure_ascii=False))
        with self._lock, self._get_connection() as conn:
            conn.execute("BEGIN IMMEDIATE")
            if contact_id is None:
                if conn.execute("SELECT COUNT(*) FROM whatsapp_contacts").fetchone()[0] >= 500:
                    raise ValueError("В адресной книге уже 500 контактов.")
                contact_id = uuid.uuid4().hex
                conn.execute("INSERT INTO whatsapp_contacts VALUES (?, ?)", (contact_id, encrypted))
            elif not conn.execute(
                "UPDATE whatsapp_contacts SET encrypted_data = ? WHERE id = ?", (encrypted, contact_id)
            ).rowcount:
                raise KeyError("Контакт не найден.")
        return {"id": contact_id, "name": name, "phone": phone}

    def delete_whatsapp_contact(self, contact_id: str) -> bool:
        with self._lock, self._get_connection() as conn:
            return conn.execute("DELETE FROM whatsapp_contacts WHERE id = ?", (contact_id,)).rowcount > 0

    # === CONNECTED ACCOUNTS ===

    def save_account(self, account: ConnectedAccount) -> None:
        with self._lock, self._get_connection() as conn:
            conn.execute(
                """
                INSERT INTO connected_accounts (
                    id, provider_id, account_identifier, account_name,
                    status, scopes_json, created_at, updated_at,
                    last_verified_at, error_message, metadata_json
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(id) DO UPDATE SET
                    account_identifier = excluded.account_identifier,
                    account_name = excluded.account_name,
                    status = excluded.status,
                    scopes_json = excluded.scopes_json,
                    updated_at = excluded.updated_at,
                    last_verified_at = excluded.last_verified_at,
                    error_message = excluded.error_message,
                    metadata_json = excluded.metadata_json
                """,
                (
                    account.id,
                    account.provider_id,
                    account.account_identifier,
                    account.account_name,
                    account.status.value,
                    json.dumps(account.scopes),
                    account.created_at,
                    account.updated_at or time.time(),
                    account.last_verified_at,
                    account.error_message,
                    json.dumps(account.metadata),
                ),
            )

    def get_account(self, account_id: str) -> ConnectedAccount | None:
        with self._lock, self._get_connection() as conn:
            row = conn.execute(
                "SELECT * FROM connected_accounts WHERE id = ?", (account_id,)
            ).fetchone()
            if not row:
                return None
            return self._row_to_account(row)

    def list_accounts(self, provider_id: str | None = None) -> list[ConnectedAccount]:
        with self._lock, self._get_connection() as conn:
            if provider_id:
                rows = conn.execute(
                    "SELECT * FROM connected_accounts WHERE provider_id = ? ORDER BY created_at ASC",
                    (provider_id,),
                ).fetchall()
            else:
                rows = conn.execute(
                    "SELECT * FROM connected_accounts ORDER BY provider_id ASC, created_at ASC"
                ).fetchall()
            return [self._row_to_account(r) for r in rows]

    def delete_account(self, account_id: str) -> bool:
        with self._lock, self._get_connection() as conn:
            res = conn.execute("DELETE FROM connected_accounts WHERE id = ?", (account_id,))
            return res.rowcount > 0

    def _row_to_account(self, row: sqlite3.Row) -> ConnectedAccount:
        try:
            scopes = json.loads(row["scopes_json"])
        except Exception:
            scopes = []
        try:
            metadata = json.loads(row["metadata_json"])
        except Exception:
            metadata = {}
        return ConnectedAccount(
            id=row["id"],
            provider_id=row["provider_id"],
            account_identifier=row["account_identifier"],
            account_name=row["account_name"] or "",
            status=AccountStatus(row["status"]),
            scopes=scopes,
            created_at=row["created_at"],
            updated_at=row["updated_at"],
            last_verified_at=row["last_verified_at"],
            error_message=row["error_message"] or "",
            metadata=metadata,
        )

    # === CREDENTIALS (ENCRYPTED) ===

    def save_credentials(
        self,
        account_id: str,
        *,
        access_token: str,
        refresh_token: str = "",
        token_type: str = "Bearer",
        expires_at: float = 0.0,
        raw_data: dict[str, Any] | None = None,
    ) -> None:
        enc_access = self._secrets.encrypt(access_token)
        enc_refresh = self._secrets.encrypt(refresh_token) if refresh_token else ""
        raw_str = json.dumps(raw_data or {}) if raw_data else ""
        enc_raw = self._secrets.encrypt(raw_str) if raw_str else ""

        with self._lock, self._get_connection() as conn:
            conn.execute(
                """
                INSERT INTO credentials (
                    account_id, access_token, refresh_token, token_type, expires_at, raw_data
                ) VALUES (?, ?, ?, ?, ?, ?)
                ON CONFLICT(account_id) DO UPDATE SET
                    access_token = excluded.access_token,
                    refresh_token = CASE WHEN excluded.refresh_token != '' THEN excluded.refresh_token ELSE credentials.refresh_token END,
                    token_type = excluded.token_type,
                    expires_at = excluded.expires_at,
                    raw_data = excluded.raw_data
                """,
                (account_id, enc_access, enc_refresh, token_type, expires_at, enc_raw),
            )

    def get_credentials(self, account_id: str) -> dict[str, Any] | None:
        with self._lock, self._get_connection() as conn:
            row = conn.execute(
                "SELECT * FROM credentials WHERE account_id = ?", (account_id,)
            ).fetchone()
            if not row:
                return None

            try:
                dec_access = self._secrets.decrypt(row["access_token"])
            except Exception:
                dec_access = ""

            try:
                dec_refresh = self._secrets.decrypt(row["refresh_token"]) if row["refresh_token"] else ""
            except Exception:
                dec_refresh = ""

            raw_obj: dict[str, Any] = {}
            if row["raw_data"]:
                try:
                    dec_raw = self._secrets.decrypt(row["raw_data"])
                    raw_obj = json.loads(dec_raw)
                except Exception:
                    pass

            return {
                "account_id": row["account_id"],
                "access_token": dec_access,
                "refresh_token": dec_refresh,
                "token_type": row["token_type"],
                "expires_at": row["expires_at"],
                "raw_data": raw_obj,
            }

    # === OAUTH SESSIONS ===

    def create_oauth_session(self, session: OAuthSession) -> None:
        with self._lock, self._get_connection() as conn:
            conn.execute(
                """
                INSERT INTO oauth_sessions (
                    state, provider_id, code_verifier, redirect_uri,
                    requested_scopes_json, account_name, created_at, expires_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    session.state,
                    session.provider_id,
                    session.code_verifier,
                    session.redirect_uri,
                    json.dumps(session.requested_scopes),
                    session.account_name,
                    session.created_at,
                    session.expires_at,
                ),
            )

    def consume_oauth_session(self, state: str) -> OAuthSession | None:
        """One-time retrieval and deletion of an active OAuth state session."""
        with self._lock, self._get_connection() as conn:
            row = conn.execute("SELECT * FROM oauth_sessions WHERE state = ?", (state,)).fetchone()
            if not row:
                return None
            conn.execute("DELETE FROM oauth_sessions WHERE state = ?", (state,))
            now = time.time()
            if now > row["expires_at"]:
                return None
            try:
                scopes = json.loads(row["requested_scopes_json"])
            except Exception:
                scopes = []
            return OAuthSession(
                state=row["state"],
                provider_id=row["provider_id"],
                code_verifier=row["code_verifier"] or "",
                redirect_uri=row["redirect_uri"] or "",
                requested_scopes=scopes,
                account_name=row["account_name"] or "",
                created_at=row["created_at"],
                expires_at=row["expires_at"],
            )

    def cleanup_expired_oauth_sessions(self) -> int:
        now = time.time()
        with self._lock, self._get_connection() as conn:
            res = conn.execute("DELETE FROM oauth_sessions WHERE expires_at < ?", (now,))
            return res.rowcount

    # === EXECUTION AUDIT HISTORY ===

    def record_execution(self, record: ExecutionRecord) -> None:
        with self._lock, self._get_connection() as conn:
            conn.execute(
                """
                INSERT INTO executions (
                    id, action_id, provider_id, account_id, session_id,
                    risk_level, status, created_at, duration_ms, error_message, args_summary
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    record.id,
                    record.action_id,
                    record.provider_id,
                    record.account_id,
                    record.session_id,
                    record.risk_level.value,
                    record.status,
                    record.created_at,
                    record.duration_ms,
                    record.error_message,
                    record.args_summary,
                ),
            )

    def list_executions(self, limit: int = 50) -> list[ExecutionRecord]:
        with self._lock, self._get_connection() as conn:
            rows = conn.execute(
                "SELECT * FROM executions ORDER BY created_at DESC LIMIT ?", (max(1, limit),)
            ).fetchall()
            return [
                ExecutionRecord(
                    id=r["id"],
                    action_id=r["action_id"],
                    provider_id=r["provider_id"],
                    account_id=r["account_id"],
                    session_id=r["session_id"],
                    risk_level=RiskLevel(r["risk_level"]),
                    status=r["status"],
                    created_at=r["created_at"],
                    duration_ms=r["duration_ms"],
                    error_message=r["error_message"] or "",
                    args_summary=r["args_summary"] or "",
                )
                for r in rows
            ]

    # === TRIGGERS & SUBSCRIPTIONS ===

    def save_subscription(self, sub: TriggerSubscription) -> None:
        with self._lock, self._get_connection() as conn:
            conn.execute(
                """
                INSERT INTO trigger_subscriptions (
                    id, trigger_id, provider_id, account_id,
                    config_json, enabled, last_polled_at, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(id) DO UPDATE SET
                    config_json = excluded.config_json,
                    enabled = excluded.enabled,
                    last_polled_at = excluded.last_polled_at
                """,
                (
                    sub.id,
                    sub.trigger_id,
                    sub.provider_id,
                    sub.account_id,
                    json.dumps(sub.config),
                    1 if sub.enabled else 0,
                    sub.last_polled_at,
                    sub.created_at,
                ),
            )

    def get_subscription(self, sub_id: str) -> TriggerSubscription | None:
        with self._lock, self._get_connection() as conn:
            r = conn.execute("SELECT * FROM trigger_subscriptions WHERE id = ?", (sub_id,)).fetchone()
            if not r:
                return None
            return TriggerSubscription(
                id=r["id"],
                trigger_id=r["trigger_id"],
                provider_id=r["provider_id"],
                account_id=r["account_id"],
                config=json.loads(r["config_json"] or "{}"),
                enabled=bool(r["enabled"]),
                last_polled_at=r["last_polled_at"],
                created_at=r["created_at"],
            )

    def list_subscriptions(
        self, provider_id: str | None = None, enabled_only: bool = False
    ) -> list[TriggerSubscription]:
        with self._lock, self._get_connection() as conn:
            query = "SELECT * FROM trigger_subscriptions WHERE 1=1"
            params: list[Any] = []
            if provider_id:
                query += " AND provider_id = ?"
                params.append(provider_id)
            if enabled_only:
                query += " AND enabled = 1"
            query += " ORDER BY created_at DESC"

            rows = conn.execute(query, params).fetchall()
            return [
                TriggerSubscription(
                    id=r["id"],
                    trigger_id=r["trigger_id"],
                    provider_id=r["provider_id"],
                    account_id=r["account_id"],
                    config=json.loads(r["config_json"] or "{}"),
                    enabled=bool(r["enabled"]),
                    last_polled_at=r["last_polled_at"],
                    created_at=r["created_at"],
                )
                for r in rows
            ]

    def delete_subscription(self, sub_id: str) -> bool:
        with self._lock, self._get_connection() as conn:
            cursor = conn.execute("DELETE FROM trigger_subscriptions WHERE id = ?", (sub_id,))
            return cursor.rowcount > 0

    def update_subscription_poll_time(self, sub_id: str, poll_time: float) -> None:
        with self._lock, self._get_connection() as conn:
            conn.execute(
                "UPDATE trigger_subscriptions SET last_polled_at = ? WHERE id = ?",
                (poll_time, sub_id),
            )

    # === TRIGGER EVENTS & DEDUPLICATION ===

    def save_event(self, event: TriggerEvent) -> bool:
        """Inserts an event. Returns True if inserted, False if duplicate dedup_key."""
        with self._lock, self._get_connection() as conn:
            try:
                conn.execute(
                    """
                    INSERT INTO trigger_events (
                        id, subscription_id, provider_id, event_type,
                        dedup_key, payload_json, processed, received_at, processed_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        event.id,
                        event.subscription_id,
                        event.provider_id,
                        event.event_type,
                        event.dedup_key,
                        json.dumps(event.payload),
                        1 if event.processed else 0,
                        event.received_at,
                        event.processed_at,
                    ),
                )
                return True
            except sqlite3.IntegrityError:
                # Duplicate dedup_key
                return False

    def list_events(self, limit: int = 50, provider_id: str | None = None) -> list[TriggerEvent]:
        with self._lock, self._get_connection() as conn:
            query = "SELECT * FROM trigger_events WHERE 1=1"
            params: list[Any] = []
            if provider_id:
                query += " AND provider_id = ?"
                params.append(provider_id)
            query += " ORDER BY received_at DESC LIMIT ?"
            params.append(max(1, limit))

            rows = conn.execute(query, params).fetchall()
            return [
                TriggerEvent(
                    id=r["id"],
                    subscription_id=r["subscription_id"],
                    provider_id=r["provider_id"],
                    event_type=r["event_type"],
                    dedup_key=r["dedup_key"],
                    payload=json.loads(r["payload_json"] or "{}"),
                    processed=bool(r["processed"]),
                    received_at=r["received_at"],
                    processed_at=r["processed_at"],
                )
                for r in rows
            ]

    def mark_event_processed(self, event_id: str) -> None:
        with self._lock, self._get_connection() as conn:
            conn.execute(
                "UPDATE trigger_events SET processed = 1, processed_at = ? WHERE id = ?",
                (time.time(), event_id),
            )
