"""PowerPoint COM 제어 — 주일낮예배 PPT 생성."""

from __future__ import annotations

import json
import logging
import re
import tempfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from app.engines.file_matcher import (
    FileMatchError,
    find_hymn_file,
    find_responsive_file,
    resolve_chosen_file,
)
from app.engines.ppt_com import POWERPOINT_LOCK, acquire_powerpoint, com_call, release_powerpoint
import app.engines.scripture as scripture_engine
from app.engines.scripture import ScriptureError, ScriptureSlide, build_slides, load_bible_index
from app.engines.scripture_ppt import get_scripture_template_path, save_scripture_slides

logger = logging.getLogger(__name__)

SECTION_CONFIG_PATH = Path(__file__).resolve().parent.parent / "section_config" / "sunday_day.json"


@dataclass
class SectionChoice:
    """같은 번호 후보가 여럿이라 사용자가 골라야 하는 구역."""

    field: str
    marker: str
    message: str
    candidates: list[str] = field(default_factory=list)


def load_section_config() -> dict[str, Any]:
    return json.loads(SECTION_CONFIG_PATH.read_text(encoding="utf-8"))


def _slide_text(slide) -> str:
    parts: list[str] = []
    for shape in slide.Shapes:
        if shape.HasTextFrame:
            try:
                parts.append(shape.TextFrame.TextRange.Text)
            except Exception:
                continue
    return "".join(parts)


def _find_marker_slide_index(presentation, marker: str) -> int | None:
    for i in range(1, presentation.Slides.Count + 1):
        if marker in _slide_text(presentation.Slides(i)):
            return i
    return None


def _replace_placeholders(presentation, placeholders: dict[str, str], fields: dict[str, str]) -> None:
    for ph, field_key in placeholders.items():
        value = fields.get(field_key, "")
        for i in range(1, presentation.Slides.Count + 1):
            slide = presentation.Slides(i)
            for shape in slide.Shapes:
                if not shape.HasTextFrame:
                    continue
                try:
                    text_range = shape.TextFrame.TextRange
                    if ph in text_range.Text:
                        text_range.Text = text_range.Text.replace(ph, value)
                except Exception:
                    continue


def _insert_slides_from_file(presentation, index: int, source_path: Path) -> None:
    """마커 슬라이드 위치에 source_path의 모든 슬라이드를 삽입."""
    presentation.Slides.InsertFromFile(str(source_path), index, 1, -1)


def _delete_slide(presentation, index: int) -> None:
    presentation.Slides(index).Delete()


def _resolve_section_source(
    section: dict[str, Any],
    fields: dict[str, str],
    upload_paths: dict[str, Path],
    hymn_dir: Path,
    responsive_dir: Path,
    chosen: str = "",
) -> Path | None:
    section_type = section["type"]
    field_key = section["field"]
    value = fields.get(field_key, "")

    if section_type == "hymn_lib":
        if chosen:
            return resolve_chosen_file(
                hymn_dir, chosen, label="찬송가", number_input=value, find_file=find_hymn_file
            )
        return find_hymn_file(hymn_dir, value)
    if section_type == "responsive_lib":
        if chosen:
            return resolve_chosen_file(
                responsive_dir,
                chosen,
                label="교독문",
                number_input=value,
                find_file=find_responsive_file,
            )
        return find_responsive_file(responsive_dir, value)
    if section_type == "upload":
        return upload_paths.get(field_key)
    if section_type == "scripture":
        return None
    raise ValueError(f"알 수 없는 구역 타입: {section_type}")


def _build_scripture_slides(reference: str, bible_csv_path: Path | None) -> list[ScriptureSlide]:
    if not reference.strip():
        raise ScriptureError("성경 본문 값이 비어 있습니다.")
    if bible_csv_path is not None:
        if not bible_csv_path.is_file():
            raise ScriptureError(f"성경 데이터 파일을 찾을 수 없습니다: {bible_csv_path}")
        # 서버 시작 때 로드에 실패했으면 설정된 CSV로 다시 로드 (기본 경로로 로드되지 않게)
        if scripture_engine._bible_index is None:
            load_bible_index(bible_csv_path)
    return build_slides(reference)


def _insert_scripture_section(
    ppt: Any,
    presentation: Any,
    marker_index: int,
    reference: str,
    bible_csv_path: Path | None,
    scripture_template_path: Path,
) -> None:
    """성경 슬라이드를 임시 pptx로 만들어 마커 위치에 넣고 임시 파일은 바로 지운다.
    본문은 결과 PPT에만 남고 따로 저장하지 않는다 (AGENTS §3)."""
    slides = _build_scripture_slides(reference, bible_csv_path)
    with tempfile.TemporaryDirectory(prefix="worship_scripture_", ignore_cleanup_errors=True) as tmp:
        temp_path = Path(tmp) / "scripture.pptx"
        try:
            save_scripture_slides(ppt, slides, scripture_template_path, temp_path)
            _insert_slides_from_file(presentation, marker_index, temp_path)
        finally:
            try:
                temp_path.unlink(missing_ok=True)
            except OSError:
                logger.warning("성경 임시 PPT 삭제 실패: %s", temp_path)


def _generate_day_ppt(
    template_path: Path,
    output_path: Path,
    fields: dict[str, str],
    hymn_dir: Path,
    responsive_dir: Path,
    uploads: dict[str, Path],
    overrides: dict[str, str],
    choices: list[SectionChoice],
    rejected_overrides: list[str],
    bible_csv_path: Path | None,
    scripture_template_path: Path,
) -> list[str]:
    warnings: list[str] = []
    config = load_section_config()
    session = None
    presentation = None
    ppt = None

    try:
        session = acquire_powerpoint()
        ppt = session.app
        if not session.was_running:
            # 사용자가 띄운 PowerPoint(예배 중 쇼)의 상태는 바꾸지 않는다
            ppt.Visible = True
        presentation = ppt.Presentations.Open(str(template_path), WithWindow=False)

        placeholders = config.get("placeholders", {})
        _replace_placeholders(presentation, placeholders, fields)

        for section in config.get("sections", []):
            marker = section["marker"]
            section_type = section["type"]
            field_key = section["field"]
            marker_index = _find_marker_slide_index(presentation, marker)

            if marker_index is None:
                if section_type == "scripture":
                    continue
                warnings.append(
                    f"템플릿에서 마커 '{marker}' 슬라이드를 찾지 못했습니다. "
                    f"({field_key} 구역 건너뜀)"
                )
                continue

            if section_type == "scripture":
                reference = fields.get(field_key, "")
                try:
                    _insert_scripture_section(
                        ppt,
                        presentation,
                        marker_index,
                        reference,
                        bible_csv_path,
                        scripture_template_path,
                    )
                except (ScriptureError, FileNotFoundError, ValueError) as exc:
                    warnings.append(
                        f"성경봉독 구역을 만들지 못했습니다 ({field_key}: '{reference}'). {exc} "
                        f"마커 슬라이드만 지웠습니다."
                    )
                except Exception as exc:
                    logger.exception("성경봉독 구역 삽입 실패")
                    warnings.append(
                        f"성경봉독 슬라이드를 넣는 중 PowerPoint 오류가 났습니다: {exc} "
                        f"마커 슬라이드만 지웠습니다."
                    )
                new_marker_index = _find_marker_slide_index(presentation, marker)
                if new_marker_index is not None:
                    _delete_slide(presentation, new_marker_index)
                continue

            chosen = overrides.get(field_key, "").strip()
            if chosen:
                try:
                    _resolve_section_source(
                        section, fields, uploads, hymn_dir, responsive_dir, chosen
                    )
                except FileMatchError as exc:
                    # 고른 파일이 지워졌거나 번호가 바뀜 — 선택을 버리고 다시 찾는다
                    rejected_overrides.append(field_key)
                    warnings.append(f"{exc} 선택을 지우고 번호로 다시 찾았습니다.")
                    chosen = ""

            try:
                source = _resolve_section_source(
                    section, fields, uploads, hymn_dir, responsive_dir, chosen
                )
            except FileMatchError as exc:
                if len(exc.candidates) > 1:
                    choices.append(
                        SectionChoice(
                            field=field_key,
                            marker=marker,
                            message=str(exc),
                            candidates=list(exc.candidates),
                        )
                    )
                    warnings.append(f"{exc} ('{marker}' 구역은 파일을 고른 뒤 다시 생성하세요)")
                else:
                    warnings.append(str(exc))
                continue

            if source is None or not source.is_file():
                warnings.append(
                    f"'{field_key}' 구역에 사용할 파일이 없습니다. "
                    f"({section_type})"
                )
                continue

            _insert_slides_from_file(presentation, marker_index, source)
            new_marker_index = _find_marker_slide_index(presentation, marker)
            if new_marker_index is not None:
                _delete_slide(presentation, new_marker_index)

        output_path.parent.mkdir(parents=True, exist_ok=True)
        presentation.SaveAs(str(output_path.resolve()))
        if not output_path.is_file():
            raise RuntimeError(f"PPT 파일 저장에 실패했습니다: {output_path}")
    finally:
        release_powerpoint(session, presentation)
        session = presentation = ppt = None

    return warnings


def generate_day_ppt(
    template_path: Path,
    output_path: Path,
    fields: dict[str, str],
    hymn_dir: Path,
    responsive_dir: Path,
    upload_paths: dict[str, Path] | None = None,
    *,
    overrides: dict[str, str] | None = None,
    choices: list[SectionChoice] | None = None,
    rejected_overrides: list[str] | None = None,
    bible_csv_path: Path | None = None,
    scripture_template_path: Path | None = None,
) -> list[str]:
    """
    주일낮예배 PPT를 생성한다. 경고/안내 메시지 목록을 반환한다.
    overrides: {구역 필드: 파일명} — 후보가 여럿일 때 사용자가 고른 파일.
    choices: 넘기면 사용자가 골라야 할 구역을 여기에 채운다.
    rejected_overrides: 넘기면 후보에서 빠져 버린 선택의 구역 필드를 채운다.
    스레드 풀에서 불러도 된다 (COM 초기화 포함).
    """
    with POWERPOINT_LOCK:
        return com_call(
            _generate_day_ppt,
            template_path,
            output_path,
            fields,
            hymn_dir,
            responsive_dir,
            upload_paths or {},
            overrides or {},
            choices if choices is not None else [],
            rejected_overrides if rejected_overrides is not None else [],
            bible_csv_path,
            scripture_template_path or get_scripture_template_path(),
        )


def extract_number_from_field(value: str) -> str | None:
    match = re.search(r"(\d+)", value or "")
    return match.group(1) if match else None
