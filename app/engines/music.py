"""대시보드 음악 플레이어 — 예배 준비 음악 폴더 + 유튜브 주소(yt-dlp로 소리만 받아 둠).

재생은 대시보드(브라우저) <audio>가 한다. 서버는 목록과 파일만 내준다.
유튜브 것은 app/data/music_cache/에 받아 두고(예배 중 끊김 방지), 목록은 같은 폴더의 index.json.
"""

from __future__ import annotations

import hashlib
import json
import logging
import re
import threading
from dataclasses import asdict, dataclass
from pathlib import Path

logger = logging.getLogger(__name__)

AUDIO_EXTS = {".mp3", ".m4a", ".aac", ".wav", ".ogg", ".oga", ".opus", ".flac", ".webm", ".weba"}
CACHE_DIR = Path(__file__).resolve().parent.parent / "data" / "music_cache"
INDEX_FILE = CACHE_DIR / "index.json"
YOUTUBE_RE = re.compile(r"^https?://(www\.|m\.|music\.)?(youtube\.com|youtu\.be)/", re.I)
_LOCK = threading.Lock()


class MusicError(Exception):
    pass


@dataclass
class Track:
    id: str
    title: str
    source: str  # "folder" | "youtube"
    size: int
    url: str = ""  # 유튜브 원래 주소
    duration: float | None = None


def _folder_id(name: str) -> str:
    return "f-" + hashlib.sha1(name.encode("utf-8")).hexdigest()[:12]


def _clean_title(stem: str) -> str:
    return stem.strip()


def folder_tracks(music_dir: Path) -> list[Track]:
    if not music_dir.is_dir():
        raise MusicError(f"예배 준비 음악 폴더를 찾을 수 없습니다: {music_dir} — 설정 > 경로 설정 > '예배 준비 음악 폴더'를 확인하세요.")
    out = []
    for p in sorted(music_dir.iterdir(), key=lambda x: x.name):
        if p.is_file() and p.suffix.lower() in AUDIO_EXTS:
            out.append(Track(_folder_id(p.name), _clean_title(p.stem), "folder", p.stat().st_size))
    return out


def _load_index() -> list[dict]:
    if not INDEX_FILE.is_file():
        return []
    try:
        data = json.loads(INDEX_FILE.read_text(encoding="utf-8"))
        return data if isinstance(data, list) else []
    except (OSError, ValueError):
        logger.warning("음악 캐시 목록을 읽지 못했습니다: %s", INDEX_FILE)
        return []


def _save_index(items: list[dict]) -> None:
    CACHE_DIR.mkdir(parents=True, exist_ok=True)
    tmp = INDEX_FILE.with_suffix(".tmp")
    tmp.write_text(json.dumps(items, ensure_ascii=False, indent=1), encoding="utf-8")
    tmp.replace(INDEX_FILE)


def youtube_tracks() -> list[Track]:
    out = []
    for it in _load_index():
        f = CACHE_DIR / it.get("file", "")
        if f.is_file():
            out.append(Track(it["id"], it.get("title") or it["id"], "youtube", f.stat().st_size,
                             it.get("url", ""), it.get("duration")))
    return out


def all_tracks(music_dir: Path) -> list[Track]:
    return youtube_tracks() + folder_tracks(music_dir)


def resolve_file(music_dir: Path, track_id: str) -> Path:
    if track_id.startswith("f-"):
        for p in music_dir.iterdir() if music_dir.is_dir() else []:
            if p.is_file() and p.suffix.lower() in AUDIO_EXTS and _folder_id(p.name) == track_id:
                return p
    elif track_id.startswith("y-"):
        for it in _load_index():
            if it.get("id") == track_id:
                f = (CACHE_DIR / it.get("file", "")).resolve()
                if f.parent == CACHE_DIR.resolve() and f.is_file():
                    return f
    raise MusicError(f"곡을 찾을 수 없습니다(폴더에서 지워졌거나 이름이 바뀜): {track_id}")


def add_youtube(url: str) -> Track:
    """유튜브 주소의 소리만 받아 캐시에 넣는다(ffmpeg 없이 m4a/webm 그대로 — 브라우저가 바로 재생)."""
    url = url.strip()
    if not YOUTUBE_RE.match(url):
        raise MusicError("유튜브 주소(https://www.youtube.com/... 또는 https://youtu.be/...)만 넣을 수 있습니다.")
    try:
        import yt_dlp  # type: ignore[import-not-found]
    except ImportError as exc:
        raise MusicError("yt-dlp가 설치돼 있지 않아 유튜브 주소를 재생할 수 없습니다(관리자에게 설치 요청).") from exc

    CACHE_DIR.mkdir(parents=True, exist_ok=True)
    opts = {
        "format": "bestaudio[ext=m4a]/bestaudio[ext=webm]/bestaudio",
        "outtmpl": str(CACHE_DIR / "y-%(id)s.%(ext)s"),
        "noplaylist": True,
        "quiet": True,
        "no_warnings": True,
        "noprogress": True,
        "restrictfilenames": True,
    }
    try:
        with yt_dlp.YoutubeDL(opts) as ydl:
            info = ydl.extract_info(url, download=True)
            path = Path(ydl.prepare_filename(info))
    except Exception as exc:  # yt-dlp 오류는 종류가 많다
        raise MusicError(f"유튜브에서 받지 못했습니다: {exc}") from exc
    if not path.is_file():
        raise MusicError(f"받은 파일을 찾을 수 없습니다: {path}")
    track_id = f"y-{info.get('id')}"
    entry = {"id": track_id, "title": info.get("title") or track_id, "url": url, "file": path.name,
             "duration": info.get("duration")}
    with _LOCK:
        items = [it for it in _load_index() if it.get("id") != track_id]
        items.insert(0, entry)
        _save_index(items)
    return Track(track_id, entry["title"], "youtube", path.stat().st_size, url, entry["duration"])


def remove_youtube(track_id: str) -> None:
    with _LOCK:
        items = _load_index()
        keep = [it for it in items if it.get("id") != track_id]
        if len(keep) == len(items):
            raise MusicError(f"유튜브 곡을 찾을 수 없습니다: {track_id}")
        for it in items:
            if it.get("id") == track_id:
                f = CACHE_DIR / it.get("file", "")
                try:
                    f.unlink(missing_ok=True)
                except OSError:
                    logger.warning("캐시 파일을 지우지 못했습니다: %s", f)
        _save_index(keep)


def track_dict(t: Track) -> dict:
    return asdict(t)
