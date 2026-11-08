"""성경 본문 PPT 생성 및 PowerPoint로 열기."""

from __future__ import annotations

import logging
import re
from datetime import datetime
from pathlib import Path
from typing import Any

from app.engines.local_runner import open_path
from app.engines.ppt_com import POWERPOINT_LOCK, acquire_powerpoint, com_call, release_powerpoint
from app.engines.scripture import ScriptureSlide
from app.path_settings import get_resolved_path

logger = logging.getLogger(__name__)

ROOT_DIR = Path(__file__).resolve().parent.parent.parent
SCRIPTURE_TEMPLATE_PATH = ROOT_DIR / "docs" / "성경구절-템플릿.pptx"

PLACEHOLDER_REFERENCE = "{{참조}}"
PLACEHOLDER_BODY = "{{본문}}"


def _shape_text(shape) -> str:
    if not shape.HasTextFrame:
        return ""
    try:
        return shape.TextFrame.TextRange.Text
    except Exception:
        return ""


def _set_shape_text(shape, text: str) -> None:
    if not shape.HasTextFrame:
        return
    shape.TextFrame.TextRange.Text = text


def _fill_slide_from_placeholders(slide, reference: str, body: str) -> bool:
    """템플릿 슬라이드의 {{참조}}/{{본문}} 치환. 성공 시 True."""
    replaced = False
    for shape in slide.Shapes:
        if not shape.HasTextFrame:
            continue
        original = _shape_text(shape)
        if PLACEHOLDER_REFERENCE not in original and PLACEHOLDER_BODY not in original:
            continue
        updated = (
            original.replace(PLACEHOLDER_REFERENCE, reference).replace(PLACEHOLDER_BODY, body)
        )
        _set_shape_text(shape, updated)
        replaced = True
    return replaced


def _fill_slide_title_body(slide, reference: str, body: str) -> None:
    if _fill_slide_from_placeholders(slide, reference, body):
        return

    title_shape = None
    body_shape = None
    for shape in slide.Shapes:
        if not shape.HasTextFrame:
            continue
        try:
            if shape.Type == 14:  # msoPlaceholder
                placeholder_type = shape.PlaceholderFormat.Type
                if placeholder_type in (1, 3) and title_shape is None:
                    title_shape = shape
                elif placeholder_type in (2, 4, 7) and body_shape is None:
                    body_shape = shape
        except Exception:
            continue

    if title_shape is not None:
        _set_shape_text(title_shape, reference)
    if body_shape is not None:
        _set_shape_text(body_shape, body)
    elif title_shape is None:
        for shape in slide.Shapes:
            if shape.HasTextFrame:
                _set_shape_text(shape, f"{reference}\n{body}")
                break


def get_scripture_template_path() -> Path:
    """설정의 성경 PPT 템플릿 경로. 설정이 없으면 docs/성경구절-템플릿.pptx."""
    try:
        configured = get_resolved_path("scripture_ppt_template")
    except Exception:
        logger.warning("성경 PPT 템플릿 설정 조회 실패 — 기본 템플릿 사용", exc_info=True)
        return SCRIPTURE_TEMPLATE_PATH
    if not str(configured).strip() or str(configured) == ".":
        return SCRIPTURE_TEMPLATE_PATH
    if not configured.is_file() and SCRIPTURE_TEMPLATE_PATH.is_file():
        # 설정 경로가 잘못돼도 예배 중 성경 PPT는 계속 나오게 기본 템플릿으로 대신한다
        logger.warning(
            "설정된 성경 PPT 템플릿이 없어 기본 템플릿을 사용합니다: %s", configured
        )
        return SCRIPTURE_TEMPLATE_PATH
    return configured


def _sanitize_filename(reference: str) -> str:
    cleaned = re.sub(r'[<>:"/\\|?*]+', "_", reference.strip())
    cleaned = re.sub(r"\s+", "_", cleaned)
    return cleaned[:80] or "scripture"


def save_scripture_slides(
    app: Any,
    slides: list[ScriptureSlide],
    template: Path,
    output_path: Path,
) -> Path:
    """이미 잡은 PowerPoint 세션에서 템플릿을 열어 성경 슬라이드를 채워 저장한다.
    연 프레젠테이션만 닫고 세션(PowerPoint)은 그대로 둔다."""
    if not slides:
        raise ValueError("생성할 슬라이드가 없습니다.")
    if not template.is_file():
        raise FileNotFoundError(f"성경 슬라이드 템플릿을 찾을 수 없습니다: {template}")

    presentation = None
    try:
        presentation = app.Presentations.Open(str(template.resolve()), WithWindow=False)
        if presentation.Slides.Count < 1:
            raise RuntimeError(f"성경 PPT 템플릿에 슬라이드가 없습니다: {template}")

        master_index = 1
        for index, chunk in enumerate(slides):
            if index == 0:
                slide = presentation.Slides(1)
            else:
                presentation.Slides(master_index).Duplicate()
                slide = presentation.Slides(presentation.Slides.Count)
            _fill_slide_title_body(slide, chunk.reference_label, chunk.body)
        slide = None

        output_path.parent.mkdir(parents=True, exist_ok=True)
        presentation.SaveAs(str(output_path.resolve()))
        if not output_path.is_file():
            raise RuntimeError(f"PPT 파일 저장에 실패했습니다: {output_path}")
        return output_path
    finally:
        if presentation is not None:
            try:
                presentation.Saved = True
                presentation.Close()
            except Exception:
                logger.debug("성경 프레젠테이션 Close 실패", exc_info=True)


def _generate_scripture_ppt(
    slides: list[ScriptureSlide],
    output_path: Path,
    template: Path,
) -> Path:
    session = None
    try:
        session = acquire_powerpoint()
        if not session.was_running:
            try:
                session.app.Visible = False
            except Exception:
                logger.debug("PowerPoint 창 숨김 실패", exc_info=True)
        return save_scripture_slides(session.app, slides, template, output_path)
    finally:
        release_powerpoint(session, None)
        session = None


def generate_scripture_ppt(
    slides: list[ScriptureSlide],
    output_path: Path,
    template_path: Path | None = None,
) -> Path:
    """성경 슬라이드를 템플릿 PPT로 저장한다. 스레드 풀에서 불러도 된다(COM 초기화 포함)."""
    if not slides:
        raise ValueError("생성할 슬라이드가 없습니다.")

    template = template_path or get_scripture_template_path()
    if not template.is_file():
        raise FileNotFoundError(
            f"성경 슬라이드 템플릿을 찾을 수 없습니다: {template}"
        )

    with POWERPOINT_LOCK:
        return com_call(_generate_scripture_ppt, slides, output_path, template)


def build_output_path(output_dir: Path, reference: str) -> Path:
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    filename = f"성경_{_sanitize_filename(reference)}_{stamp}.pptx"
    return output_dir / filename


def open_scripture_ppt(ppt_path: Path) -> None:
    """저장된 PPT를 PowerPoint(기본 프로그램)로 연다. 슬라이드쇼는 사용하지 않는다."""
    if not ppt_path.is_file():
        raise FileNotFoundError(f"PPT 파일을 찾을 수 없습니다: {ppt_path}")
    open_path(ppt_path)


# 하위 호환
run_scripture_slideshow = open_scripture_ppt