"""Centralized sensitive-data redaction for logs, telemetry, and tool outputs."""

from __future__ import annotations

import re
from collections.abc import Iterable
from typing import Any

_SECRET_TEXT_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(r"\bsk-(?:or-|ant-|proj-)?[A-Za-z0-9_-]{16,}\b"),
    re.compile(r"\bAIza[0-9A-Za-z_-]{20,}\b"),
    re.compile(r"\bgh[pousr]_[A-Za-z0-9]{20,}\b"),
    re.compile(r"\bxox[baprs]-[0-9A-Za-z-]{10,}\b"),
    re.compile(r"\bAKIA[0-9A-Z]{16}\b"),
    re.compile(r"\benc:[A-Za-z0-9_=+-]{24,}\b"),
    re.compile(r"Bearer\s+[A-Za-z0-9._~+/=-]{12,}", re.IGNORECASE),
    re.compile(r"Basic\s+[A-Za-z0-9+/=]{12,}", re.IGNORECASE),
    re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----[\s\S]*?-----END [A-Z ]*PRIVATE KEY-----"),
    re.compile(r"(https?://)([^:\s/@]+):([^@\s/]+)@", re.IGNORECASE),
    re.compile(
        r"([?&](?:token|access_token|refresh_token|api_key|apikey|secret|password|code|key)=)([^&\s]+)",
        re.IGNORECASE,
    ),
)

_SENSITIVE_KEY_PARTS = (
    "password",
    "passwd",
    "secret",
    "token",
    "api_key",
    "apikey",
    "authorization",
    "cookie",
    "private_key",
    "credential",
    "passphrase",
    "bearer",
    "code_verifier",
)


def _is_sensitive_key(key: str) -> bool:
    low = (key or "").strip().lower().replace("-", "_")
    if low in {"auth", "key"}:
        return True
    return any(part in low for part in _SENSITIVE_KEY_PARTS)


def redact_text(text: str, extra_secrets: Iterable[str] = ()) -> str:
    """Mask API keys, tokens, credentials, private keys, and URL secrets in text."""
    out = text or ""
    for secret in extra_secrets:
        if secret and len(secret) >= 8 and secret in out:
            out = out.replace(secret, "[REDACTED]")
    for idx, pat in enumerate(_SECRET_TEXT_PATTERNS):
        if idx == 9:  # URL userinfo
            out = pat.sub(r"\1[REDACTED]:[REDACTED]@", out)
        elif idx == 10:  # URL query parameter
            out = pat.sub(r"\1[REDACTED]", out)
        else:
            out = pat.sub("[REDACTED]", out)
    return out


def redact_payload(data: Any, extra_secrets: Iterable[str] = (), *, _depth: int = 0) -> Any:
    """Recursively redact sensitive fields in nested dicts/lists and strings."""
    if _depth > 12:
        return "[REDACTED_DEPTH]"
    if isinstance(data, dict):
        sanitized: dict[str, Any] = {}
        for k, v in data.items():
            key_str = str(k)
            if _is_sensitive_key(key_str):
                sanitized[key_str] = "[REDACTED]"
            else:
                sanitized[key_str] = redact_payload(v, extra_secrets, _depth=_depth + 1)
        return sanitized
    if isinstance(data, list):
        return [redact_payload(item, extra_secrets, _depth=_depth + 1) for item in data]
    if isinstance(data, tuple):
        return tuple(redact_payload(item, extra_secrets, _depth=_depth + 1) for item in data)
    if isinstance(data, str):
        return redact_text(data, extra_secrets)
    return data
