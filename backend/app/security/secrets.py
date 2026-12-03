"""Fernet encryption at rest for secret fields stored in STATE_DIR.

Why this exists: API keys and bot tokens live in STATE_DIR/settings.json alongside
non-secret preferences. Encrypting secret values with a per-machine key stored at
STATE_DIR/.secret_key (0600) prevents accidental plaintext leaks in backups or logs.
"""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any

from cryptography.fernet import Fernet, InvalidToken, MultiFernet

ENC_PREFIX = "enc:"


class SecretStore:
    """Encrypts and decrypts individual secret strings using local Fernet keys with rotation support."""

    def __init__(self, state_dir: Path) -> None:
        self._key_path = state_dir / ".secret_key"
        self._prev_key_path = state_dir / ".secret_key.prev"
        self._fernet: MultiFernet | None = None

    def _write_key_file(self, path: Path, raw: bytes) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(".tmp")
        tmp.write_bytes(raw)
        try:
            os.chmod(tmp, 0o600)
        except OSError:
            pass
        os.replace(tmp, path)
        try:
            os.chmod(path, 0o600)
        except OSError:
            pass

    def _get_fernet(self) -> MultiFernet:
        if self._fernet is not None:
            return self._fernet

        self._key_path.parent.mkdir(parents=True, exist_ok=True)
        if self._key_path.exists():
            raw = self._key_path.read_bytes().strip()
        else:
            raw = Fernet.generate_key()
            self._write_key_file(self._key_path, raw)

        keys = [Fernet(raw)]
        if self._prev_key_path.exists():
            prev_raw = self._prev_key_path.read_bytes().strip()
            if prev_raw and prev_raw != raw:
                keys.append(Fernet(prev_raw))

        self._fernet = MultiFernet(keys)
        return self._fernet

    def rotate_key(self) -> None:
        """Rotate primary Fernet key while preserving previous key for seamless decryption."""
        self._key_path.parent.mkdir(parents=True, exist_ok=True)
        if self._key_path.exists():
            old_raw = self._key_path.read_bytes().strip()
            if old_raw:
                self._write_key_file(self._prev_key_path, old_raw)
        new_raw = Fernet.generate_key()
        self._write_key_file(self._key_path, new_raw)
        self._fernet = None
        self._get_fernet()

    def reencrypt(self, value: str) -> str:
        """Re-encrypt an existing encrypted value under the current primary key."""
        if not value or not value.startswith(ENC_PREFIX):
            return self.encrypt(value)
        token = value[len(ENC_PREFIX) :].encode("ascii")
        try:
            rotated = self._get_fernet().rotate(token).decode("ascii")
            return f"{ENC_PREFIX}{rotated}"
        except InvalidToken as exc:
            raise ValueError("Failed to rotate secret: key mismatch or corrupted ciphertext") from exc

    def encrypt(self, plaintext: str) -> str:
        """Encrypt a non-empty string and prefix with 'enc:'. Already encrypted values pass through."""
        if not plaintext:
            return ""
        if plaintext.startswith(ENC_PREFIX):
            return plaintext
        token = self._get_fernet().encrypt(plaintext.encode("utf-8")).decode("ascii")
        return f"{ENC_PREFIX}{token}"

    def decrypt(self, value: str) -> str:
        """Decrypt an 'enc:'-prefixed string. Plaintext values are returned as-is for migration."""
        if not value:
            return ""
        if not value.startswith(ENC_PREFIX):
            return value
        token = value[len(ENC_PREFIX) :].encode("ascii")
        try:
            return self._get_fernet().decrypt(token).decode("utf-8")
        except InvalidToken as exc:
            raise ValueError("Failed to decrypt secret: key mismatch or corrupted ciphertext") from exc

    def encrypt_dict_fields(self, data: dict[str, Any], secret_fields: set[str]) -> dict[str, Any]:
        """Return a shallow copy with specified secret string fields encrypted."""
        out = dict(data)
        for field in secret_fields:
            val = out.get(field)
            if isinstance(val, str) and val:
                out[field] = self.encrypt(val)
        return out

    def decrypt_dict_fields(self, data: dict[str, Any], secret_fields: set[str]) -> dict[str, Any]:
        """Return a shallow copy with specified secret string fields decrypted."""
        out = dict(data)
        for field in secret_fields:
            val = out.get(field)
            if isinstance(val, str) and val:
                out[field] = self.decrypt(val)
        return out
