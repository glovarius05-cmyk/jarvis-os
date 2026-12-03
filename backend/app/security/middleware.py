"""HTTP security middlewares: DNS-rebinding/CSRF protection, auth gate, and bot shield."""

from __future__ import annotations

import os
import uuid
from urllib.parse import urlparse

from fastapi import Request, WebSocket
from fastapi.responses import JSONResponse
from starlette.middleware.base import BaseHTTPMiddleware

from app.runtime.telemetry import set_correlation_context

from app.security.auth import (
    AuthManager,
    extract_bearer_token,
    extract_request_session_token,
)

STATE_CHANGING_METHODS = {"POST", "PUT", "PATCH", "DELETE"}

AUTH_EXEMPT_PREFIXES = (
    "/api/health",
    "/api/version",
    "/api/auth/",
    "/robots.txt",
)


def _extract_host(url_or_host: str) -> str:
    value = (url_or_host or "").strip().lower()
    if "://" in value:
        parsed = urlparse(value)
        return (parsed.netloc or "").lower()
    return value


def is_production_profile() -> bool:
    """Return True when running under an explicit production environment/profile."""
    env = (os.getenv("JARVIS_ENV") or os.getenv("JARVIS_PROFILE") or "").strip().lower()
    return env in {"prod", "production"}


def get_trusted_proxies() -> set[str]:
    raw = os.getenv("JARVIS_TRUSTED_PROXIES", "127.0.0.1,::1")
    return {item.strip().lower() for item in raw.split(",") if item.strip()}


def is_trusted_proxy(client_host: str | None) -> bool:
    if not client_host:
        return False
    trusted = get_trusted_proxies()
    return "*" in trusted or client_host.strip().lower() in trusted


def is_websocket_origin_allowed(websocket: WebSocket, allowed_hosts: set[str] | None = None) -> bool:
    """Validate WebSocket Origin header against allowed_hosts (blocks cross-site WS hijacking)."""
    hosts = {h.lower() for h in (allowed_hosts or set())}
    if not hosts:
        raw_hosts = os.getenv("JARVIS_ALLOWED_HOSTS", "localhost,127.0.0.1")
        hosts = {h.strip().lower() for h in raw_hosts.split(",") if h.strip()}
    if "*" in hosts:
        return True
    origin = (websocket.headers.get("origin") or "").strip()
    if not origin:
        # Native/mobile/CLI clients typically omit Origin; browser clients always send Origin.
        return True
    source = _extract_host(origin)
    if not source:
        return False
    source_no_port = source.split(":")[0] if ":" in source and not source.startswith("[") else source
    return source in hosts or source_no_port in hosts


class SecurityMiddleware(BaseHTTPMiddleware):
    """Single outermost guard for host allow-list, CSRF origin checks, auth gate, and noindex."""

    def __init__(self, app, auth: AuthManager, allowed_hosts: set[str]) -> None:
        super().__init__(app)
        self._auth = auth
        self._allowed_hosts = {h.lower() for h in allowed_hosts}

    async def dispatch(self, request: Request, call_next):
        path = request.scope.get("path", "/")
        req_id = (request.headers.get("x-request-id") or "").strip() or f"req_{uuid.uuid4().hex[:12]}"
        corr_id = (request.headers.get("x-correlation-id") or "").strip() or req_id
        set_correlation_context(request_id=req_id, correlation_id=corr_id)

        # 1. Host header check (DNS rebinding protection)
        if "*" not in self._allowed_hosts:
            host_header = (request.headers.get("host") or "").strip().lower()
            host_no_port = host_header.split(":")[0] if ":" in host_header and not host_header.startswith("[") else host_header
            if host_header and host_header not in self._allowed_hosts and host_no_port not in self._allowed_hosts:
                return JSONResponse({"detail": "Host not allowed"}, status_code=403)

        # 2. CSRF / Origin check on state-changing requests (skip token-authenticated /hooks/, /hub/mcp, /v1/, and valid Bearer auth)
        bearer_tok = extract_bearer_token(request.headers.get("authorization"))
        bearer_ok = bool(bearer_tok and self._auth.validate_session(bearer_tok))
        if (
            request.method in STATE_CHANGING_METHODS
            and not bearer_ok
            and not path.startswith(("/hooks/", "/hub/mcp", "/v1/"))
        ):
            if "*" not in self._allowed_hosts:
                origin = request.headers.get("origin")
                referer = request.headers.get("referer")
                source = _extract_host(origin or referer or "")
                if source:
                    source_no_port = source.split(":")[0] if ":" in source and not source.startswith("[") else source
                    if source not in self._allowed_hosts and source_no_port not in self._allowed_hosts:
                        return JSONResponse({"detail": "Cross-origin request rejected"}, status_code=403)

        # 3. Authentication gate for /api/* routes (except health/auth endpoints)
        if path.startswith("/api/") and not path.startswith(AUTH_EXEMPT_PREFIXES):
            if self._auth.login_required():
                token = extract_request_session_token(request.headers, request.cookies)
                if not self._auth.validate_session(token):
                    return JSONResponse(
                        {
                            "detail": "Authentication required",
                            "has_admin": self._auth.has_admin(),
                        },
                        status_code=401,
                    )

        response = await call_next(request)
        response.headers.setdefault("X-Request-ID", req_id)
        response.headers.setdefault("X-Correlation-ID", corr_id)
        response.headers.setdefault("X-Robots-Tag", "noindex, nofollow")
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("X-Frame-Options", "SAMEORIGIN")
        return response
