"""예배 대시보드(/dashboard) 전용 API — 이번 주 예배 PPT·설교목차·예배준비폴더 열기, 바로가기 링크,
버튼 모음(찬양·광고·디자인 폴더, YouTube Music 앱), 메모.

예배 PPT는 예배 PPT 만들기(scripts/build_worship_ppt.py)가 덮어쓰는 작업 덱을 연다
(worship_ppt.resolve_services — 목차의 R_A_예배명/R_B_예배명에 따라 절기·헌신예배 덱이면 그 덱).
설교목차는 방송 폴더(BROADCAST_OUTLINE_DIR)의 설교목차-주일낮예배.pptx·설교목차-주일찬양예배.pptx.
예배준비폴더는 그 주 설교 영상 폴더(<SERMON_VIDEO_ROOT>/YYYY/YYYYMMDD, sermon_files.week_dir) — 탐색기로 연다.
경로는 서버에서만 정한다 — 화면에서는 종류(kind)만 받는다.
"""

from __future__ import annotations

import logging
import os
import threading
from datetime import date, datetime
from pathlib import Path
from typing import Literal

from fastapi import APIRouter, HTTPException
from fastapi.concurrency import run_in_threadpool
from pydantic import BaseModel, Field

from app.config import settings
from app.engines import bulletin_intake as BI
from app.engines import sermon_files as SF
from app.engines import worship_ppt as W
from app.engines.local_runner import open_path, open_url
from app.engines.obs_scenes import this_sunday
from app.path_settings import PATH_DEFINITIONS, get_resolved_path, path_exists
from app.routers import outlines as outlines_router

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/dashboard", tags=["dashboard"])

DeckKind = Literal["day", "day_outline", "praise", "praise_outline", "week_folder"]
DECK_LABELS: dict[str, str] = {
    "day": "낮예배 PPT",
    "day_outline": "낮예배 목차",
    "praise": "오후예배 PPT",
    "praise_outline": "오후예배 목차",
    "week_folder": "예배준비폴더",
}

# 머리줄 '바로가기' — 기본 브라우저(로그인된 프로필)로 연다. 화면은 key만 보낸다.
LINKS: dict[str, tuple[str, str]] = {
    "bible": ("성경본문", "https://www.godpia.com/read/reading.asp"),
    "streaming": ("스트리밍", "https://studio.youtube.com/channel/UCcYl3cTLuwQkMkybPaM8R0w/livestreaming"),
    "homepage_admin": ("홈페이지 관리자", "http://www.newpeoplech.com/siiru/"),
}

# 찬양 섹션(찬양 PPT·찬양 순서·찬양 자료)·오른쪽 버튼 모음(광고 PPT·디자인)·음악줄 'Music' — 경로는 설정(경로 관리 '대시보드 바로가기')에서 정한다.
# 화면은 key만 보낸다. 폴더는 탐색기로, 실행 파일은 그대로 실행한다.
SHORTCUTS: dict[str, tuple[str, str]] = {
    "praise_ppt": ("찬양 PPT", "dash_praise_ppt_dir"),
    "praise_order": ("찬양 순서", "dash_praise_order_dir"),
    "praise_root": ("찬양 자료", "dash_praise_root_dir"),
    "notice_ppt": ("광고 PPT", "dash_notice_ppt_dir"),
    "design": ("디자인", "dash_design_dir"),
    "ytmusic": ("YouTube Music", "ytmusic_exe"),
}

MEMO_FILE = Path(__file__).resolve().parent.parent / "data" / "dashboard-memo.txt"
MEMO_MAX_CHARS = 10_000
DEFAULT_MEMO = (
    "[PTZ카메라 프리셋]\n"
    "1 : 강대상 정면 / 2 : 성찬식 풀샷 / 3 : 정면 풀샷 /\n"
    "4 : 찬양팀 / 5 : 소강대상 / 6 : 성찬식 목사님"
)
_memo_lock = threading.Lock()


# ──────────────────────────────────────────────────────────────
# 이번 주 덱 찾기
# ──────────────────────────────────────────────────────────────

class DeckFile(BaseModel):
    kind: DeckKind
    label: str
    file_name: str = ""
    path: str = ""
    exists: bool = False
    note: str = ""  # 없을 때 이유, 또는 지난주 덱일 수 있다는 안내


class DeckStatus(BaseModel):
    sunday: str
    outline_id: str = ""
    outline_title: str = ""
    items: list[DeckFile]


class OpenDeckRequest(BaseModel):
    kind: DeckKind
    outline_id: str | None = Field(default=None, max_length=64)


class OpenDeckResult(BaseModel):
    success: bool
    message: str
    file_name: str = ""


def _week(outline_id: str | None) -> tuple[date, dict | None]:
    """고른 목차(없으면 이번 주일 날짜의 목차)와 그 주일."""
    outlines = outlines_router._load().get("outlines", [])
    if outline_id:
        found = next((o for o in outlines if o.get("id") == outline_id), None)
        if found is None:
            raise HTTPException(status_code=404, detail="고른 목차를 찾을 수 없습니다. 목차를 다시 불러오세요.")
        d = BI.parse_korean_date(found.get("date") or found.get("title") or found.get("fields", {}).get("F_날짜", ""))
        return d or this_sunday(), found
    sunday = this_sunday()
    found = next((o for o in outlines
                  if BI.parse_korean_date(o.get("date") or o.get("title") or "") == sunday), None)
    return sunday, found


def _deck_item(kind: DeckKind, plan: W.ServicePlan | None, error: str, sunday: date) -> DeckFile:
    item = DeckFile(kind=kind, label=DECK_LABELS[kind])
    if plan is None:
        item.note = error or "예배 PPT 덱을 정하지 못했습니다."
        return item
    deck = plan.deck
    item.file_name, item.path = deck.name, str(deck)
    if not deck.exists():  # 새해 첫 주·절기/헌신 덱 — 이번 주 덱을 아직 만들지 않았다(템플릿은 열지 않는다)
        item.note = f"{deck.name}을 아직 만들지 않았습니다 — 예배 PPT 만들기(주보 마무리)를 먼저 하세요."
        return item
    item.exists = True
    try:
        got = W.deck_date(deck, W.load_config(plan.kind))
    except Exception as exc:  # noqa: BLE001 — 날짜 확인은 참고용
        logger.info("덱 날짜 확인 실패 %s: %s", deck, exc)
        got = None
    if got and got != (sunday.year, sunday.month, sunday.day):
        item.note = (f"덱 첫 장 날짜가 {got[0]}-{got[1]:02d}-{got[2]:02d}입니다 — "
                     f"{sunday:%Y-%m-%d} 예배 PPT를 아직 안 만들었을 수 있습니다.")
    return item


def _outline_item(kind: DeckKind, file_name: str) -> DeckFile:
    item = DeckFile(kind=kind, label=DECK_LABELS[kind], file_name=file_name)
    folder = (settings.broadcast_outline_dir or "").strip()
    if not folder:
        item.note = "방송 설교목차 폴더(BROADCAST_OUTLINE_DIR) 설정이 비어 있습니다."
        return item
    target = Path(folder) / file_name
    item.path = str(target)
    if not Path(folder).is_dir():
        item.note = f"방송 설교목차 폴더를 찾을 수 없습니다: {folder}"
    elif not target.is_file():
        item.note = f"방송 폴더에 {file_name}이 없습니다: {folder}"
    else:
        item.exists = True
    return item


def _week_folder_item(sunday: date) -> DeckFile:
    """그 주 설교 영상 폴더 <SERMON_VIDEO_ROOT>/YYYY/YYYYMMDD — 없으면 만들지 않고 안내만."""
    folder = SF.week_dir(sunday)
    item = DeckFile(kind="week_folder", label=DECK_LABELS["week_folder"], file_name=folder.name, path=str(folder))
    if folder.is_dir():
        item.exists = True
    else:
        item.note = f"이번 주 폴더({folder})가 아직 없습니다."
    return item


def _status(outline_id: str | None) -> DeckStatus:
    sunday, outline = _week(outline_id)
    fields = (outline or {}).get("fields", {}) or {}
    plans: dict[str, W.ServicePlan] = {}
    error = ""
    try:
        plans = W.resolve_services(fields, sunday)
    except Exception as exc:  # noqa: BLE001 — 덱이 여러 개 등. 그대로 보여 준다
        logger.warning("대시보드 예배 덱 찾기 실패: %s", exc)
        error = str(exc) or "예배 PPT 덱을 찾지 못했습니다."
    items = [
        _deck_item("day", plans.get("day"), error, sunday),
        _outline_item("day_outline", settings.broadcast_outline_day),
        _deck_item("praise", plans.get("praise"), error, sunday),
        _outline_item("praise_outline", settings.broadcast_outline_praise),
        _week_folder_item(sunday),
    ]
    return DeckStatus(sunday=sunday.isoformat(), outline_id=(outline or {}).get("id", ""),
                      outline_title=(outline or {}).get("title", ""), items=items)


@router.get("/decks", response_model=DeckStatus)
async def deck_status(outline_id: str | None = None) -> DeckStatus:
    """이번 주(또는 고른 목차 주) 예배 PPT·설교목차 파일 — 열지 않고 경로만 본다."""
    return await run_in_threadpool(_status, outline_id)


@router.post("/open-deck", response_model=OpenDeckResult)
async def open_deck(body: OpenDeckRequest) -> OpenDeckResult:
    status = await run_in_threadpool(_status, body.outline_id)
    item = next(i for i in status.items if i.kind == body.kind)
    if not item.exists:
        raise HTTPException(status_code=404, detail=f"{item.label}을(를) 열 수 없습니다 — {item.note}")
    try:
        await run_in_threadpool(open_path, Path(item.path))
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=f"{item.label}이(가) 없습니다: {item.path}") from exc
    except Exception as exc:  # noqa: BLE001 — 실행 오류는 화면에 그대로, 서버는 계속
        logger.exception("대시보드 덱 열기 실패: %s", item.path)
        raise HTTPException(status_code=500, detail=f"{item.label}을(를) 열지 못했습니다: {exc}") from exc
    return OpenDeckResult(success=True, message=f"{item.label}을(를) 열었습니다: {item.file_name}",
                          file_name=item.file_name)


# ──────────────────────────────────────────────────────────────
# 바로가기 링크
# ──────────────────────────────────────────────────────────────

class LinkItem(BaseModel):
    key: str
    label: str
    url: str


class OpenLinkRequest(BaseModel):
    key: str = Field(max_length=40)


@router.get("/links", response_model=list[LinkItem])
async def list_links() -> list[LinkItem]:
    return [LinkItem(key=k, label=label, url=url) for k, (label, url) in LINKS.items()]


@router.post("/open-link", response_model=OpenDeckResult)
async def open_link(body: OpenLinkRequest) -> OpenDeckResult:
    if body.key not in LINKS:
        raise HTTPException(status_code=404, detail=f"알 수 없는 바로가기입니다: {body.key}")
    label, url = LINKS[body.key]
    try:
        await run_in_threadpool(open_url, url)
    except Exception as exc:  # noqa: BLE001 — 실행 오류는 화면에 그대로, 서버는 계속
        logger.exception("대시보드 바로가기 열기 실패: %s", url)
        raise HTTPException(status_code=500, detail=f"{label}을(를) 열지 못했습니다: {exc}") from exc
    return OpenDeckResult(success=True, message=f"{label}을(를) 브라우저로 열었습니다.", file_name="")


# ──────────────────────────────────────────────────────────────
# 버튼 모음 (찬양 PPT·찬양 순서·광고 PPT·디자인 폴더, YouTube Music 앱)
# ──────────────────────────────────────────────────────────────

class ShortcutItem(BaseModel):
    key: str
    label: str
    path: str
    kind: Literal["file", "dir"]
    exists: bool


class OpenShortcutRequest(BaseModel):
    key: str = Field(max_length=40)


def _shortcut(key: str) -> ShortcutItem:
    label, path_key = SHORTCUTS[key]
    path = get_resolved_path(path_key)
    kind = PATH_DEFINITIONS[path_key]["kind"]
    return ShortcutItem(key=key, label=label, path=str(path), kind=kind, exists=path_exists(path_key, path))


@router.get("/shortcuts", response_model=list[ShortcutItem])
async def list_shortcuts() -> list[ShortcutItem]:
    """버튼 모음 경로와 있는지 여부 (네트워크 드라이브는 확인이 느릴 수 있어 스레드에서)."""
    return await run_in_threadpool(lambda: [_shortcut(k) for k in SHORTCUTS])


@router.post("/open-shortcut", response_model=OpenDeckResult)
async def open_shortcut(body: OpenShortcutRequest) -> OpenDeckResult:
    if body.key not in SHORTCUTS:
        raise HTTPException(status_code=404, detail=f"알 수 없는 버튼입니다: {body.key}")
    item = await run_in_threadpool(_shortcut, body.key)
    what = "폴더" if item.kind == "dir" else "실행 파일"
    if not item.exists:
        raise HTTPException(status_code=404, detail=f"{item.label} {what}이(가) 없습니다: {item.path} "
                                                    f"— 설정 > 경로 관리 '대시보드 바로가기'에서 바꿀 수 있습니다.")
    try:
        await run_in_threadpool(open_path, Path(item.path))
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=f"{item.label} {what}이(가) 없습니다: {item.path}") from exc
    except Exception as exc:  # noqa: BLE001 — 실행 오류는 화면에 그대로, 서버는 계속
        logger.exception("대시보드 버튼 열기 실패: %s", item.path)
        raise HTTPException(status_code=500, detail=f"{item.label}을(를) 열지 못했습니다: {exc}") from exc
    verb = "탐색기로 열었습니다" if item.kind == "dir" else "실행했습니다"
    return OpenDeckResult(success=True, message=f"{item.label}을(를) {verb}.", file_name="")


# ──────────────────────────────────────────────────────────────
# 메모 (PTZ 프리셋 등) — 브라우저 프로필이 바뀌어도 남게 서버 파일에 둔다
# ──────────────────────────────────────────────────────────────

class MemoResponse(BaseModel):
    text: str
    saved: bool  # False면 아직 저장한 적 없음(기본 문구)
    updated_at: str = ""


class MemoSaveRequest(BaseModel):
    text: str


def _read_memo() -> MemoResponse:
    if not MEMO_FILE.is_file():
        return MemoResponse(text=DEFAULT_MEMO, saved=False)
    stamp = datetime.fromtimestamp(MEMO_FILE.stat().st_mtime).isoformat(timespec="seconds")
    return MemoResponse(text=MEMO_FILE.read_text(encoding="utf-8"), saved=True, updated_at=stamp)


def _write_memo(text: str) -> MemoResponse:
    text = text.replace("\r\n", "\n")
    with _memo_lock:
        MEMO_FILE.parent.mkdir(parents=True, exist_ok=True)
        tmp = MEMO_FILE.with_name(MEMO_FILE.name + ".tmp")
        tmp.write_text(text, encoding="utf-8", newline="\n")
        os.replace(tmp, MEMO_FILE)
    return _read_memo()


@router.get("/memo", response_model=MemoResponse)
async def get_memo() -> MemoResponse:
    try:
        return await run_in_threadpool(_read_memo)
    except OSError as exc:
        raise HTTPException(status_code=500, detail=f"메모 파일을 읽지 못했습니다({MEMO_FILE}): {exc}") from exc


@router.put("/memo", response_model=MemoResponse)
async def save_memo(body: MemoSaveRequest) -> MemoResponse:
    if len(body.text) > MEMO_MAX_CHARS:
        raise HTTPException(status_code=400, detail=f"메모가 너무 깁니다 — 최대 {MEMO_MAX_CHARS:,}자까지 저장됩니다"
                                                    f"(지금 {len(body.text):,}자).")
    try:
        return await run_in_threadpool(_write_memo, body.text)
    except OSError as exc:
        raise HTTPException(status_code=500, detail=f"메모를 저장하지 못했습니다({MEMO_FILE}): {exc}") from exc
