"""교회 사진 관리 — 라이브러리 스캔, 사진 선택, 공동체 앨범 업로드."""

from __future__ import annotations

import logging
import threading
import time
import unicodedata
import uuid
from datetime import date, datetime, timezone
from typing import Literal

from fastapi import APIRouter, HTTPException, Query, Response
from pydantic import BaseModel, Field

from app.config import settings
from app.database import get_connection
from app.engines.album_api import (
    MAX_FILE_BYTES,
    MAX_FILE_COUNT,
    MAX_REQUEST_BYTES,
    AlbumApi,
    AlbumApiError,
    ExistingPost,
    UploadImage,
)
from app.engines.photo_library import (
    SETTLE_MINUTES,
    PhotoEvent,
    PhotoLibraryError,
    collect_photos,
    find_photo,
    get_preview,
    get_thumbnail,
    render_upload,
    resolve_event,
    scan_library,
)
from app.path_settings import get_resolved_path

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/photos", tags=["photos"])

JobState = Literal["running", "done", "duplicate", "failed"]


class PostRecord(BaseModel):
    title: str
    date: str
    photo_count: int | None = None
    seq: str
    public_url: str
    uploaded_at: str


class EventSummary(BaseModel):
    event_id: str
    folder: str
    year: str
    date: str
    title: str
    photo_count: int
    excluded_count: int
    post: PostRecord | None = None


class ProblemItem(BaseModel):
    folder: str
    reason: str


class ScanResponse(BaseModel):
    root: str
    events: list[EventSummary]
    problems: list[ProblemItem]


class PhotoItem(BaseModel):
    name: str
    size: int


class ExcludedItem(BaseModel):
    name: str
    reason: str


class EventDetailResponse(BaseModel):
    event_id: str
    folder: str
    date: str
    title: str
    photos: list[PhotoItem]
    excluded: list[ExcludedItem]
    post: PostRecord | None
    board_checked: bool
    board_message: str
    still_arriving: bool
    settle_minutes: int
    max_file_count: int


class UploadRequest(BaseModel):
    event_id: str = Field(..., min_length=1)
    title: str = Field(..., min_length=1, max_length=200)
    date: str
    files: list[str] = Field(..., min_length=1)


class JobStatus(BaseModel):
    job_id: str
    state: JobState
    message: str
    done: int = 0
    total: int = 0
    post: PostRecord | None = None


_jobs: dict[str, JobStatus] = {}
_jobs_lock = threading.Lock()


def _library_root():
    return get_resolved_path("photo_library_dir")


def _album_api() -> AlbumApi:
    return AlbumApi(settings.siiru_api_base, settings.siiru_api_key)


def _record_key(event_id: str) -> str:
    return unicodedata.normalize("NFC", event_id)


def _load_records() -> dict[str, PostRecord]:
    with get_connection() as conn:
        rows = conn.execute("SELECT * FROM photo_album_posts").fetchall()
    return {row["event_key"]: _row_to_record(row) for row in rows}


def _row_to_record(row) -> PostRecord:
    return PostRecord(
        title=row["title"],
        date=row["event_date"],
        photo_count=row["photo_count"],
        seq=row["seq"],
        public_url=row["public_url"],
        uploaded_at=row["uploaded_at"],
    )


def _load_record(event_id: str) -> PostRecord | None:
    with get_connection() as conn:
        row = conn.execute(
            "SELECT * FROM photo_album_posts WHERE event_key = ?",
            (_record_key(event_id),),
        ).fetchone()
    return _row_to_record(row) if row else None


def _save_record(
    event_id: str, title: str, event_date: str, photo_count: int | None, post: ExistingPost
) -> PostRecord:
    record = PostRecord(
        title=title,
        date=event_date,
        photo_count=photo_count,
        seq=post.seq,
        public_url=post.public_url,
        uploaded_at=datetime.now(timezone.utc).isoformat(),
    )
    with get_connection() as conn:
        conn.execute(
            """
            INSERT INTO photo_album_posts
                (event_key, title, event_date, photo_count, seq, public_url, uploaded_at)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(event_key) DO UPDATE SET
                title = excluded.title,
                event_date = excluded.event_date,
                photo_count = excluded.photo_count,
                seq = excluded.seq,
                public_url = excluded.public_url,
                uploaded_at = excluded.uploaded_at
            """,
            (
                _record_key(event_id),
                record.title,
                record.date,
                record.photo_count,
                record.seq,
                record.public_url,
                record.uploaded_at,
            ),
        )
    return record


def _delete_record(event_id: str) -> None:
    with get_connection() as conn:
        conn.execute(
            "DELETE FROM photo_album_posts WHERE event_key = ?",
            (_record_key(event_id),),
        )


def _resolve_or_404(event_id: str) -> PhotoEvent:
    try:
        return resolve_event(_library_root(), event_id)
    except PhotoLibraryError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


def _folder_label(event: PhotoEvent) -> str:
    return f"{event.year}\\{event.path.name}"


@router.post("/scan", response_model=ScanResponse)
def scan() -> ScanResponse:
    """로컬 폴더만 읽는다. 게시 여부는 업로드 이력으로 표시하고, 서버 확인은 행사를 열 때 한다."""
    root = _library_root()
    try:
        events, problems = scan_library(root)
    except PhotoLibraryError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    records = _load_records()
    return ScanResponse(
        root=str(root),
        events=[
            EventSummary(
                event_id=event.event_id,
                folder=_folder_label(event),
                year=event.year,
                date=event.date,
                title=event.title,
                photo_count=event.photo_count,
                excluded_count=event.excluded_count,
                post=records.get(_record_key(event.event_id)),
            )
            for event in events
        ],
        problems=[ProblemItem(folder=p.folder, reason=p.reason) for p in problems],
    )


@router.get("/event", response_model=EventDetailResponse)
def event_detail(event_id: str = Query(..., min_length=1)) -> EventDetailResponse:
    event = _resolve_or_404(event_id)
    photos, excluded = collect_photos(event)

    # 게시판이 기준이다. 이력이 있으면 그 제목·날짜로, 없으면 폴더의 제목·날짜로 묻는다.
    record = _load_record(event_id)
    query_title = record.title if record else event.title
    query_date = record.date if record else event.date
    board_checked = False
    board_message = ""
    try:
        found = _album_api().find_existing(query_title, query_date)
        board_checked = True
        if found:
            if not record or record.seq != found.seq:
                record = _save_record(event_id, query_title, query_date, None, found)
        elif record:
            _delete_record(event_id)
            record = None
    except AlbumApiError as exc:
        board_message = f"게시판 중복 확인 실패: {exc}"
        logger.warning("공동체 앨범 중복 확인 실패 (%s): %s", event_id, exc)

    return EventDetailResponse(
        event_id=event.event_id,
        folder=_folder_label(event),
        date=event.date,
        title=event.title,
        photos=[PhotoItem(name=p.name, size=p.size) for p in photos],
        excluded=[ExcludedItem(name=x.name, reason=x.reason) for x in excluded],
        post=record,
        board_checked=board_checked,
        board_message=board_message,
        still_arriving=time.time() - event.newest_mtime < SETTLE_MINUTES * 60,
        settle_minutes=SETTLE_MINUTES,
        max_file_count=MAX_FILE_COUNT,
    )


def _image_response(event_id: str, file: str, renderer) -> Response:
    event = _resolve_or_404(event_id)
    try:
        data = renderer(find_photo(event, file))
    except PhotoLibraryError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    return Response(
        content=data,
        media_type="image/jpeg",
        headers={"Cache-Control": "private, max-age=3600"},
    )


@router.get("/thumb")
def thumb(event_id: str = Query(...), file: str = Query(...)) -> Response:
    return _image_response(event_id, file, get_thumbnail)


@router.get("/preview")
def preview(event_id: str = Query(...), file: str = Query(...)) -> Response:
    return _image_response(event_id, file, get_preview)


def _set_job(job_id: str, **changes: object) -> None:
    with _jobs_lock:
        _jobs[job_id] = _jobs[job_id].model_copy(update=changes)


def _run_upload(job_id: str, event: PhotoEvent, payload: UploadRequest, names: list[str]) -> None:
    title = payload.title
    total = len(names)
    try:
        api = _album_api()
        _set_job(job_id, message="게시판 중복 확인 중...")
        found = api.find_existing(title, payload.date)
        if found:
            record = _save_record(event.event_id, title, payload.date, None, found)
            _set_job(
                job_id,
                state="duplicate",
                message="같은 제목·행사일자의 글이 이미 게시판에 있어 올리지 않았습니다.",
                post=record,
            )
            return

        images: list[UploadImage] = []
        request_bytes = 0
        for index, name in enumerate(names, start=1):
            _set_job(job_id, message=f"사진 변환 중... ({index}/{total})", done=index - 1)
            data = render_upload(find_photo(event, name))
            if len(data) > MAX_FILE_BYTES:
                raise PhotoLibraryError(f"변환 후에도 20MB를 넘는 사진입니다: {name}")
            request_bytes += len(data)
            if request_bytes > MAX_REQUEST_BYTES:
                raise PhotoLibraryError(
                    f"선택한 사진이 한 게시글 한도(120MB)를 넘습니다({index}/{total}장째). 사진 수를 줄여 주세요."
                )
            images.append(UploadImage(name, data))

        _set_job(
            job_id,
            done=total,
            message=f"홈페이지로 전송 중... ({request_bytes / 1048576:.1f}MB)",
        )
        post = api.register(title, payload.date, images)
        record = _save_record(event.event_id, title, payload.date, total, post)
        _set_job(job_id, state="done", message=f"{total}장을 공동체 앨범에 게시했습니다.", post=record)
    except AlbumApiError as exc:
        if exc.status == 409:
            seq = exc.existing_seq
            record = None
            if seq:
                record = _save_record(
                    event.event_id,
                    title,
                    payload.date,
                    None,
                    ExistingPost(seq, api.public_url(seq)),
                )
            _set_job(
                job_id,
                state="duplicate",
                message="같은 제목·행사일자의 글이 이미 게시판에 있어 올리지 않았습니다.",
                post=record,
            )
            return
        logger.warning("공동체 앨범 업로드 실패 (%s): %s", event.event_id, exc)
        _set_job(job_id, state="failed", message=str(exc))
    except PhotoLibraryError as exc:
        _set_job(job_id, state="failed", message=str(exc))
    except Exception as exc:  # noqa: BLE001 — 작업 스레드 오류를 화면에 알리고 서버는 유지한다.
        logger.exception("공동체 앨범 업로드 중 예기치 못한 오류 (%s)", event.event_id)
        _set_job(job_id, state="failed", message=f"업로드 중 오류가 발생했습니다: {exc}")


@router.post("/upload", response_model=JobStatus)
def start_upload(payload: UploadRequest) -> JobStatus:
    payload.title = payload.title.strip()
    if not payload.title:
        raise HTTPException(status_code=400, detail="게시글 제목을 입력해 주세요.")
    try:
        date.fromisoformat(payload.date)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail="행사일자가 올바르지 않습니다.") from exc

    wanted = set(payload.files)
    if len(wanted) > MAX_FILE_COUNT:
        raise HTTPException(
            status_code=400,
            detail=f"한 게시글에는 사진을 {MAX_FILE_COUNT}장까지 올릴 수 있습니다 (선택 {len(wanted)}장).",
        )
    event = _resolve_or_404(payload.event_id)
    photos, _excluded = collect_photos(event)
    valid = {photo.name for photo in photos}
    missing = sorted(wanted - valid)
    if missing:
        raise HTTPException(
            status_code=400,
            detail=f"폴더에 없거나 올릴 수 없는 파일입니다: {', '.join(missing[:5])}",
        )
    names = [photo.name for photo in photos if photo.name in wanted]

    try:
        _album_api()
    except AlbumApiError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    with _jobs_lock:
        if any(job.state == "running" for job in _jobs.values()):
            raise HTTPException(status_code=409, detail="다른 업로드가 진행 중입니다. 끝난 뒤 다시 시도해 주세요.")
        job_id = uuid.uuid4().hex
        job = JobStatus(job_id=job_id, state="running", message="업로드 준비 중...", total=len(names))
        _jobs[job_id] = job
    threading.Thread(
        target=_run_upload,
        args=(job_id, event, payload, names),
        daemon=True,
        name=f"album-upload-{job_id[:8]}",
    ).start()
    return job


@router.get("/upload/{job_id}", response_model=JobStatus)
def upload_status(job_id: str) -> JobStatus:
    with _jobs_lock:
        job = _jobs.get(job_id)
    if job is None:
        raise HTTPException(status_code=404, detail="업로드 작업을 찾을 수 없습니다. 서버가 재시작되었을 수 있습니다.")
    return job
