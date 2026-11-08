"""홈 빠른 시작 — 찬송가·교독문·성경 슬라이드쇼 실행."""

from __future__ import annotations

import logging
from collections.abc import Callable
from pathlib import Path

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from app.engines.file_matcher import FileMatchError, find_hymn_slideshow_file, find_responsive_slideshow_file
from app.engines.local_runner import open_path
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


class NumberRunRequest(BaseModel):
    number: int = Field(ge=1, le=999, description="장 번호")


class ScriptureRunRequest(BaseModel):
    reference: str = Field(min_length=1, max_length=120, description="예: 시 1:1, 시편 1:1-3")


class ActionResult(BaseModel):
    success: bool
    message: str
    file_name: str = ""


def _raise_match_error(exc: FileMatchError) -> None:
    if not exc.candidates:
        raise HTTPException(status_code=404, detail=NOT_FOUND_MESSAGE) from exc
    detail = str(exc)
    if exc.candidates:
        detail += " 후보: " + ", ".join(exc.candidates)
    raise HTTPException(status_code=400, detail=detail) from exc


def _run_slideshow(
  *,
    directory: Path,
    number: int,
    find_file: Callable[[Path, str], Path],
    success_label: str,
) -> ActionResult:
    if not directory.is_dir():
        raise HTTPException(
            status_code=400,
            detail=f"폴더를 찾을 수 없습니다: {directory}",
        )
    try:
        target = find_file(directory, str(number))
        open_path(target)
    except FileMatchError as exc:
        _raise_match_error(exc)
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=NOT_FOUND_MESSAGE) from exc
    except OSError as exc:
        raise HTTPException(status_code=500, detail=f"실행 실패: {exc}") from exc

    return ActionResult(
        success=True,
        message=f"{number}장 {success_label}을(를) 실행했습니다.",
        file_name=target.name,
    )


@router.post("/hymn", response_model=ActionResult)
async def run_hymn_slideshow(body: HymnRunRequest) -> ActionResult:
    return _run_slideshow(
        directory=get_resolved_path("hymn_slideshow_dir"),
        number=body.number,
        find_file=find_hymn_slideshow_file,
        success_label="슬라이드쇼",
    )


@router.post("/responsive", response_model=ActionResult)
async def run_responsive_slideshow(body: NumberRunRequest) -> ActionResult:
    return _run_slideshow(
        directory=get_resolved_path("responsive_slideshow_dir"),
        number=body.number,
        find_file=find_responsive_slideshow_file,
        success_label="교독문 슬라이드쇼",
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
        generate_scripture_ppt(slides, output_path, template_path=template_path)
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
