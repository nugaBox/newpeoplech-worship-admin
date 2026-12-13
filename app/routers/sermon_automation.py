"""설교 원고 자동화 API — jubo-finalize(맥·휴대폰 Claude)가 주보 마무리 뒤 원고를 찾고 준비한다.

인증은 `AuthMiddleware`가 /api/automation/* 에 X-Worship-Api-Key로 한다.

    GET  /api/automation/sermons/search?date=YYYY-MM-DD   → 낮·찬양 원고 후보
    POST /api/automation/sermons/prepare                  → 주 폴더에 주일낮예배_<제목>.hwpx·주일찬양예배_<제목>.hwpx, 원고 텍스트
    GET  /api/automation/sermons/file?date=&service=      → 작업본 hwpx 내려받기
    PUT  /api/automation/sermons/file?date=&service=      → 작업본 올리기(덮어쓰기 전 <작업본>_백업.hwpx, 없을 때만)
    GET  /api/automation/sermons/title-image?date=        → 설교 영상 타이틀 JPG(낮 예배) 내려받기
    POST /api/automation/sermons/title-image?date=&force= → 타이틀 JPG 만들기(Photoshop, scripts/make_sermon_title.py)
    POST /api/automation/sermons/video-post?date=&dry_run= → 홈페이지 설교 영상 글 올리기(scripts/upload_sermon_video.py)

원고 색인(문서 첫머리의 제목·본문, 10분마다 자동 갱신):

    GET  /api/automation/sermons/library?q=제목&ref=요한복음 3:16&folder=장실목사  → 원고 찾기
    GET  /api/automation/sermons/library/status                               → 색인 상태
    POST /api/automation/sermons/library/refresh?force=false                  → 지금 다시 훑기
"""

from __future__ import annotations

import logging
from datetime import date
from pathlib import Path
from typing import Literal
from urllib.parse import quote

from fastapi import APIRouter, HTTPException, Query, Request

from app.routers.outlines import KoreanValidationRoute
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field

from app.engines import sermon_files as SF
from app.engines import sermon_index as SI
from app.engines.ppt_com import com_call
from app.routers.outlines import _load as load_outlines, _outline_sunday

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/api/automation/sermons", tags=["automation"],
                   route_class=KoreanValidationRoute)  # 422도 한국어로

Service = Literal["day", "praise"]
SERVICE_FIELDS: dict[str, tuple[str, str, str]] = {
    # 서비스 → (제목 필드, 본문 필드, 이름)
    "day": ("R_A_설교제목", "R_A_본문", "주일낮예배"),
    "praise": ("R_B_설교제목", "R_B_본문", "주일찬양예배"),
}


class Candidate(BaseModel):
    path: str = Field(description="원고 폴더 기준 상대경로")
    name: str
    folder: str
    modified: str | None = None
    score: float
    doc_title: str | None = Field(None, description="문서 첫머리의 제목(색인)")
    doc_reference: str | None = Field(None, description="문서 첫머리의 본문(색인)")


class ServiceSearch(BaseModel):
    title: str
    reference: str
    candidates: list[Candidate] = []
    prepared: list[str] = Field([], description="주 폴더에 이미 있는 작업본 hwpx")
    reason: str | None = Field(None, description="후보가 없을 때 이유")


class SearchResponse(BaseModel):
    date: str
    source_root: str
    source_fallback: bool
    notes: list[str] = []
    week_dir: str
    day: ServiceSearch | None = None
    praise: ServiceSearch | None = None


class PrepareRequest(BaseModel):
    date: str = Field(description="주일 YYYY-MM-DD")
    picks: dict[Service, str] = Field(default_factory=dict,
                                      description="예배별 원고 상대경로(search의 candidates[].path)")


class ServicePrepared(BaseModel):
    title: str
    file: str
    original_file: str | None = Field(None, description="옛 호환용 — _원본.hwpx를 더 만들지 않아 늘 null")
    existing: bool
    source: str | None = None
    converted_seconds: float | None = None
    notes: list[str] = []
    text: str


class PrepareResponse(BaseModel):
    date: str
    week_dir: str
    day: ServicePrepared | None = None
    praise: ServicePrepared | None = None
    errors: dict[str, str] = {}


class LibraryItem(BaseModel):
    path: str = Field(description="원고 폴더 기준 상대경로(prepare의 picks에 그대로 쓸 수 있다)")
    name: str
    folder: str
    title: str = Field(description="문서 첫머리의 제목. 못 찾으면 첫 줄이나 파일명")
    title_source: Literal["label", "first_line", "filename"]
    reference: str | None = Field(None, description="문서의 '본문 :' 표기")
    book: str | None = Field(None, description="성경 권 약칭(예: 요)")
    chapter: int | None = None
    verse_start: int | None = None
    verse_end: int | None = None
    modified: str | None = None
    error: str | None = Field(None, description="문서를 읽지 못한 이유(파일명으로만 색인됨)")
    score: float


class LibrarySearchResponse(BaseModel):
    query: str
    reference: str | None = Field(None, description="알아본 본문(권 장:절)")
    total: int = 0
    note: str | None = None
    results: list[LibraryItem] = []


class LibraryStatus(BaseModel):
    root: str | None
    last_scan: str | None
    last_seconds: float | None
    interval_minutes: int
    scanning: bool
    total: int
    labeled: int = Field(description="'제목 :' 줄에서 제목을 찾은 문서 수")
    with_reference: int = Field(description="본문을 찾은 문서 수")
    errors: int = Field(description="읽지 못한 문서 수(한글 97 이전 형식 등)")


class LibraryRefresh(BaseModel):
    root: str
    total: int
    added: int
    updated: int
    removed: int
    errors: int
    seconds: float
    finished_at: str


class UploadResponse(BaseModel):
    file: str
    backup: str = Field(description="덮어쓰기 전 상태를 둔 <작업본>_백업.hwpx(처음 올릴 때만 만든다)")
    size: int


def _parse_date(text: str) -> date:
    try:
        return date.fromisoformat((text or "").strip())
    except ValueError:
        raise HTTPException(400, f"날짜는 YYYY-MM-DD 형식이어야 합니다(현재: {text!r}).") from None


def _outline_fields(sunday: date) -> dict[str, str]:
    """그 주일 목차의 필드. 같은 날짜가 여럿이면 가장 최근에 고친 것."""
    try:
        outlines = load_outlines().get("outlines", [])
    except (OSError, ValueError) as exc:
        raise HTTPException(500, f"목차 파일을 읽지 못했습니다: {exc}") from exc
    found = [o for o in outlines if _outline_sunday(o.get("date") or o.get("title")) == sunday]
    if not found:
        raise HTTPException(404, f"{sunday.year}년 {sunday.month}월 {sunday.day}일 목차가 없습니다. 먼저 목차를 올려 주세요.")
    found.sort(key=lambda o: o.get("updated_at") or "", reverse=True)
    return found[0].get("fields") or {}


def _title_of(fields: dict[str, str], service: str) -> tuple[str, str]:
    title_key, ref_key, _ = SERVICE_FIELDS[service]
    return (fields.get(title_key) or "").strip(), (fields.get(ref_key) or "").strip()


def _err(exc: SF.SermonFileError) -> HTTPException:
    return HTTPException(exc.status, str(exc))


@router.get("/search", response_model=SearchResponse)
def search_sermons(date: str = Query(..., description="주일 YYYY-MM-DD"),
                   refresh: bool = Query(False, description="원고 폴더를 다시 훑는다(캐시 무시)")) -> SearchResponse:
    sunday = _parse_date(date)
    fields = _outline_fields(sunday)
    try:
        root = SF.resolve_source_root()
        if refresh:
            SF.list_sources(root.path, refresh=True)
    except SF.SermonFileError as exc:
        raise _err(exc) from exc
    folder = SF.week_dir(sunday)
    result = SearchResponse(date=sunday.isoformat(), source_root=str(root.path), source_fallback=root.fallback,
                            notes=[root.note] if root.note else [], week_dir=str(folder))
    for service, (title_key, _, label) in SERVICE_FIELDS.items():
        title, reference = _title_of(fields, service)
        if not title:
            setattr(result, service, ServiceSearch(title="", reference=reference,
                                                   reason=f"목차에 {label} 설교 제목({title_key})이 비어 있습니다."))
            continue
        try:
            candidates = SF.search_candidates(title, root.path, reference=reference)
        except OSError as exc:
            raise HTTPException(503, f"원고 폴더를 읽는 중 오류가 났습니다({root.path}): {exc}") from exc
        work = SF.find_work_file(folder, title, service)
        setattr(result, service, ServiceSearch(
            title=title, reference=reference,
            candidates=[Candidate(**c) for c in candidates],
            prepared=[str(work)] if work else [],
            reason=None if candidates else f"원고 폴더에 '{title}'과 비슷한 파일명이 없습니다.",
        ))
    return result


@router.post("/prepare", response_model=PrepareResponse)
def prepare_sermons(body: PrepareRequest) -> PrepareResponse:
    sunday = _parse_date(body.date)
    fields = _outline_fields(sunday)
    folder = SF.week_dir(sunday)
    response = PrepareResponse(date=sunday.isoformat(), week_dir=str(folder))
    root = None
    for service in ("day", "praise"):
        title, _ = _title_of(fields, service)
        rel = body.picks.get(service)
        if not title:
            if rel:
                response.errors[service] = f"목차에 {SERVICE_FIELDS[service][2]} 설교 제목이 비어 있어 만들지 않았습니다."
            continue
        # 고르지 않았고 이미 준비된 작업본도 없으면 건너뛴다
        if not rel and not SF.find_work_file(folder, title, service):
            continue
        try:
            if rel and root is None:
                root = SF.resolve_source_root()
            # 한글 COM 변환이 있을 수 있어 COM 초기화를 짝지어 부른다. 실패해도 다른 예배는 계속.
            r = com_call(SF.prepare_service, sunday, title, root.path if root else None, rel, service)
        except SF.SermonFileError as exc:
            response.errors[service] = str(exc)
            continue
        except Exception as exc:  # 한글 COM 오류 등 — 서버는 계속 돈다
            logger.exception("설교 원고 준비 실패 (%s)", service)
            response.errors[service] = f"원고 준비 중 오류가 났습니다(한글 변환 등): {exc}"
            continue
        notes = list(r.notes or [])
        if root and root.note and rel and not r.existing:
            notes.append(root.note)
        setattr(response, service, ServicePrepared(
            title=title, file=r.file, original_file=None, existing=r.existing,
            source=r.source, converted_seconds=r.converted_seconds, notes=notes, text=r.text))
    if response.day is None and response.praise is None and not response.errors:
        raise HTTPException(400, "picks에 원고 경로가 없고 주 폴더에 준비된 작업본도 없습니다.")
    return response


def _work_file(date_text: str, service: str) -> tuple[str, Path]:
    sunday = _parse_date(date_text)
    title, _ = _title_of(_outline_fields(sunday), service)
    if not title:
        raise HTTPException(404, f"목차에 {SERVICE_FIELDS[service][2]} 설교 제목이 비어 있습니다.")
    work = SF.find_work_file(SF.week_dir(sunday), title, service)
    if not work:
        try:
            want = SF.work_filename(service, title)
        except SF.SermonFileError:
            want = f"'{title}' 작업본 hwpx"
        raise HTTPException(404, f"{SF.week_dir(sunday)}에 {want}가 없습니다(예전 이름 '{title}.hwpx'도 없음). "
                                 "먼저 prepare를 부르세요.")
    return title, work


@router.get("/file")
def download_sermon_file(date: str = Query(...), service: Service = Query(...)) -> FileResponse:
    _, work = _work_file(date, service)
    return FileResponse(work, media_type="application/octet-stream",
                        headers={"Content-Disposition": f"attachment; filename*=UTF-8''{quote(work.name)}"})


@router.get("/title-image")
def download_title_image(date: str = Query(..., description="주일 YYYY-MM-DD")) -> FileResponse:
    """그 주 설교 원고 폴더의 YYYYMMDD-주일낮예배 설교-Title.jpg (예배 PPT를 만들 때 생기거나 사람이 넣은 것)."""
    from app.config import settings
    from app.engines import sermon_title as ST

    sunday = _parse_date(date)
    path = ST.output_path(Path(settings.sermon_video_root), sunday)
    if not path.is_file():
        raise HTTPException(404, f"설교 타이틀 JPG가 없습니다: {path}")
    return FileResponse(path, media_type="image/jpeg",
                        headers={"Content-Disposition": f"attachment; filename*=UTF-8''{quote(path.name)}"})


class ScriptRun(BaseModel):
    returncode: int
    output: str


def _run_script(args: list[str], timeout: int) -> ScriptRun:
    """scripts/*.py 를 이 PC의 python.exe로 돌리고 출력을 돌려준다(서버는 pythonw로 떠 있을 수 있음)."""
    import subprocess
    import sys

    root = Path(__file__).resolve().parents[2]
    exe = Path(sys.executable)
    if exe.name.lower() == "pythonw.exe" and (exe.parent / "python.exe").is_file():
        exe = exe.parent / "python.exe"
    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    try:
        p = subprocess.run([str(exe), "-X", "utf8", *args], cwd=str(root), capture_output=True,
                           timeout=timeout, creationflags=flags)
    except subprocess.TimeoutExpired:
        raise HTTPException(504, f"{args[0]} 이(가) {timeout}초 안에 끝나지 않았습니다.")
    out = (p.stdout + p.stderr).decode("utf-8", errors="replace")
    return ScriptRun(returncode=p.returncode, output=out[-8000:])


@router.post("/title-image", response_model=ScriptRun)
def make_title_image(date: str = Query(..., description="주일 YYYY-MM-DD"),
                     force: bool = Query(False, description="사람이 만든 JPG도 덮어쓰기")) -> ScriptRun:
    """설교 영상 타이틀 JPG를 PSD로 만든다(Photoshop COM). 결과는 GET /title-image 로 받는다."""
    _parse_date(date)
    args = ["scripts/make_sermon_title.py", "--date", date] + (["--force"] if force else [])
    return _run_script(args, timeout=300)


@router.post("/video-post", response_model=ScriptRun)
def post_sermon_video(date: str = Query(..., description="주일 YYYY-MM-DD"),
                      dry_run: bool = Query(True, description="true면 보낼 값만 보여 줌"),
                      no_image: bool = Query(False), force: bool = Query(False)) -> ScriptRun:
    """홈페이지 '설교 영상' 게시판에 낮 예배 글을 올린다(승인대기). 키는 이 PC 환경변수 SIIRU_API_KEY."""
    _parse_date(date)
    args = ["scripts/upload_sermon_video.py", "--date", date]
    args += (["--dry-run"] if dry_run else []) + (["--no-image"] if no_image else []) + (["--force"] if force else [])
    return _run_script(args, timeout=120)


@router.put("/file", response_model=UploadResponse)
async def upload_sermon_file(request: Request, date: str = Query(...), service: Service = Query(...)) -> UploadResponse:
    _, work = _work_file(date, service)
    declared = request.headers.get("content-length")
    if declared and declared.isdigit() and int(declared) > SF.MAX_UPLOAD_BYTES:
        raise HTTPException(413, "파일이 너무 큽니다(최대 32MB).")
    chunks: list[bytes] = []
    size = 0
    async for chunk in request.stream():
        size += len(chunk)
        if size > SF.MAX_UPLOAD_BYTES:
            raise HTTPException(413, "파일이 너무 큽니다(최대 32MB).")
        chunks.append(chunk)
    data = b"".join(chunks)
    try:
        backup = SF.upload_work_file(work, data)
    except SF.SermonFileError as exc:
        raise _err(exc) from exc
    except OSError as exc:
        raise HTTPException(500, f"작업본 저장 중 오류가 났습니다({work}): {exc}") from exc
    return UploadResponse(file=str(work), backup=backup, size=len(data))


@router.get("/library", response_model=LibrarySearchResponse)
def search_library(q: str = Query("", description="설교 제목(일부만 써도 된다). '요 3:16'처럼 쓰면 본문으로 찾는다"),
                   ref: str = Query("", description="성경 본문(예: 요한복음 3:16, 시 23, 롬 8:28-30)"),
                   folder: str = Query("", description="폴더 이름 일부(예: 장실목사, ★원고 타이핑)"),
                   limit: int = Query(20, ge=1, le=200)) -> LibrarySearchResponse:
    if not q.strip() and not ref.strip():
        raise HTTPException(400, "q(제목)나 ref(본문) 중 하나는 있어야 합니다.")
    try:
        SI.ensure_built()
    except SF.SermonFileError as exc:
        raise _err(exc) from exc
    return LibrarySearchResponse(**SI.search(q, ref, folder, limit))


@router.get("/library/status", response_model=LibraryStatus)
def library_status() -> LibraryStatus:
    return LibraryStatus(**SI.status())


@router.post("/library/refresh", response_model=LibraryRefresh)
def refresh_library(force: bool = Query(False, description="바뀌지 않은 파일도 다시 읽는다")) -> LibraryRefresh:
    try:
        stats = SI.scan(force=force)
    except SF.SermonFileError as exc:
        raise _err(exc) from exc
    except OSError as exc:
        raise HTTPException(503, f"원고 폴더를 읽는 중 오류가 났습니다: {exc}") from exc
    return LibraryRefresh(**stats.__dict__)
