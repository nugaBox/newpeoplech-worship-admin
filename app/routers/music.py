"""대시보드 음악 플레이어 API — 목록·재생 파일, 목록 관리(파일 추가·유튜브·빼기·순서)."""

from __future__ import annotations

import mimetypes
from pathlib import Path

from fastapi import APIRouter, File, HTTPException, UploadFile
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field

from app.engines import music as M
from app.path_settings import get_resolved_path

router = APIRouter(prefix="/api/music", tags=["music"])

UPLOAD_MAX_FILES = 30


class TrackOut(BaseModel):
    id: str
    title: str
    source: str
    size: int
    file_name: str = ""
    url: str = ""
    duration: float | None = None


class TrackList(BaseModel):
    folder: str
    tracks: list[TrackOut]
    youtube_ready: bool
    removed_folder: str = ""


class YoutubeAdd(BaseModel):
    url: str = Field(min_length=10, max_length=500)


class OrderIn(BaseModel):
    ids: list[str] = Field(max_length=5000)


class UploadResult(BaseModel):
    added: list[TrackOut]
    errors: list[str]


class RemoveResult(BaseModel):
    ok: bool
    moved_to: str


def _youtube_ready() -> bool:
    try:
        import yt_dlp  # type: ignore[import-not-found]  # noqa: F401
    except ImportError:
        return False
    return True


def _folder() -> Path:
    return get_resolved_path("music_dir")


def _list(tracks: list[M.Track]) -> TrackList:
    folder = _folder()
    return TrackList(folder=str(folder), tracks=[TrackOut(**M.track_dict(t)) for t in tracks],
                     youtube_ready=_youtube_ready(), removed_folder=str(folder / M.REMOVED_DIR_NAME))


@router.get("/tracks", response_model=TrackList)
async def list_tracks() -> TrackList:
    try:
        tracks = await run_in_threadpool(M.all_tracks, _folder())
    except M.MusicError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return _list(tracks)


@router.get("/file/{track_id}")
async def track_file(track_id: str) -> FileResponse:
    try:
        path = M.resolve_file(_folder(), track_id)
    except M.MusicError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    media = mimetypes.guess_type(path.name)[0] or ("audio/mp4" if path.suffix.lower() == ".m4a" else "audio/mpeg")
    return FileResponse(path, media_type=media)


@router.put("/order", response_model=TrackList)
async def save_order(body: OrderIn) -> TrackList:
    try:
        tracks = await run_in_threadpool(M.reorder, _folder(), body.ids)
    except M.MusicError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    return _list(tracks)


@router.post("/upload", response_model=UploadResult)
async def upload_files(files: list[UploadFile] = File(...)) -> UploadResult:
    """음악 파일 여러 개를 음악 폴더에 넣는다. 한 파일이 실패해도 나머지는 넣는다."""
    if len(files) > UPLOAD_MAX_FILES:
        raise HTTPException(status_code=400, detail=f"한 번에 {UPLOAD_MAX_FILES}개까지 올릴 수 있습니다(지금 {len(files)}개).")
    folder = _folder()
    added: list[TrackOut] = []
    errors: list[str] = []
    for f in files:
        try:
            t = await run_in_threadpool(M.add_upload, folder, f.filename or "", f.file)
            added.append(TrackOut(**M.track_dict(t)))
        except M.MusicError as exc:
            errors.append(str(exc))
        except OSError as exc:
            errors.append(f"{f.filename}: 저장하지 못했습니다 — {exc}")
        finally:
            await f.close()
    if not added and errors:
        raise HTTPException(status_code=400, detail=" / ".join(errors))
    return UploadResult(added=added, errors=errors)


@router.post("/youtube", response_model=TrackOut)
async def add_youtube(body: YoutubeAdd) -> TrackOut:
    try:
        t = await run_in_threadpool(M.add_youtube, _folder(), body.url)
    except M.MusicError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return TrackOut(**M.track_dict(t))


@router.delete("/tracks/{track_id}", response_model=RemoveResult)
async def remove_track(track_id: str) -> RemoveResult:
    """목록에서 빼기 — 파일은 음악 폴더 안 '_목록에서 뺀 곡' 폴더로 옮긴다(지우지 않음)."""
    try:
        moved = await run_in_threadpool(M.remove_track, _folder(), track_id)
    except M.MusicError as exc:
        raise HTTPException(status_code=404 if "찾을 수 없습니다" in str(exc) else 409, detail=str(exc)) from exc
    return RemoveResult(ok=True, moved_to=moved)
