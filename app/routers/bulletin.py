"""주보/PPT 생성 API."""

from __future__ import annotations

import json
import logging
import re
import shutil
import sys
import uuid
from datetime import datetime
from pathlib import Path

from fastapi import APIRouter, File, Form, HTTPException, UploadFile
from fastapi.responses import FileResponse
from starlette.concurrency import run_in_threadpool

from app.config import settings
from app.models import (
    BulletinFields,
    ExistingFileInfo,
    FieldMeta,
    FieldsResponse,
    GenerationResult,
    SectionFileChoice,
    group_for_field,
)
from app.path_settings import get_resolved_path

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/bulletin", tags=["bulletin"])

FIELDS_XLSX_NAME = "주보_메일머지필드.xlsx"  # SKILL §7 — 편집 폴더의 파일 하나를 매주 덮어쓴다
ON_EXISTS_CHOICES = ("", "overwrite", "rename")

FIELDS_JSON = Path(__file__).resolve().parent.parent / "data" / "mail_merge_fields.json"


def _require_windows_com() -> None:
    if sys.platform != "win32":
        raise HTTPException(
            status_code=503,
            detail="한글/PPT 생성은 Windows + 한글/PowerPoint 설치 환경에서만 동작합니다.",
        )


def _parse_fields_json(fields_json: str) -> dict[str, str]:
    try:
        data = json.loads(fields_json)
    except json.JSONDecodeError as exc:
        raise HTTPException(status_code=400, detail=f"fields JSON 파싱 오류: {exc}") from exc
    if not isinstance(data, dict):
        raise HTTPException(status_code=400, detail="fields는 JSON 객체여야 합니다.")
    return {str(k): str(v) if v is not None else "" for k, v in data.items()}


def _parse_overrides_json(overrides_json: str) -> dict[str, str]:
    """후보 선택 결과 {구역 필드: 파일명}."""
    if not overrides_json.strip():
        return {}
    try:
        data = json.loads(overrides_json)
    except json.JSONDecodeError as exc:
        raise HTTPException(status_code=400, detail=f"overrides JSON 파싱 오류: {exc}") from exc
    if not isinstance(data, dict):
        raise HTTPException(status_code=400, detail="overrides는 JSON 객체여야 합니다.")
    return {str(k): str(v) for k, v in data.items() if v}


def _output_filename(prefix: str, ext: str, date_str: str) -> str:
    safe_date = date_str.replace(" ", "_").replace("년", "").replace("월", "").replace("일", "")
    safe_date = "".join(c for c in safe_date if c.isdigit() or c in "-_")
    if not safe_date:
        safe_date = datetime.now().strftime("%Y%m%d")
    return f"{prefix}_{safe_date}.{ext}"


async def _save_upload(upload: UploadFile | None, dest_dir: Path, key: str) -> Path | None:
    if upload is None or not upload.filename:
        return None
    dest_dir.mkdir(parents=True, exist_ok=True)
    suffix = Path(upload.filename).suffix or ".pptx"
    dest = dest_dir / f"{key}_{uuid.uuid4().hex[:8]}{suffix}"
    with dest.open("wb") as f:
        shutil.copyfileobj(upload.file, f)
    return dest


@router.get("/fields", response_model=FieldsResponse)
async def list_fields() -> FieldsResponse:
    if not FIELDS_JSON.is_file():
        raise HTTPException(status_code=500, detail="메일머지 필드 정의 파일이 없습니다.")
    raw = json.loads(FIELDS_JSON.read_text(encoding="utf-8"))
    fields = [
        FieldMeta(field=item["field"], sample=item.get("sample", ""), group=group_for_field(item["field"]))
        for item in raw
    ]
    return FieldsResponse(fields=fields)


def _parse_meta_json(meta_json: str) -> dict[str, str]:
    if not meta_json.strip():
        return {}
    try:
        data = json.loads(meta_json)
    except json.JSONDecodeError as exc:
        raise HTTPException(status_code=400, detail=f"meta JSON 파싱 오류: {exc}") from exc
    if not isinstance(data, dict):
        raise HTTPException(status_code=400, detail="meta는 JSON 객체여야 합니다.")
    return {str(k): str(v) if v is not None else "" for k, v in data.items()}


def _existing_info(path: Path) -> ExistingFileInfo:
    stat = path.stat()
    return ExistingFileInfo(
        name=path.name,
        path=str(path),
        modified_at=datetime.fromtimestamp(stat.st_mtime).strftime("%Y-%m-%d %H:%M"),
        size=stat.st_size,
    )


def _resolve_meditation_image(meta: dict[str, str], warnings: list[str]) -> Path | None:
    """목차 meta의 1분 묵상 그림. 1분 묵상 폴더 바로 안의 파일만 허용."""
    from app.engines.bulletin_intake import check_meditation_image

    image_text = (meta.get("meditation_image") or "").strip()
    if not image_text:
        warnings.append("1분 묵상 그림이 지정되지 않아 그림 없이 만들었습니다. (목차에서 콰이어트툰 그림을 고르세요)")
        return None
    try:
        return check_meditation_image(image_text, get_resolved_path("meditation_dir"))
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


def _sync_fields_xlsx(values: dict[str, str], warnings: list[str]) -> None:
    from app.engines.jubo import xlsx_io

    edit_dir = get_resolved_path("bulletin_edit_dir")
    if not edit_dir.is_dir():
        warnings.append(f"주보 편집 폴더를 찾을 수 없어 xlsx를 저장하지 못했습니다: {edit_dir}")
        return
    target = edit_dir / FIELDS_XLSX_NAME
    try:
        xlsx_io.write(target, values)
    except PermissionError:
        warnings.append(f"'{target.name}'이(가) 엑셀 등에서 열려 있어 저장하지 못했습니다. 닫고 다시 생성하세요.")
    except Exception as exc:
        logger.exception("주보 메일머지 xlsx 저장 실패")
        warnings.append(f"메일머지 xlsx 저장 실패: {exc}")
    else:
        warnings.append(f"편집 폴더의 {target.name}을(를) 이번 값으로 덮어썼습니다.")


async def _create_hwp_com(merge: dict[str, str]) -> GenerationResult:
    """예비 엔진 — 한글 COM 메일머지. 출력 폴더에 '주보_날짜.hwpx'로 저장."""
    _require_windows_com()
    out_dir = settings.ensure_output_dir()
    filename = _output_filename("주보", "hwpx", merge.get("F_날짜", ""))
    output_path = out_dir / filename

    try:
        from app.engines.hwp_engine import generate_bulletin_hwp

        # COM 작업이 이벤트 루프를 막지 않게 워커 스레드에서 실행 (COM 초기화·락은 엔진 안에서)
        empty = await run_in_threadpool(
            generate_bulletin_hwp, settings.hwp_template_path, output_path, merge
        )
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"주보 생성 실패: {exc}") from exc

    return GenerationResult(
        success=True,
        message="주보 생성이 완료되었습니다. (한글 COM 예비 엔진)",
        filename=filename,
        download_url=f"/api/bulletin/download/{filename}",
        empty_fields=empty,
        warnings=[f"빈 필드 {len(empty)}개"] if empty else [],
        output_path=str(output_path),
        folder_path=str(out_dir),
    )


@router.post("/hwp", response_model=GenerationResult)
async def create_hwp(
    fields_json: str = Form(...),
    meta_json: str = Form(""),
    engine: str = Form("jubo"),
    on_exists: str = Form(""),
    sync_xlsx: bool = Form(False),
) -> GenerationResult:
    fields = _parse_fields_json(fields_json)
    bulletin = BulletinFields(**fields)
    merge = bulletin.to_merge_dict()

    try:
        settings.validate_hwp_template()
    except FileNotFoundError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    if engine == "com":
        return await _create_hwp_com(merge)
    if engine != "jubo":
        raise HTTPException(status_code=400, detail=f"알 수 없는 주보 엔진입니다: {engine} (jubo 또는 com)")
    if on_exists not in ON_EXISTS_CHOICES:
        raise HTTPException(status_code=400, detail=f"on_exists 값이 올바르지 않습니다: {on_exists} (overwrite 또는 rename)")

    from app.engines.hwp_engine import (
        BulletinPathError,
        birthday_template_for,
        build_bulletin_jubo,
        issue_output_path,
        next_free_variant,
    )

    warnings: list[str] = []
    meta = _parse_meta_json(meta_json)

    issues_root = get_resolved_path("bulletin_issues_root")
    if not issues_root.is_dir():
        raise HTTPException(
            status_code=400,
            detail=f"주보 완성본 폴더(■ 새백성교회보)를 찾을 수 없습니다: {issues_root} — 설정에서 경로를 확인하세요.",
        )
    try:
        output_path = issue_output_path(issues_root, merge)
    except BulletinPathError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    template = settings.hwp_template_path
    if (merge.get("F_생일자") or "").strip():
        birthday_template = birthday_template_for(template)
        if birthday_template.is_file():
            template = birthday_template
            warnings.append(f"생일자가 있어 생일 템플릿으로 만들었습니다: {template.name}")
        else:
            warnings.append(
                f"생일자가 있지만 생일 템플릿이 없어 일반 템플릿을 썼습니다. 생일자 칸은 빠집니다: {birthday_template.name}"
            )

    image_path = _resolve_meditation_image(meta, warnings)

    if output_path.exists():
        if on_exists == "":
            return GenerationResult(
                success=False,
                exists=True,
                message=f"이미 '{output_path.name}' 주보가 있습니다. 한글에서 고친 완성본일 수 있어 덮어쓰지 않았습니다.",
                filename=output_path.name,
                existing_file=_existing_info(output_path),
                suggested_name=next_free_variant(output_path).name,
                output_path=str(output_path),
                folder_path=str(output_path.parent),
            )
        if on_exists == "rename":
            output_path = next_free_variant(output_path)

    try:
        result = await run_in_threadpool(
            build_bulletin_jubo,
            template,
            output_path,
            merge,
            image_path,
            overwrite=on_exists == "overwrite",
            backup_dir=settings.ensure_output_dir() / "backup",
        )
    except FileExistsError as exc:
        raise HTTPException(status_code=409, detail=f"{exc} 다시 생성해서 덮어쓸지 고르세요.") from exc
    except RuntimeError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except Exception as exc:
        logger.exception("주보 생성 실패")
        raise HTTPException(status_code=500, detail=f"주보 생성 실패: {exc}") from exc

    if result.backup is not None:
        warnings.append(f"기존 주보를 백업했습니다: {result.backup}")
    if image_path is not None and not result.image_inserted:
        warnings.append(f"1분 묵상 그림을 넣지 못했습니다: {result.image_note}")
    if result.unresolved:
        warnings.append(
            f"치환되지 않은 플레이스홀더 {len(result.unresolved)}개: " + ", ".join(result.unresolved)
        )
    if result.empty_fields:
        warnings.append(f"빈 필드 {len(result.empty_fields)}개: " + ", ".join(result.empty_fields))
    if sync_xlsx:
        _sync_fields_xlsx(merge, warnings)

    year = output_path.parent.name
    return GenerationResult(
        success=True,
        message=f"주보를 만들었습니다: {year}/{output_path.name}",
        filename=output_path.name,
        download_url=f"/api/bulletin/issues/{year}/{output_path.name}",
        empty_fields=result.empty_fields,
        warnings=warnings,
        output_path=str(output_path),
        folder_path=str(output_path.parent),
    )


@router.post("/ppt/day", response_model=GenerationResult)
async def create_day_ppt(
    fields_json: str = Form(...),
    sermon_file: UploadFile | None = File(None),
    ad_file: UploadFile | None = File(None),
    prayer_file: UploadFile | None = File(None),
    overrides: str = Form(""),
) -> GenerationResult:
    _require_windows_com()
    fields = _parse_fields_json(fields_json)
    chosen_files = _parse_overrides_json(overrides)
    bulletin = BulletinFields(**fields)
    merge = bulletin.to_merge_dict()

    try:
        settings.validate_day_ppt_template()
        settings.validate_hymn_dir()
    except FileNotFoundError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    out_dir = settings.ensure_output_dir()
    upload_dir = out_dir / "uploads"
    upload_paths: dict[str, Path] = {}

    if path := await _save_upload(prayer_file, upload_dir, "prayer"):
        upload_paths["대표기도파일"] = path
    if path := await _save_upload(sermon_file, upload_dir, "sermon"):
        upload_paths["설교파일"] = path
    if path := await _save_upload(ad_file, upload_dir, "ad"):
        upload_paths["광고파일"] = path

    filename = _output_filename("주일낮예배", "pptx", merge.get("F_날짜", ""))
    output_path = out_dir / filename

    try:
        from app.engines.ppt_engine import SectionChoice, generate_day_ppt

        choices: list[SectionChoice] = []
        rejected: list[str] = []
        warnings = await run_in_threadpool(
            generate_day_ppt,
            template_path=settings.day_ppt_template_path,
            output_path=output_path,
            fields=merge,
            hymn_dir=settings.hymn_ppt_dir,
            responsive_dir=settings.responsive_ppt_dir,
            upload_paths=upload_paths,
            overrides=chosen_files,
            choices=choices,
            rejected_overrides=rejected,
            bible_csv_path=get_resolved_path("bible_nkrv_csv"),
        )
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"낮예배 PPT 생성 실패: {exc}") from exc

    message = "주일낮예배 PPT 생성이 완료되었습니다."
    if choices:
        message += f" 파일을 골라야 하는 구역이 {len(choices)}개 있습니다."
    return GenerationResult(
        success=True,
        message=message,
        filename=filename,
        download_url=f"/api/bulletin/download/{filename}",
        warnings=warnings,
        choices=[
            SectionFileChoice(
                field=c.field, marker=c.marker, message=c.message, candidates=c.candidates
            )
            for c in choices
        ],
        rejected_overrides=rejected,
    )


@router.get("/issues/{year}/{filename}")
async def download_issue(year: str, filename: str) -> FileResponse:
    """완성본 폴더(■ 새백성교회보/YYYY)의 주보 hwpx 받기."""
    safe_name = Path(filename).name
    if not re.fullmatch(r"\d{4}", year) or safe_name != filename or Path(safe_name).suffix.lower() != ".hwpx":
        raise HTTPException(status_code=400, detail=f"잘못된 주보 파일 경로입니다: {year}/{filename}")
    root = get_resolved_path("bulletin_issues_root")
    file_path = root / year / safe_name
    if not file_path.is_file():
        raise HTTPException(status_code=404, detail=f"주보 파일을 찾을 수 없습니다: {year}/{safe_name}")
    return FileResponse(path=file_path, filename=safe_name, media_type="application/octet-stream")


@router.get("/download/{filename}")
async def download_file(filename: str) -> FileResponse:
    safe_name = Path(filename).name
    file_path = settings.output_dir / safe_name
    if not file_path.is_file():
        raise HTTPException(status_code=404, detail=f"파일을 찾을 수 없습니다: {safe_name}")
    return FileResponse(
        path=file_path,
        filename=safe_name,
        media_type="application/octet-stream",
    )
