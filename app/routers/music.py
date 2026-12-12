"""대시보드 음악 플레이어 API."""

from __future__ import annotations

import mimetypes

from fastapi import APIRouter, HTTPException
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field

from app.engines import music as M
from app.path_settings import get_resolved_path

router = APIRouter(prefix="/api/music", tags=["music"])


class TrackOut(BaseModel):
    id: str
    title: str
    source: str
    size: int
    url: str = ""
    duration: float | None = None


class TrackList(BaseModel):
    folder: str
    tracks: list[TrackOut]
    youtube_ready: bool


class YoutubeAdd(BaseModel):
    url: str = Field(min_length=10, max_length=500)


def _youtube_ready() -> bool:
    try:
        import yt_dlp  # type: ignore[import-not-found]  # noqa: F401
    except ImportError:
        return False
    return True


@router.get("/tracks", response_model=TrackList)
async def list_tracks() -> TrackList:
    folder = get_resolved_path("music_dir")
    try:
        tracks = await run_in_threadpool(M.all_tracks, folder)
    except M.MusicError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return TrackList(folder=str(folder), tracks=[TrackOut(**M.track_dict(t)) for t in tracks],
                     youtube_ready=_youtube_ready())


@router.get("/file/{track_id}")
async def track_file(track_id: str) -> FileResponse:
    try:
        path = M.resolve_file(get_resolved_path("music_dir"), track_id)
    except M.MusicError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    media = mimetypes.guess_type(path.name)[0] or ("audio/mp4" if path.suffix.lower() == ".m4a" else "audio/mpeg")
    return FileResponse(path, media_type=media)


@router.post("/youtube", response_model=TrackOut)
async def add_youtube(body: YoutubeAdd) -> TrackOut:
    try:
        t = await run_in_threadpool(M.add_youtube, body.url)
    except M.MusicError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return TrackOut(**M.track_dict(t))


@router.delete("/youtube/{track_id}")
async def remove_youtube(track_id: str) -> dict[str, bool]:
    try:
        await run_in_threadpool(M.remove_youtube, track_id)
    except M.MusicError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    return {"ok": True}
