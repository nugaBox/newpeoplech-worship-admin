"""예배 목차 저장·조회 API.

필드 정의는 jubo 라이브러리(`app/engines/jubo/fields.py`)를 따른다. 템플릿 플레이스홀더와
1:1로 맞춰져 있으므로 여기서 필드를 따로 추가하지 않는다.
"""

from __future__ import annotations

import json
import uuid
from datetime import date, datetime, timezone
from pathlib import Path

from typing import Any, Callable, Coroutine

from fastapi import APIRouter, HTTPException, Query, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from fastapi.routing import APIRoute
from pydantic import BaseModel, Field

from app.engines import bulletin_intake as BI
from app.engines.jubo import fields as F

class KoreanValidationRoute(APIRoute):
    """요청 형식 오류(422)를 한국어 메시지로 돌려준다 (이 라우터 범위에서만)."""

    def get_route_handler(self) -> Callable[[Request], Coroutine[Any, Any, Response]]:
        handler = super().get_route_handler()

        async def wrapped(request: Request) -> Response:
            try:
                return await handler(request)
            except RequestValidationError as exc:
                parts = []
                for err in exc.errors():
                    loc = ".".join(str(x) for x in err.get("loc", ()) if x not in ("body", "query"))
                    kind = err.get("type", "")
                    if kind == "json_invalid":
                        parts.append("본문이 올바른 JSON이 아닙니다")
                        continue
                    if kind == "missing":
                        msg = "값이 필요합니다"
                    elif kind.startswith(("string", "dict", "bool", "int", "json")):
                        msg = "값의 형식이 맞지 않습니다"
                    else:
                        msg = "요청 값이 올바르지 않습니다"
                    parts.append(f"{loc or '요청 본문'}: {msg}")
                return JSONResponse(status_code=422,
                                    content={"detail": "요청 형식이 올바르지 않습니다 — " + "; ".join(parts),
                                             "errors": jsonable_errors(exc)})

        return wrapped


def jsonable_errors(exc: RequestValidationError) -> list[dict[str, str]]:
    return [{"loc": ".".join(str(x) for x in e.get("loc", ())), "type": str(e.get("type", ""))}
            for e in exc.errors()]


router = APIRouter(prefix="/api/outlines", tags=["outlines"], route_class=KoreanValidationRoute)

DATA_FILE = Path(__file__).resolve().parent.parent / "data" / "outlines.json"
FIELDS_FILE = Path(__file__).resolve().parent.parent / "data" / "mail_merge_fields.json"

# 화면에 보일 그룹 이름 (그룹 키는 jubo fields.py의 group 값 그대로)
GROUP_LABELS: dict[str, str] = {
    "기본": "기본 정보 · 교회 소식",
    "인용글": "인용글 (창조경륜과 구속사)",
    "주일낮예배": "주일낮예배 (R_A_)",
    "주일찬양예배": "주일찬양예배 (R_B_)",
    "수요예배": "수요예배 (R_C_)",
    "성경문제": "성경문제",
    "1분묵상": "1분 묵상",
    "월행사": "월 행사",
}

# 경로 — 전용 설정 키가 생기기 전까지 hwp_template 위치에서 유도한다(임시).
#   <03 주보>/■ 새백성교회보/편집/<템플릿>.hwpx
#   완성본: <■ 새백성교회보>/<연도>/YYYYMMDD-<호수>.hwpx
#   1분 묵상: <03 주보>/1분 묵상/콰이어트툰/말씀.txt
FIELDS_XLSX_NAME = "주보_메일머지필드.xlsx"
ALLOWED_META_KEYS: tuple[str, ...] = ("meditation_image",)
MEDITATION_SUBDIR = ("1분 묵상", "콰이어트툰")


class IntakePaths(BaseModel):
    edit_dir: Path
    issues_root: Path
    meditation_dir: Path


def _intake_paths() -> IntakePaths:
    """전용 경로 키(bulletin_issues_root·bulletin_edit_dir·meditation_dir)가 있으면 그것을 쓰고,
    없거나 비어 있으면 hwp_template 위치에서 유도한다."""
    from app import path_settings as PS

    def configured(key: str) -> Path | None:
        if key in getattr(PS, "PATH_DEFINITIONS", {}) and PS.is_path_set(key):
            p = PS.get_resolved_path(key)
            return p if str(p).strip() not in ("", ".") else None
        return None

    derived: dict[str, Path] = {}
    template = PS.get_resolved_path("hwp_template")
    if str(template).strip() not in ("", "."):
        derived["edit"] = template.parent
        derived["issues"] = template.parent.parent
        derived["med"] = template.parent.parent.parent.joinpath(*MEDITATION_SUBDIR)
    edit_dir = configured("bulletin_edit_dir") or derived.get("edit")
    issues_root = configured("bulletin_issues_root") or derived.get("issues")
    meditation_dir = configured("meditation_dir") or derived.get("med")
    if not (edit_dir and issues_root and meditation_dir):
        raise HTTPException(status_code=400,
                            detail="설정에서 주보 완성본 폴더·편집 폴더·1분 묵상 폴더(또는 주보 hwpx 템플릿) 경로를 먼저 지정해 주세요.")
    return IntakePaths(edit_dir=edit_dir, issues_root=issues_root, meditation_dir=meditation_dir)


# ──────────────────────────────────────────────────────────────
# 모델
# ──────────────────────────────────────────────────────────────

class OutlineFieldMeta(BaseModel):
    field: str
    label: str
    group: str
    sample: str = ""
    required: bool = True
    multiline: bool = False
    multipara: bool = False
    in_template: bool = True
    birthday_only: bool = False


class OutlineGroup(BaseModel):
    key: str
    label: str
    fields: list[str]


class OutlineFieldsSchemaResponse(BaseModel):
    groups: dict[str, dict]
    group_list: list[OutlineGroup]
    fields: list[OutlineFieldMeta]
    line_break: str = F.LINE_BREAK
    para_break: str = F.PARA_BREAK


class OutlineRecord(BaseModel):
    id: str
    title: str
    date: str = ""
    updated_at: str
    fields: dict[str, str] = Field(default_factory=dict)
    # 필드가 아닌 부가 정보 (예: meditation_image = 콰이어트툰 그림 경로)
    meta: dict[str, str] = Field(default_factory=dict)
    # 응답 전용 (저장하지 않음): 그림 파일이 없어졌다 등
    warnings: list[str] = Field(default_factory=list)


class OutlineListResponse(BaseModel):
    outlines: list[OutlineRecord]


class OutlineSaveRequest(BaseModel):
    id: str | None = None
    title: str = ""
    date: str = ""
    fields: dict[str, str]
    meta: dict[str, str] | None = None


class ValidateRequest(BaseModel):
    fields: dict[str, str]
    birthday: bool = False


# ──────────────────────────────────────────────────────────────
# 저장소
# ──────────────────────────────────────────────────────────────

def _load() -> dict:
    if not DATA_FILE.is_file():
        return {"outlines": []}
    return json.loads(DATA_FILE.read_text(encoding="utf-8"))


def _save(data: dict) -> None:
    DATA_FILE.parent.mkdir(parents=True, exist_ok=True)
    DATA_FILE.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")


def _json_samples() -> dict[str, str]:
    if not FIELDS_FILE.is_file():
        return {}
    return {item["field"]: item.get("sample", "") or ""
            for item in json.loads(FIELDS_FILE.read_text(encoding="utf-8"))}


def _outline_sunday(date_text: str | None) -> date | None:
    return BI.parse_korean_date(date_text or "")


def _require_date(date_text: str | None, optional: bool = False) -> date | None:
    """날짜 쿼리 검사. 형식이 틀리거나 없는 날짜(2월 30일 등)면 400."""
    if optional and not (date_text or "").strip():
        return None
    d = _outline_sunday(date_text)
    if not d:
        raise HTTPException(status_code=400,
                            detail=f"날짜를 'YYYY년 M월 D일' 형식의 실제 날짜로 입력해 주세요 (현재: {date_text!r}).")
    return d


def _check_save_body(body: "OutlineSaveRequest") -> list[str]:
    """저장 전 검사. 거부할 것은 400, 저장은 하되 알릴 것은 경고 목록으로 돌려준다.
    meta.meditation_image는 정규화한 경로로 바꿔 둔다."""
    warnings: list[str] = []
    unknown = [k for k in body.fields if k not in F.BY_NAME]
    if unknown:
        raise HTTPException(status_code=400,
                            detail=f"정의에 없는 필드는 저장할 수 없습니다: {', '.join(unknown)}")
    if body.meta:
        bad = [k for k in body.meta if k not in ALLOWED_META_KEYS]
        if bad:
            raise HTTPException(status_code=400, detail=f"알 수 없는 부가 정보 키입니다: {', '.join(bad)}")
        img = (body.meta.get("meditation_image") or "").strip()
        if img:
            try:
                resolved, exists = BI.check_meditation_image(img, _intake_paths().meditation_dir)
            except ValueError as exc:
                raise HTTPException(status_code=400, detail=str(exc)) from exc
            body.meta["meditation_image"] = str(resolved)
            if not exists:
                warnings.append(f"1분 묵상 그림 파일이 없습니다: {resolved} (목차는 저장했습니다)")
        elif "meditation_image" in body.meta:
            body.meta.pop("meditation_image")
    return warnings


def _meta_warnings(meta: dict[str, str]) -> list[str]:
    """저장된 목차의 그림 경로 확인. UNC·드라이브 사전 검사를 통과한 뒤에만 파일 시스템을 본다."""
    img = (meta or {}).get("meditation_image", "")
    if not img:
        return []
    try:
        folder = _intake_paths().meditation_dir
    except HTTPException as exc:
        return [f"1분 묵상 폴더를 알 수 없어 그림 경로를 확인하지 못했습니다: {exc.detail}"]
    try:
        _, exists = BI.check_meditation_image(img, folder)
    except ValueError as exc:
        return [f"저장된 그림 경로를 쓸 수 없습니다 — {exc} ('그림 지우기' 후 다시 고르세요)"]
    return [] if exists else [f"1분 묵상 그림 파일이 없습니다: {img}"]


# ──────────────────────────────────────────────────────────────
# 스키마
# ──────────────────────────────────────────────────────────────

@router.get("/schema", response_model=OutlineFieldsSchemaResponse)
async def outline_field_schema() -> OutlineFieldsSchemaResponse:
    json_samples = _json_samples()
    fields = [
        OutlineFieldMeta(
            field=s.name, label=s.label, group=s.group,
            sample=s.sample or json_samples.get(s.name, ""),
            required=s.required, multiline=s.multiline, multipara=s.multipara,
            in_template=s.in_template, birthday_only=s.birthday_only,
        )
        for s in F.FIELDS
    ]
    group_list = [
        OutlineGroup(key=g, label=GROUP_LABELS.get(g, g),
                     fields=[s.name for s in F.FIELDS if s.group == g])
        for g in F.GROUPS
    ]
    return OutlineFieldsSchemaResponse(
        groups={g.key: {"label": g.label, "fields": g.fields} for g in group_list},
        group_list=group_list,
        fields=fields,
    )


# ──────────────────────────────────────────────────────────────
# 불러오기 (지난주 / 1분 묵상 / xlsx) · 검증
#   주의: '/{outline_id}' 보다 먼저 선언해야 한다.
# ──────────────────────────────────────────────────────────────

@router.get("/prefill/previous", response_model=BI.PrefillResult)
def prefill_previous(
    date_text: str | None = Query(None, alias="date",
                                  description="이번 목차 날짜 (예: 2026년 11월 15일). 이 날짜 이전 주보를 찾는다."),
) -> BI.PrefillResult:
    before = _require_date(date_text, optional=True)
    paths = _intake_paths()
    if not paths.issues_root.is_dir():
        raise HTTPException(status_code=404,
                            detail=f"주보 완성본 폴더가 없습니다: {paths.issues_root}")
    result = BI.build_prefill(paths.issues_root, target=before)
    if not result:
        cond = f" ({before} 이전)" if before else ""
        raise HTTPException(
            status_code=404,
            detail=f"'{paths.issues_root / '<연도>'}' 폴더에 읽을 수 있는 YYYYMMDD-호수.hwpx/pdf 주보가 없습니다{cond}.",
        )
    return result


@router.get("/prefill/meditation", response_model=BI.MeditationResult)
def prefill_meditation(
    date_text: str = Query(..., alias="date", description="목차 날짜 (예: 2026년 11월 15일)"),
) -> BI.MeditationResult:
    sunday = _require_date(date_text)
    paths = _intake_paths()
    try:
        return BI.load_meditation(paths.meditation_dir, sunday)
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.get("/prefill/xlsx", response_model=BI.XlsxImportResult)
def prefill_xlsx() -> BI.XlsxImportResult:
    paths = _intake_paths()
    try:
        return BI.import_fields_xlsx(paths.edit_dir / FIELDS_XLSX_NAME)
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=500,
                            detail=f"xlsx를 읽지 못했습니다 ({paths.edit_dir / FIELDS_XLSX_NAME}): {exc}") from exc


@router.post("/validate", response_model=BI.ValidationResult)
def validate_outline(body: ValidateRequest) -> BI.ValidationResult:
    prev: BI.PreviousBulletin | None = None
    notes: list[BI.ValidationIssue] = []
    try:
        paths = _intake_paths()
        sunday = _outline_sunday(body.fields.get("F_날짜"))
        if paths.issues_root.is_dir():
            prev = BI.load_previous(paths.issues_root, before=sunday)
        if not prev:
            notes.append(BI.ValidationIssue(level="info", field="지난주",
                                            message="읽을 수 있는 지난주 주보가 없어 연속성 검사는 건너뜁니다."))
        elif prev.skipped:
            notes.append(BI.ValidationIssue(level="info", field="지난주",
                                            message="읽지 못해 건너뛴 파일: " + "; ".join(prev.skipped)))
    except HTTPException as exc:
        notes.append(BI.ValidationIssue(level="info", field="지난주", message=str(exc.detail)))
    except Exception as exc:  # 폴더 접근 오류 등 — 연속성 검사만 건너뛴다
        prev = None
        notes.append(BI.ValidationIssue(level="info", field="지난주",
                                        message=f"지난주 주보를 읽지 못해 연속성 검사는 건너뜁니다: {exc}"))
    result = BI.validate_values(body.fields, prev, birthday=body.birthday)
    result.issues.extend(notes)
    return result


# ──────────────────────────────────────────────────────────────
# CRUD
# ──────────────────────────────────────────────────────────────

@router.get("", response_model=OutlineListResponse)
async def list_outlines() -> OutlineListResponse:
    data = _load()
    outlines = sorted(
        [OutlineRecord(**o) for o in data.get("outlines", [])],
        key=lambda o: o.updated_at,
        reverse=True,
    )
    return OutlineListResponse(outlines=outlines)


@router.get("/{outline_id}", response_model=OutlineRecord)
async def get_outline(outline_id: str) -> OutlineRecord:
    for item in _load().get("outlines", []):
        if item["id"] == outline_id:
            return OutlineRecord(**item, warnings=_meta_warnings(item.get("meta", {})))
    raise HTTPException(status_code=404, detail="목차를 찾을 수 없습니다.")


@router.post("", response_model=OutlineRecord)
async def save_outline(body: OutlineSaveRequest) -> OutlineRecord:
    warnings = _check_save_body(body)  # 파일을 건드리기 전에 검사한다
    data = _load()
    outlines = data.setdefault("outlines", [])
    now = datetime.now(timezone.utc).isoformat()
    title = body.title or body.date or body.fields.get("F_날짜", "새 목차")
    date_text = body.date or body.fields.get("F_날짜", "")

    if body.id:
        for item in outlines:
            if item["id"] == body.id:
                item["title"] = title
                item["date"] = date_text
                item["fields"] = body.fields
                if body.meta is not None:
                    item["meta"] = body.meta
                item["updated_at"] = now
                _save(data)
                return OutlineRecord(**item, warnings=warnings)
        raise HTTPException(status_code=404, detail="목차를 찾을 수 없습니다.")

    record = {
        "id": uuid.uuid4().hex[:10],
        "title": title,
        "date": date_text,
        "updated_at": now,
        "fields": body.fields,
    }
    if body.meta:
        record["meta"] = body.meta
    outlines.append(record)
    _save(data)
    return OutlineRecord(**record, warnings=warnings)


@router.delete("/{outline_id}")
async def delete_outline(outline_id: str) -> dict[str, str]:
    data = _load()
    outlines = data.get("outlines", [])
    new_list = [o for o in outlines if o["id"] != outline_id]
    if len(new_list) == len(outlines):
        raise HTTPException(status_code=404, detail="목차를 찾을 수 없습니다.")
    data["outlines"] = new_list
    _save(data)
    return {"message": "삭제되었습니다."}
