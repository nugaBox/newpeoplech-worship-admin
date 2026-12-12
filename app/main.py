"""FastAPI 엔트리포인트."""

import json
import logging
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.responses import FileResponse, HTMLResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from uvicorn.middleware.proxy_headers import ProxyHeadersMiddleware

from app.auth_middleware import AuthMiddleware
from app.auth_service import ensure_db, get_profile_image_url, is_password_configured
from app.config import settings as app_settings
from app.logging_setup import setup_logging
from app.routers import automation, auth, broadcast, bulletin, favorites, music, outlines, photos, quick_start, scripture, sermon_automation, sermons, server, settings, system
from app.server_control import mark_server_started
from app.bible_metadata import ensure_bible_metadata_ready, get_all_structure, sync_bible_metadata_from_csv
from app.engines import sermon_index
from app.engines.scripture import ScriptureError, load_bible_index
from app.path_settings import get_resolved_path, init_path_db

ROOT_DIR = Path(__file__).resolve().parent.parent
FAVICON_DIR = ROOT_DIR / "static" / "images" / "favicon"
FAVICON_ICO = FAVICON_DIR / "favicon.ico"


@asynccontextmanager
async def lifespan(app: FastAPI):
    setup_logging()
    ensure_db()
    init_path_db()
    try:
        csv_path = get_resolved_path("bible_nkrv_csv")
        load_bible_index(csv_path)
        row_count = sync_bible_metadata_from_csv(csv_path)
        logging.getLogger(__name__).info("성경 장·절 메타 %s행 동기화", row_count)
    except ScriptureError as exc:
        logging.getLogger(__name__).warning("성경 데이터 로드 실패: %s", exc)
    sermon_index.start_background()
    mark_server_started()
    yield
    sermon_index.stop_background()


app = FastAPI(
    title="광주새백성교회 예배 준비실",
    description="주보/PPT 생성 로컬 웹서비스",
    version="0.2.0",
    lifespan=lifespan,
)

if app_settings.trust_proxy_headers:
    app.add_middleware(
        ProxyHeadersMiddleware,
        trusted_hosts=app_settings.forwarded_allow_ips,
    )

app.add_middleware(AuthMiddleware)

app.include_router(auth.router)
app.include_router(automation.router)
app.include_router(sermon_automation.router)
app.include_router(sermons.router)
app.include_router(bulletin.router)
app.include_router(settings.router)
app.include_router(server.router)
app.include_router(favorites.router)
app.include_router(quick_start.router)
app.include_router(broadcast.router)
app.include_router(scripture.router)
app.include_router(outlines.router)
app.include_router(system.router)
app.include_router(photos.router)
app.include_router(music.router)

static_dir = ROOT_DIR / "static"
templates_dir = ROOT_DIR / "templates"

app.mount("/static", StaticFiles(directory=static_dir), name="static")
templates = Jinja2Templates(directory=str(templates_dir))


def _page(request: Request, name: str, title: str, nav: str) -> HTMLResponse:
    username = getattr(request.state, "user", None)
    return templates.TemplateResponse(
        request=request,
        name=name,
        context={
            "page_title": title,
            "active_nav": nav,
            "current_user": getattr(request.state, "display_name", None),
            "profile_url": get_profile_image_url(username) if username else None,
        },
    )


@app.get("/login", response_class=HTMLResponse)
async def login_page(request: Request) -> HTMLResponse:
    password_configured = is_password_configured()
    # 비밀번호가 없으면 자동 로그인 상태라도 설정 화면을 보여준다 (외부 접속용 비밀번호 설정 경로)
    if getattr(request.state, "user", None) and password_configured:
        next_url = request.query_params.get("next", "/")
        return RedirectResponse(url=next_url, status_code=302)
    return templates.TemplateResponse(
        request=request,
        name="login.html",
        context={
            "password_configured": password_configured,
            "username": app_settings.admin_username,
        },
    )


@app.get("/", response_class=HTMLResponse)
async def home(request: Request) -> HTMLResponse:
    scripture_structure_json = "{}"
    try:
        csv_path = get_resolved_path("bible_nkrv_csv")
        ensure_bible_metadata_ready(csv_path)
        scripture_structure_json = json.dumps(
            get_all_structure(), ensure_ascii=False, separators=(",", ":")
        )
    except ScriptureError as exc:
        logging.getLogger(__name__).warning("홈 성경 구조 로드 실패: %s", exc)

    username = getattr(request.state, "user", None)
    return templates.TemplateResponse(
        request=request,
        name="home.html",
        context={
            "page_title": "홈",
            "active_nav": "home",
            "current_user": getattr(request.state, "display_name", None),
            "profile_url": get_profile_image_url(username) if username else None,
            "scripture_structure_json": scripture_structure_json,
        },
    )


@app.get("/worship", response_class=HTMLResponse)
async def worship_page(request: Request) -> HTMLResponse:
    return _page(request, "worship.html", "예배 관리", "worship")


@app.get("/outline", response_class=HTMLResponse)
async def outline_page(request: Request) -> HTMLResponse:
    return _page(request, "outline.html", "목차 관리", "outline")


@app.get("/photos", response_class=HTMLResponse)
async def photos_page(request: Request) -> HTMLResponse:
    return _page(request, "photos.html", "교회 사진 관리", "photos")


@app.get("/sermons", response_class=HTMLResponse)
async def sermons_page(request: Request) -> HTMLResponse:
    return _page(request, "sermons.html", "설교 원고", "sermons")


SECTION_CONFIG_DIR = ROOT_DIR / "app" / "section_config"
# 대시보드 "이번 주 순서"에서 바로 켤 수 있는 구역 타입
DASHBOARD_RUNNABLE_TYPES = {"hymn_lib", "responsive_lib", "scripture"}
# 주일찬양예배는 구역 순서가 미확정(PROJECT §10)이라 sunday_praise.json 이 생기기 전까지
# 대시보드 전용 임시 설정(sunday_praise_dashboard.json)을 쓴다.
DASHBOARD_PRAISE_CONFIGS = ("sunday_praise.json", "sunday_praise_dashboard.json")


def _dashboard_items_from_config(name: str) -> list[dict[str, str]] | None:
    path = SECTION_CONFIG_DIR / name
    if not path.is_file():
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        logging.getLogger(__name__).warning("구역 설정 읽기 실패 %s: %s", path, exc)
        return None
    items: list[dict[str, str]] = []
    for section in data.get("sections", []):
        if section.get("type") not in DASHBOARD_RUNNABLE_TYPES or not section.get("field"):
            continue
        # label 이 있으면 그대로, 없으면 "[[찬송2]]" → "찬송" (템플릿 자리 번호는 화면에서 뺀다)
        label = str(section.get("label") or "").strip() or (
            str(section.get("marker", "")).strip("[]").rstrip("0123456789") or section["field"]
        )
        items.append({"field": section["field"], "type": section["type"], "label": label})
    return items


@app.get("/dashboard", response_class=HTMLResponse)
async def dashboard_page(request: Request) -> HTMLResponse:
    """예배 중 실행용 작은 대시보드 (사이드바 없는 단독 화면, 843×330 기준)."""
    praise_items: list[dict[str, str]] = []
    for name in DASHBOARD_PRAISE_CONFIGS:
        items = _dashboard_items_from_config(name)
        if items:
            praise_items = items
            break
    groups = [
        {"key": "day", "label": "낮 예배", "items": _dashboard_items_from_config("sunday_day.json") or []},
        {"key": "praise", "label": "찬양 예배", "items": praise_items},
    ]
    return templates.TemplateResponse(
        request=request,
        name="dashboard.html",
        context={
            "page_title": "예배 대시보드",
            "order_groups_json": json.dumps(groups, ensure_ascii=False),
        },
    )


@app.get("/settings")
async def settings_redirect() -> RedirectResponse:
    return RedirectResponse(url="/", status_code=302)


@app.get("/favicon.ico", include_in_schema=False)
async def favicon() -> FileResponse:
    return FileResponse(FAVICON_ICO, media_type="image/x-icon")


@app.get("/health")
async def health() -> dict[str, str]:
    return {"status": "ok", "version": app.version}


@app.get("/control", response_class=HTMLResponse)
async def control_page() -> HTMLResponse:
    """템플릿 오류 시에도 접근 가능한 최소 서버 제어 화면."""
    return HTMLResponse(
        """<!DOCTYPE html>
<html lang="ko">
<head>
  <meta charset="UTF-8">
  <meta name="viewport" content="width=device-width,initial-scale=1">
  <meta name="theme-color" content="#10A37F">
  <title>광주새백성교회 예배 준비실</title>
  <link rel="icon" href="/static/images/favicon/favicon.ico" sizes="any">
  <link rel="icon" href="/static/images/favicon/favicon.svg" type="image/svg+xml">
  <link rel="icon" type="image/png" href="/static/images/favicon/favicon-96x96.png" sizes="96x96">
  <style>
    body { font-family: system-ui, sans-serif; max-width: 480px; margin: 48px auto; padding: 0 16px; }
    h1 { font-size: 1.25rem; }
    .status { color: #555; margin: 12px 0 20px; }
    button { margin-right: 8px; margin-bottom: 8px; padding: 8px 14px; cursor: pointer; }
    .danger { color: #b42318; border-color: #b42318; }
    #msg { margin-top: 16px; font-size: 14px; color: #333; }
  </style>
</head>
<body>
  <h1>서버 제어</h1>
  <div class="status" id="status">상태 확인 중...</div>
  <button type="button" id="btn-restart">재시작</button>
  <button type="button" id="btn-stop" class="danger">중지</button>
  <button type="button" onclick="location.href='/'">홈으로</button>
  <div id="msg"></div>
  <script>
    const msg = (t) => { document.getElementById("msg").textContent = t; };
    async function refresh() {
      const el = document.getElementById("status");
      try {
        const r = await fetch("/api/server/status");
        if (!r.ok) throw new Error("status " + r.status);
        const d = await r.json();
        el.textContent = d.mode_label + " · " + d.url + " · 가동 " + d.uptime_seconds + "초";
      } catch {
        el.textContent = "서버 API에 연결할 수 없습니다. 구버전이거나 중지된 상태일 수 있습니다.";
      }
    }
    document.getElementById("btn-restart").onclick = async () => {
      if (!confirm("서버를 재시작합니다. 잠시 연결이 끊깁니다.")) return;
      msg("재시작 중...");
      await fetch("/api/server/restart", { method: "POST" });
      for (let i = 0; i < 30; i++) {
        await new Promise((r) => setTimeout(r, 1000));
        try {
          await fetch("/api/server/status");
          msg("재시작 완료. 홈으로 이동합니다.");
          location.href = "/";
          return;
        } catch {}
      }
      msg("재시작 대기 시간 초과. 페이지를 새로고침하세요.");
    };
    document.getElementById("btn-stop").onclick = async () => {
      if (!confirm("서버를 중지합니다. 터미널에서 python start.py 로 다시 켜야 합니다.")) return;
      msg("중지 중...");
      await fetch("/api/server/stop", { method: "POST" });
      msg("서버가 중지되었습니다.");
      document.getElementById("status").textContent = "중지됨";
    };
    refresh();
  </script>
</body>
</html>"""
    )
