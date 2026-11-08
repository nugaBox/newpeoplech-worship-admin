"""관리자 로그인 API."""

from __future__ import annotations

from datetime import datetime

from fastapi import APIRouter, File, HTTPException, Request, Response, UploadFile
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field

from app.auth_service import (
    SESSION_COOKIE,
    authenticate,
    change_admin_password,
    create_session,
    delete_admin_profile_image,
    delete_session,
    get_admin_display_name,
    get_admin_profile_image_path,
    get_profile_image_url,
    is_local_direct_request,
    is_password_configured,
    save_admin_profile_image,
    set_admin_password,
    update_admin_display_name,
)
from app.config import settings

router = APIRouter(prefix="/api/auth", tags=["auth"])


class AuthStatusResponse(BaseModel):
    password_configured: bool
    username: str


class SetupPasswordRequest(BaseModel):
    password: str = Field(min_length=4, max_length=128)
    password_confirm: str = Field(min_length=4, max_length=128)


class LoginRequest(BaseModel):
    username: str = Field(min_length=1, max_length=64)
    password: str = Field(min_length=1, max_length=128)
    remember: bool = False


class AuthUserResponse(BaseModel):
    username: str
    display_name: str
    profile_url: str | None = None


def _auth_user_response(username: str) -> AuthUserResponse:
    return AuthUserResponse(
        username=username,
        display_name=get_admin_display_name(username),
        profile_url=get_profile_image_url(username),
    )


class UpdateProfileRequest(BaseModel):
    display_name: str = Field(min_length=1, max_length=32)


class ChangePasswordRequest(BaseModel):
    current_password: str = Field(min_length=1, max_length=128)
    new_password: str = Field(min_length=4, max_length=128)
    new_password_confirm: str = Field(min_length=4, max_length=128)


class MessageResponse(BaseModel):
    message: str


def _set_session_cookie(response: Response, token: str, expires_at: datetime) -> None:
    response.set_cookie(
        key=SESSION_COOKIE,
        value=token,
        httponly=True,
        samesite="lax",
        secure=settings.cookie_secure,
        expires=expires_at,
        path="/",
    )


def _clear_session_cookie(response: Response) -> None:
    response.delete_cookie(key=SESSION_COOKIE, path="/")


@router.get("/status", response_model=AuthStatusResponse)
async def auth_status() -> AuthStatusResponse:
    return AuthStatusResponse(
        password_configured=is_password_configured(),
        username=settings.admin_username,
    )


@router.post("/setup", response_model=AuthUserResponse)
async def setup_password(
    body: SetupPasswordRequest, request: Request, response: Response
) -> AuthUserResponse:
    if is_password_configured():
        raise HTTPException(status_code=400, detail="이미 관리자 비밀번호가 설정되어 있습니다.")
    # 비밀번호가 비어 있을 때 외부(프록시 경유)에서 먼저 설정해 계정을 가로채지 못하게 한다
    if not is_local_direct_request(request):
        raise HTTPException(
            status_code=403,
            detail="관리자 비밀번호는 예배 준비실 PC에서 http://localhost 로 접속해 설정해 주세요.",
        )
    if body.password != body.password_confirm:
        raise HTTPException(status_code=400, detail="비밀번호 확인이 일치하지 않습니다.")

    set_admin_password(body.password)
    token, expires_at = create_session(settings.admin_username, remember=True)
    _set_session_cookie(response, token, expires_at)
    return _auth_user_response(settings.admin_username)


@router.post("/login", response_model=AuthUserResponse)
async def login(body: LoginRequest, response: Response) -> AuthUserResponse:
    if not is_password_configured():
        raise HTTPException(status_code=400, detail="먼저 관리자 비밀번호를 설정해 주세요.")
    if body.username != settings.admin_username:
        raise HTTPException(status_code=401, detail="아이디 또는 비밀번호가 올바르지 않습니다.")
    if not authenticate(body.username, body.password):
        raise HTTPException(status_code=401, detail="아이디 또는 비밀번호가 올바르지 않습니다.")

    token, expires_at = create_session(body.username, remember=body.remember)
    _set_session_cookie(response, token, expires_at)
    return _auth_user_response(body.username)


@router.post("/logout")
async def logout(request: Request, response: Response) -> dict[str, str]:
    delete_session(request.cookies.get(SESSION_COOKIE))
    _clear_session_cookie(response)
    return {"message": "로그아웃되었습니다."}


@router.get("/me", response_model=AuthUserResponse)
async def current_user(request: Request) -> AuthUserResponse:
    user = getattr(request.state, "user", None)
    if not user:
        raise HTTPException(status_code=401, detail="로그인이 필요합니다.")
    return _auth_user_response(user)


@router.put("/profile", response_model=AuthUserResponse)
async def update_profile(body: UpdateProfileRequest, request: Request) -> AuthUserResponse:
    user = getattr(request.state, "user", None)
    if not user:
        raise HTTPException(status_code=401, detail="로그인이 필요합니다.")
    try:
        update_admin_display_name(body.display_name, user)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return _auth_user_response(user)


@router.post("/profile/image", response_model=AuthUserResponse)
async def upload_profile_image(
    request: Request,
    file: UploadFile = File(...),
) -> AuthUserResponse:
    user = getattr(request.state, "user", None)
    if not user:
        raise HTTPException(status_code=401, detail="로그인이 필요합니다.")
    if not file.filename:
        raise HTTPException(status_code=400, detail="이미지 파일을 선택해 주세요.")
    content = await file.read()
    try:
        save_admin_profile_image(content, file.filename, user)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return _auth_user_response(user)


@router.delete("/profile/image", response_model=AuthUserResponse)
async def remove_profile_image(request: Request) -> AuthUserResponse:
    user = getattr(request.state, "user", None)
    if not user:
        raise HTTPException(status_code=401, detail="로그인이 필요합니다.")
    delete_admin_profile_image(user)
    return _auth_user_response(user)


@router.get("/profile/image")
async def profile_image(request: Request) -> FileResponse:
    user = getattr(request.state, "user", None)
    if not user:
        raise HTTPException(status_code=401, detail="로그인이 필요합니다.")
    path = get_admin_profile_image_path(user)
    if not path:
        raise HTTPException(status_code=404, detail="프로필 이미지가 없습니다.")
    media = {
        ".jpg": "image/jpeg",
        ".jpeg": "image/jpeg",
        ".png": "image/png",
        ".webp": "image/webp",
        ".gif": "image/gif",
    }
    return FileResponse(
        path,
        media_type=media.get(path.suffix.lower(), "application/octet-stream"),
        headers={"Cache-Control": "private, max-age=3600"},
    )


@router.post("/password", response_model=MessageResponse)
async def change_password(
    body: ChangePasswordRequest, request: Request
) -> MessageResponse:
    user = getattr(request.state, "user", None)
    if not user:
        raise HTTPException(status_code=401, detail="로그인이 필요합니다.")
    if not is_password_configured():
        raise HTTPException(status_code=400, detail="관리자 비밀번호가 설정되어 있지 않습니다.")
    if body.new_password != body.new_password_confirm:
        raise HTTPException(status_code=400, detail="새 비밀번호 확인이 일치하지 않습니다.")
    if not change_admin_password(body.current_password, body.new_password):
        raise HTTPException(status_code=400, detail="현재 비밀번호가 올바르지 않습니다.")
    return MessageResponse(message="비밀번호가 변경되었습니다.")
