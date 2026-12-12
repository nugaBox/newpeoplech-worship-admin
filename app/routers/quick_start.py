"""홈 빠른 시작 — 찬송가·교독문·성경 슬라이드쇼 실행."""

from __future__ import annotations

import logging
from collections.abc import Callable
from pathlib import Path

from fastapi import APIRouter, HTTPException
from fastapi.concurrency import run_in_threadpool
from pydantic import BaseModel, Field

from app.engines.file_matcher import FileMatchError, find_hymn_slideshow_file, find_responsive_slideshow_file
from app.engines.local_runner import open_path
from app.engines.ppt_com import SHOW_EXTS, run_slideshow
from app.engines.scripture import ScriptureError, build_slides, load_bible_index
from app.engines.scripture_ppt import (
    build_output_path,
    generate_scripture_ppt,
    get_scripture_template_path,
    open_scripture_ppt,
)
from app.path_settings import get_resolved_path

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/quick-start", tags=["quick-start"])

NOT_FOUND_MESSAGE = "해당 파일이 없습니다."


class HymnRunRequest(BaseModel):
    number: int = Field(ge=1, le=645, description="찬송가 장 번호 (1~645)")
    filename: str | None = Field(default=None, max_length=255, description="후보 중 선택한 파일명")


class NumberRunRequest(BaseModel):
    number: int = Field(ge=1, le=999, description="장 번호")
    filename: str | None = Field(default=None, max_length=255, description="후보 중 선택한 파일명")


class ScriptureRunRequest(BaseModel):
    reference: str = Field(min_length=1, max_length=120, description="예: 시 1:1, 시편 1:1-3")


class ActionResult(BaseModel):
    success: bool
    message: str
    file_name: str = ""
    # 매칭 파일이 여러 개면 success=False + 후보 파일명 목록 (사용자가 골라 filename으로 다시 요청)
    candidates: list[str] = Field(default_factory=list)


def _resolve_chosen_file(directory: Path, filename: str, allowed: list[str]) -> Path:
    """선택한 파일명이 후보 목록에 있고 폴더 바로 아래 파일인지 확인 (경로 조작 차단)."""
    name = filename.strip()
    if not name or Path(name).name != name or name not in allowed:
        raise HTTPException(status_code=400, detail=f"선택한 파일이 후보 목록에 없습니다: {filename}")
    target = (directory / name).resolve()
    if target.parent != directory.resolve() or not target.is_file():
        raise HTTPException(status_code=400, detail=f"선택한 파일을 폴더에서 찾을 수 없습니다: {filename}")
    return target


async def _run_slideshow(
  *,
    directory: Path,
    number: int,
    find_file: Callable[[Path, str], Path],
    success_label: str,
    filename: str | None = None,
) -> ActionResult:
    if not directory.is_dir():
        raise HTTPException(
            status_code=400,
            detail=f"폴더를 찾을 수 없습니다: {directory}",
        )
    try:
        target = find_file(directory, str(number))
        candidates = [target.name]
    except FileMatchError as exc:
        if not exc.candidates:
            raise HTTPException(status_code=404, detail=str(exc) or NOT_FOUND_MESSAGE) from exc
        if not filename:
            return ActionResult(success=False, message=str(exc), candidates=exc.candidates)
        candidates = exc.candidates
    if filename:
        target = _resolve_chosen_file(directory, filename, candidates)

    try:
        if target.suffix.lower() in SHOW_EXTS:
            # 쇼 파일은 PowerPoint에 직접 — 탐색기 방식(POWERPNT /s)은 다른 쇼가 돌고 있으면 무시될 때가 있다
            await run_in_threadpool(run_slideshow, str(target))
        else:
            await run_in_threadpool(open_path, target)
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=NOT_FOUND_MESSAGE) from exc
    except Exception as exc:  # noqa: BLE001 — COM/실행 오류를 사용자에게 그대로
        logger.exception("슬라이드쇼 실행 실패: %s", target)
        raise HTTPException(status_code=500, detail=f"실행 실패: {exc}") from exc

    return ActionResult(
        success=True,
        message=f"{number}장 {success_label}을(를) 실행했습니다.",
        file_name=target.name,
    )


@router.post("/hymn", response_model=ActionResult)
async def run_hymn_slideshow(body: HymnRunRequest) -> ActionResult:
    return await _run_slideshow(
        directory=get_resolved_path("hymn_slideshow_dir"),
        number=body.number,
        find_file=find_hymn_slideshow_file,
        success_label="슬라이드쇼",
        filename=body.filename,
    )


@router.post("/responsive", response_model=ActionResult)
async def run_responsive_slideshow(body: NumberRunRequest) -> ActionResult:
    return await _run_slideshow(
        directory=get_resolved_path("responsive_slideshow_dir"),
        number=body.number,
        find_file=find_responsive_slideshow_file,
        success_label="교독문 슬라이드쇼",
        filename=body.filename,
    )


@router.post("/scripture", response_model=ActionResult)
async def run_scripture_slideshow(body: ScriptureRunRequest) -> ActionResult:
    reference = body.reference.strip()
    if not reference:
        raise HTTPException(status_code=400, detail="성경 구절을 입력하세요.")

    csv_path = get_resolved_path("bible_nkrv_csv")
    if not csv_path.is_file():
        raise HTTPException(
            status_code=400,
            detail=f"성경 데이터 파일을 찾을 수 없습니다: {csv_path}",
        )

    try:
        load_bible_index(csv_path)
        slides = build_slides(reference)
    except ScriptureError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    output_dir = get_resolved_path("output_dir")
    output_path = build_output_path(output_dir, reference)
    template_path = get_scripture_template_path()
    if not template_path.is_file():
        raise HTTPException(
            status_code=400,
            detail=f"성경 슬라이드 템플릿을 찾을 수 없습니다: {template_path}",
        )

    try:
        # COM 호출은 이벤트 루프를 막지 않게 스레드풀에서
        await run_in_threadpool(generate_scripture_ppt, slides, output_path, template_path=template_path)
        open_scripture_ppt(output_path)
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except OSError as exc:
        raise HTTPException(status_code=500, detail=f"실행 실패: {exc}") from exc
    except Exception as exc:
        logger.exception("성경 PPT 생성 실패")
        raise HTTPException(status_code=500, detail=f"성경 PPT 생성 실패: {exc}") from exc

    label = slides[0].reference_label if slides else reference
    return ActionResult(
        success=True,
        message=f"{label} 성경 PPT를 생성하고 열었습니다.",
        file_name=output_path.name,
    )
