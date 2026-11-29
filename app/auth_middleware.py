"""인증 미들웨어 — 페이지는 로그인으로, API는 401."""

from __future__ import annotations

import hmac

from starlette.middleware.base import BaseHTTPMiddleware, RequestResponseEndpoint
from starlette.requests import Request
from starlette.responses import JSONResponse, RedirectResponse, Response

from app.auth_service import (
    SESSION_COOKIE,
    delete_session,
    get_admin_display_name,
    get_session_user,
    is_local_direct_request,
    is_password_configured,
    purge_expired_sessions,
)
from app.config import settings

_PUBLIC_EXACT = {
    "/login",
    "/health",
    "/favicon.ico",
}

_SETUP_AUTH_PATHS = {
    "/api/auth/status",
    "/api/auth/setup",
}


def _is_auth_public(path: str) -> bool:
    if path in _SETUP_AUTH_PATHS:
        return True
    if not path.startswith("/api/auth/"):
        return False
    return is_password_configured()


AUTOMATION_PREFIX = "/api/automation/"
AUTOMATION_HEADER = "X-Worship-Api-Key"


def _check_automation_key(request: Request) -> Response | None:
    """/api/automation/* 은 세션 대신 API 키로만 연다. 이 PC 직접 접속(자동 로그인)은 키 없이 허용."""
    if settings.auto_login_local and is_local_direct_request(request):
        return None
    expected = settings.automation_api_key
    if not expected:
        return JSONResponse(status_code=503, content={"detail": "자동화 API 키가 설정되지 않았습니다(.env AUTOMATION_API_KEY)."})
    given = request.headers.get(AUTOMATION_HEADER, "")
    if not given or not hmac.compare_digest(given.encode(), expected.encode()):
        return JSONResponse(status_code=401, content={"detail": f"{AUTOMATION_HEADER} 헤더의 키가 없거나 맞지 않습니다."})
    return None


def _is_public(path: str) -> bool:
    if path in _PUBLIC_EXACT:
        return True
    if path.startswith("/static/"):
        return True
    return _is_auth_public(path)


class AuthMiddleware(BaseHTTPMiddleware):
    async def dispatch(
        self, request: Request, call_next: RequestResponseEndpoint
    ) -> Response:
        purge_expired_sessions()

        path = request.url.path
        if path.startswith(AUTOMATION_PREFIX):
            denied = _check_automation_key(request)
            if denied is not None:
                return denied
            request.state.user = "automation"
            return await call_next(request)
        token = request.cookies.get(SESSION_COOKIE)
        password_ready = is_password_configured()

        if not password_ready and token:
            delete_session(token)
            token = None

        username = get_session_user(token) if password_ready else None
        if not username and settings.auto_login_local and is_local_direct_request(request):
            username = settings.admin_username
            request.state.auto_login = True
        if username:
            request.state.user = username
            request.state.display_name = get_admin_display_name(username)

        if _is_public(path):
            return await call_next(request)

        if username:
            return await call_next(request)

        if path.startswith("/api/"):
            detail = (
                "먼저 관리자 비밀번호를 설정해 주세요."
                if not password_ready
                else "로그인이 필요합니다."
            )
            status = 400 if not password_ready else 401
            return JSONResponse(status_code=status, content={"detail": detail})

        next_url = request.url.path
        if request.url.query:
            next_url = f"{next_url}?{request.url.query}"
        return RedirectResponse(url=f"/login?next={next_url}", status_code=302)
