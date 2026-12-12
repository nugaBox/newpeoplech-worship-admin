"""설교 원고 찾기 API — 관리 화면 '설교 원고'(/sermons)에서 쓴다(로그인 세션 인증).

원고 색인(app/engines/sermon_index)은 문서 첫머리의 제목·본문 표기만 담는다.
원고 본문은 읽어 보여 주지 않고, 파일·폴더를 이 PC에서 여는 것까지만 한다.

    GET  /api/sermons/search?q=&folder=&limit=   → 제목 또는 본문(예: 창 5:1-14)으로 찾기
    GET  /api/sermons/status                     → 색인 상태
    POST /api/sermons/refresh                    → 원고 폴더 다시 훑기(바뀐 파일만)
    POST /api/sermons/open  {path, target}       → 원고 파일 열기 / 들어 있는 폴더 열기
"""

from __future__ import annotations

import logging
from pathlib import Path, PureWindowsPath
from typing import Literal

from fastapi import APIRouter, HTTPException, Query
from fastapi.concurrency import run_in_threadpool
from pydantic import BaseModel, Field

from app.engines import sermon_files as SF
from app.engines import sermon_index as SI
from app.engines.local_runner import open_path, reveal_path
from app.routers.outlines import KoreanValidationRoute
from app.routers.sermon_automation import LibraryRefresh, LibrarySearchResponse, LibraryStatus

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/api/sermons", tags=["sermons"], route_class=KoreanValidationRoute)


class OpenRequest(BaseModel):
    path: str = Field(description="원고 폴더 기준 상대경로(search 결과의 path)")
    target: Literal["file", "folder"] = "file"


class OpenResult(BaseModel):
    success: bool
    message: str


def _err(exc: SF.SermonFileError) -> HTTPException:
    return HTTPException(exc.status, str(exc))


@router.get("/search", response_model=LibrarySearchResponse)
def search(q: str = Query("", description="제목 일부 또는 본문(예: 창 5:1-14, 요 3:16)"),
           folder: str = Query("", description="폴더 이름 일부"),
           limit: int = Query(50, ge=1, le=200)) -> LibrarySearchResponse:
    if not q.strip():
        raise HTTPException(400, "찾을 제목이나 본문을 입력해 주세요.")
    try:
        SI.ensure_built()
    except SF.SermonFileError as exc:
        raise _err(exc) from exc
    except OSError as exc:
        raise HTTPException(503, f"원고 폴더를 읽는 중 오류가 났습니다: {exc}") from exc
    return LibrarySearchResponse(**SI.search(q, "", folder, limit))


@router.get("/status", response_model=LibraryStatus)
def status() -> LibraryStatus:
    return LibraryStatus(**SI.status())


@router.post("/refresh", response_model=LibraryRefresh)
async def refresh() -> LibraryRefresh:
    try:
        stats = await run_in_threadpool(SI.scan, False)
    except SF.SermonFileError as exc:
        raise _err(exc) from exc
    except OSError as exc:
        raise HTTPException(503, f"원고 폴더를 읽는 중 오류가 났습니다: {exc}") from exc
    return LibraryRefresh(**stats.__dict__)


def _resolve_inside_root(rel: str) -> Path:
    """상대경로를 원고 폴더 안의 실제 경로로 바꾼다. 폴더 밖을 가리키면 거절한다."""
    rel = (rel or "").strip()
    if not rel:
        raise HTTPException(400, "열 원고의 경로가 없습니다.")
    pure = PureWindowsPath(rel)
    if pure.is_absolute() or pure.drive or pure.root:
        raise HTTPException(400, "원고 폴더 기준 상대경로만 열 수 있습니다.")
    try:
        root = SF.resolve_source_root().path
    except SF.SermonFileError as exc:
        raise _err(exc) from exc
    root_resolved = root.resolve()
    target = (root / rel).resolve()
    if target != root_resolved and not target.is_relative_to(root_resolved):
        raise HTTPException(400, "설교 원고 폴더 밖의 경로는 열 수 없습니다.")
    return target


@router.post("/open", response_model=OpenResult)
async def open_sermon(body: OpenRequest) -> OpenResult:
    target = _resolve_inside_root(body.path)
    # 원고 폴더 안이라도 한글 원고만 연다(폴더에 섞여 든 실행 파일 등을 기본 프로그램으로 띄우지 않게)
    if target.suffix.lower() not in SI.SOURCE_SUFFIXES:
        raise HTTPException(400, f"한글 원고(.hwp/.hwpx)만 열 수 있습니다: {body.path}")
    if not await run_in_threadpool(target.is_file):
        raise HTTPException(404, f"원고 파일이 없습니다(옮겨졌거나 지워졌을 수 있습니다): {body.path}. "
                                 "'다시 읽기'로 목록을 새로 고친 뒤 다시 찾아 주세요.")
    try:
        if body.target == "folder":
            await run_in_threadpool(reveal_path, target)
            return OpenResult(success=True, message=f"폴더를 열었습니다: {target.parent.name}")
        await run_in_threadpool(open_path, target)
    except FileNotFoundError as exc:
        raise HTTPException(404, str(exc)) from exc
    except OSError as exc:
        logger.warning("설교 원고 열기 실패: %s (%s)", target, exc)
        raise HTTPException(500, f"열지 못했습니다: {exc}") from exc
    return OpenResult(success=True, message=f"원고를 열었습니다: {target.name}")
