"""관리자 인증 — 비밀번호 해시, 세션 토큰."""

from __future__ import annotations

import secrets
from datetime import datetime, timedelta, timezone
from pathlib import Path

import bcrypt
from starlette.requests import Request

from app.config import settings
from app.database import DEFAULT_ADMIN_DISPLAY_NAME, get_connection, init_db
from app.path_settings import DATA_DIR

SESSION_COOKIE = "worship_session"
SESSION_HOURS = 12
REMEMBER_DAYS = 30
PROFILE_DIR = DATA_DIR / "profile"
ALLOWED_PROFILE_EXTENSIONS = {".jpg", ".jpeg", ".png", ".webp", ".gif"}
MAX_PROFILE_IMAGE_BYTES = 5 * 1024 * 1024


_LOOPBACK_HOSTS = {"127.0.0.1", "::1"}
_FORWARD_HEADERS = ("x-forwarded-for", "x-real-ip", "forwarded")


def is_local_direct_request(request: Request) -> bool:
    """이 PC에서 프록시를 거치지 않고 들어온 요청인지.

    uvicorn 프록시 처리로 request.client가 X-Forwarded-For 값으로 바뀔 수 있으므로
    (위조 가능) 전달 헤더가 하나라도 있으면 무조건 외부 요청으로 본다.
    """
    client = request.client
    if not client or client.host not in _LOOPBACK_HOSTS:
        return False
    return not any(h in request.headers for h in _FORWARD_HEADERS)


def ensure_db() -> None:
    init_db(settings.admin_username)


def get_admin_display_name(username: str | None = None) -> str:
    uname = username or settings.admin_username
    ensure_db()
    with get_connection() as conn:
        row = conn.execute(
            "SELECT display_name FROM admin WHERE username = ?",
            (uname,),
        ).fetchone()
    if not row:
        return DEFAULT_ADMIN_DISPLAY_NAME
    display_name = row["display_name"]
    if display_name and str(display_name).strip():
        return str(display_name).strip()
    return DEFAULT_ADMIN_DISPLAY_NAME


def _profile_filename(username: str, ext: str) -> str:
    safe = "".join(c for c in username if c.isalnum() or c in "-_") or "admin"
    return f"{safe}{ext}"


def get_admin_profile_image(username: str | None = None) -> str | None:
    uname = username or settings.admin_username
    ensure_db()
    with get_connection() as conn:
        row = conn.execute(
            "SELECT profile_image FROM admin WHERE username = ?",
            (uname,),
        ).fetchone()
    if not row or not row["profile_image"]:
        return None
    filename = str(row["profile_image"]).strip()
    if not filename:
        return None
    path = PROFILE_DIR / filename
    return filename if path.is_file() else None


def get_profile_image_url(username: str | None = None) -> str | None:
    filename = get_admin_profile_image(username)
    if not filename:
        return None
    path = PROFILE_DIR / filename
    version = int(path.stat().st_mtime)
    return f"/api/auth/profile/image?v={version}"


def update_admin_display_name(display_name: str, username: str | None = None) -> str:
    uname = username or settings.admin_username
    name = display_name.strip()
    if not name:
        raise ValueError("관리자명을 입력해 주세요.")
    ensure_db()
    now = datetime.now(timezone.utc).isoformat()
    with get_connection() as conn:
        conn.execute(
            """
            UPDATE admin
            SET display_name = ?, updated_at = ?
            WHERE username = ?
            """,
            (name, now, uname),
        )
    return name


def _remove_profile_files(username: str) -> None:
    safe = "".join(c for c in username if c.isalnum() or c in "-_") or "admin"
    if not PROFILE_DIR.is_dir():
        return
    for path in PROFILE_DIR.glob(f"{safe}.*"):
        if path.suffix.lower() in ALLOWED_PROFILE_EXTENSIONS:
            path.unlink(missing_ok=True)


def save_admin_profile_image(
    content: bytes, original_filename: str, username: str | None = None
) -> str:
    uname = username or settings.admin_username
    if len(content) > MAX_PROFILE_IMAGE_BYTES:
        raise ValueError("프로필 이미지는 5MB 이하여야 합니다.")
    ext = Path(original_filename).suffix.lower()
    if ext not in ALLOWED_PROFILE_EXTENSIONS:
        raise ValueError("jpg, png, webp, gif 이미지만 업로드할 수 있습니다.")

    PROFILE_DIR.mkdir(parents=True, exist_ok=True)
    filename = _profile_filename(uname, ext)
    _remove_profile_files(uname)
    (PROFILE_DIR / filename).write_bytes(content)

    now = datetime.now(timezone.utc).isoformat()
    with get_connection() as conn:
        conn.execute(
            """
            UPDATE admin
            SET profile_image = ?, updated_at = ?
            WHERE username = ?
            """,
            (filename, now, uname),
        )
    return filename


def delete_admin_profile_image(username: str | None = None) -> None:
    uname = username or settings.admin_username
    _remove_profile_files(uname)
    now = datetime.now(timezone.utc).isoformat()
    with get_connection() as conn:
        conn.execute(
            """
            UPDATE admin
            SET profile_image = NULL, updated_at = ?
            WHERE username = ?
            """,
            (now, uname),
        )


def get_admin_profile_image_path(username: str | None = None) -> Path | None:
    filename = get_admin_profile_image(username)
    if not filename:
        return None
    return PROFILE_DIR / filename


def is_password_configured() -> bool:
    ensure_db()
    with get_connection() as conn:
        row = conn.execute(
            "SELECT password_hash FROM admin WHERE username = ?",
            (settings.admin_username,),
        ).fetchone()
    if not row:
        return False
    password_hash = row["password_hash"]
    if not password_hash or not str(password_hash).strip():
        return False
    # bcrypt 해시만 유효한 설정으로 인정
    stored = str(password_hash).strip()
    return stored.startswith("$2") and len(stored) >= 60


def hash_password(password: str) -> str:
    return bcrypt.hashpw(password.encode("utf-8"), bcrypt.gensalt()).decode("utf-8")


def verify_password(password: str, password_hash: str) -> bool:
    try:
        return bcrypt.checkpw(password.encode("utf-8"), password_hash.encode("utf-8"))
    except ValueError:
        return False


def set_admin_password(password: str) -> None:
    ensure_db()
    now = datetime.now(timezone.utc).isoformat()
    password_hash = hash_password(password)
    with get_connection() as conn:
        conn.execute(
            """
            UPDATE admin
            SET password_hash = ?, updated_at = ?
            WHERE username = ?
            """,
            (password_hash, now, settings.admin_username),
        )


def change_admin_password(current_password: str, new_password: str) -> bool:
    if not authenticate(settings.admin_username, current_password):
        return False
    set_admin_password(new_password)
    return True


def authenticate(username: str, password: str) -> bool:
    ensure_db()
    with get_connection() as conn:
        row = conn.execute(
            "SELECT password_hash FROM admin WHERE username = ?",
            (username,),
        ).fetchone()
    if not row or not row["password_hash"]:
        return False
    return verify_password(password, row["password_hash"])


def create_session(username: str, *, remember: bool) -> tuple[str, datetime]:
    token = secrets.token_urlsafe(32)
    if remember:
        expires_at = datetime.now(timezone.utc) + timedelta(days=REMEMBER_DAYS)
    else:
        expires_at = datetime.now(timezone.utc) + timedelta(hours=SESSION_HOURS)
    now = datetime.now(timezone.utc).isoformat()
    with get_connection() as conn:
        conn.execute(
            """
            INSERT INTO sessions (token, username, expires_at, remember, created_at)
            VALUES (?, ?, ?, ?, ?)
            """,
            (token, username, expires_at.isoformat(), int(remember), now),
        )
    return token, expires_at


def get_session_user(token: str | None) -> str | None:
    if not token:
        return None
    ensure_db()
    now = datetime.now(timezone.utc)
    with get_connection() as conn:
        row = conn.execute(
            "SELECT username, expires_at FROM sessions WHERE token = ?",
            (token,),
        ).fetchone()
        if not row:
            return None
        expires_at = datetime.fromisoformat(row["expires_at"])
        if expires_at.tzinfo is None:
            expires_at = expires_at.replace(tzinfo=timezone.utc)
        if expires_at <= now:
            conn.execute("DELETE FROM sessions WHERE token = ?", (token,))
            return None
        return row["username"]


def delete_session(token: str | None) -> None:
    if not token:
        return
    with get_connection() as conn:
        conn.execute("DELETE FROM sessions WHERE token = ?", (token,))


def purge_expired_sessions() -> None:
    now = datetime.now(timezone.utc).isoformat()
    with get_connection() as conn:
        conn.execute("DELETE FROM sessions WHERE expires_at <= ?", (now,))
