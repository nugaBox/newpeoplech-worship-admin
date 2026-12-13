"""대시보드 음악 플레이어 — 예배 준비 음악 폴더 하나가 곧 목록이다.

재생은 대시보드(브라우저) <audio>가 한다. 서버는 목록·파일과 목록 관리(추가·빼기·순서)를 맡는다.
- 순서: app/data/music_order.json (파일 이름 목록). 거기 없는 파일(폴더에 직접 넣은 것)은 이름순으로 뒤에 붙는다.
- 파일 추가: 올린 파일을 음악 폴더에 그대로(같은 이름이 있으면 ' (2)').
- 유튜브: yt-dlp로 소리만 받아 음악 폴더에 '아티스트 - 제목.m4a'로 넣는다(ffmpeg 없이 받은 형식 그대로).
- 빼기: 파일을 지우지 않고 음악 폴더 안 '_목록에서 뺀 곡' 폴더로 옮긴다(되살리려면 다시 꺼내면 됨).
"""

from __future__ import annotations

import hashlib
import json
import logging
import re
import shutil
import tempfile
import threading
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import BinaryIO

logger = logging.getLogger(__name__)

AUDIO_EXTS = {".mp3", ".m4a", ".aac", ".wav", ".ogg", ".oga", ".opus", ".flac", ".webm", ".weba"}
DATA_DIR = Path(__file__).resolve().parent.parent / "data"
ORDER_FILE = DATA_DIR / "music_order.json"
REMOVED_DIR_NAME = "_목록에서 뺀 곡"
UPLOAD_MAX_BYTES = 1024 * 1024 * 1024  # 1GB — 합본 플레이리스트 mp3도 들어가게
YOUTUBE_RE = re.compile(r"^https?://(www\.|m\.|music\.)?(youtube\.com|youtu\.be)/", re.I)
_WIN_FORBIDDEN_RE = re.compile(r'[\\/:*?"<>|\x00-\x1f]')
_ARTIST_TAIL_RE = re.compile(r"\s*(-\s*Topic|VEVO)\s*$", re.I)
_LOCK = threading.RLock()


class MusicError(Exception):
    pass


@dataclass
class Track:
    id: str
    title: str
    source: str  # "folder"
    size: int
    file_name: str = ""
    url: str = ""
    duration: float | None = None


def _folder_id(name: str) -> str:
    return "f-" + hashlib.sha1(name.encode("utf-8")).hexdigest()[:12]


def _check_dir(music_dir: Path) -> None:
    if not music_dir.is_dir():
        raise MusicError(f"예배 준비 음악 폴더를 찾을 수 없습니다: {music_dir} — 설정 > 경로 설정 > '예배 준비 음악 폴더'를 확인하세요.")


def _audio_files(music_dir: Path) -> list[Path]:
    _check_dir(music_dir)
    return [p for p in music_dir.iterdir() if p.is_file() and p.suffix.lower() in AUDIO_EXTS]


def _load_order() -> list[str]:
    if not ORDER_FILE.is_file():
        return []
    try:
        data = json.loads(ORDER_FILE.read_text(encoding="utf-8"))
        return [str(x) for x in data] if isinstance(data, list) else []
    except (OSError, ValueError):
        logger.warning("음악 순서 파일을 읽지 못했습니다: %s", ORDER_FILE)
        return []


def _save_order(names: list[str]) -> None:
    ORDER_FILE.parent.mkdir(parents=True, exist_ok=True)
    tmp = ORDER_FILE.with_name(ORDER_FILE.name + ".tmp")
    tmp.write_text(json.dumps(names, ensure_ascii=False, indent=1), encoding="utf-8")
    tmp.replace(ORDER_FILE)


def _ordered(files: list[Path]) -> list[Path]:
    by_name = {p.name: p for p in files}
    out: list[Path] = []
    for name in _load_order():
        p = by_name.pop(name, None)
        if p is not None:
            out.append(p)
    out.extend(sorted(by_name.values(), key=lambda p: p.name))
    return out


def _track(p: Path) -> Track:
    return Track(_folder_id(p.name), p.stem.strip(), "folder", p.stat().st_size, p.name)


def all_tracks(music_dir: Path) -> list[Track]:
    with _LOCK:
        return [_track(p) for p in _ordered(_audio_files(music_dir))]


def resolve_file(music_dir: Path, track_id: str) -> Path:
    if track_id.startswith("f-") and music_dir.is_dir():
        for p in _audio_files(music_dir):
            if _folder_id(p.name) == track_id:
                return p
    raise MusicError(f"곡을 찾을 수 없습니다(폴더에서 지워졌거나 이름이 바뀜): {track_id}")


def _append_to_order(music_dir: Path, name: str) -> None:
    """새 파일을 목록 맨 뒤로 — 지금 보이는 순서를 고정한 뒤 붙인다."""
    names = [p.name for p in _ordered(_audio_files(music_dir)) if p.name != name]
    names.append(name)
    _save_order(names)


def reorder(music_dir: Path, track_ids: list[str]) -> list[Track]:
    with _LOCK:
        files = _ordered(_audio_files(music_dir))
        by_id = {_folder_id(p.name): p for p in files}
        unknown = [i for i in track_ids if i not in by_id]
        if unknown:
            raise MusicError("목록에 없는 곡이 있습니다(다른 곳에서 바뀌었을 수 있음 — 새로고침하세요).")
        if len(set(track_ids)) != len(track_ids):
            raise MusicError("같은 곡이 두 번 들어 있습니다.")
        seen = set(track_ids)
        names = [by_id[i].name for i in track_ids] + [p.name for p in files if _folder_id(p.name) not in seen]
        _save_order(names)
        return all_tracks(music_dir)


def safe_name(text: str, limit: int = 150) -> str:
    name = _WIN_FORBIDDEN_RE.sub(" ", text or "")
    name = re.sub(r"\s+", " ", name).strip().rstrip(". ")
    return name[:limit].rstrip(". ")


def _unique_path(folder: Path, stem: str, ext: str) -> Path:
    path = folder / f"{stem}{ext}"
    n = 2
    while path.exists():
        path = folder / f"{stem} ({n}){ext}"
        n += 1
    return path


def add_upload(music_dir: Path, filename: str, stream: BinaryIO) -> Track:
    """올린 파일을 음악 폴더에 넣고 목록 맨 뒤에 붙인다."""
    _check_dir(music_dir)
    raw = Path((filename or "").replace("\\", "/")).name
    ext = Path(raw).suffix.lower()
    if ext not in AUDIO_EXTS:
        raise MusicError(f"음악 파일만 추가할 수 있습니다({', '.join(sorted(AUDIO_EXTS))}): {raw or '이름 없음'}")
    stem = safe_name(Path(raw).stem)
    if not stem:
        raise MusicError(f"파일 이름을 쓸 수 없습니다: {raw}")
    tmp = tempfile.NamedTemporaryFile(dir=music_dir, prefix=".upload-", suffix=".part", delete=False)  # noqa: SIM115
    tmp_path = Path(tmp.name)
    size = 0
    try:
        with tmp:
            while chunk := stream.read(1024 * 1024):
                size += len(chunk)
                if size > UPLOAD_MAX_BYTES:
                    raise MusicError(f"파일이 너무 큽니다(최대 1GB): {raw}")
                tmp.write(chunk)
        if size == 0:
            raise MusicError(f"빈 파일입니다: {raw}")
        with _LOCK:
            dest = _unique_path(music_dir, stem, ext)
            tmp_path.replace(dest)
            _append_to_order(music_dir, dest.name)
            return _track(dest)
    finally:
        tmp_path.unlink(missing_ok=True)


def remove_track(music_dir: Path, track_id: str) -> str:
    """파일을 '_목록에서 뺀 곡' 폴더로 옮긴다. 옮긴 곳 경로를 돌려준다."""
    with _LOCK:
        src = resolve_file(music_dir, track_id)
        removed = music_dir / REMOVED_DIR_NAME
        removed.mkdir(exist_ok=True)
        dest = _unique_path(removed, src.stem, src.suffix)
        try:
            shutil.move(str(src), str(dest))
        except OSError as exc:
            raise MusicError(f"곡을 옮기지 못했습니다(다른 프로그램이 쓰는 중일 수 있음): {src.name} — {exc}") from exc
        _save_order([n for n in _load_order() if n != src.name])
        return str(dest)


def youtube_file_stem(info: dict) -> str:
    """'아티스트 - 제목'. 제목에 아티스트가 이미 들어 있으면 제목만."""
    title = str(info.get("track") or info.get("title") or "").strip() or str(info.get("id") or "유튜브")
    artist = ""
    for key in ("artist", "creator", "uploader", "channel"):
        val = info.get(key)
        if isinstance(val, list):
            val = ", ".join(str(v) for v in val if v)
        if val and str(val).strip():
            artist = _ARTIST_TAIL_RE.sub("", str(val)).strip()
            break
    stem = f"{artist} - {title}" if artist and artist.casefold() not in title.casefold() else title
    return safe_name(stem) or safe_name(str(info.get("id") or "유튜브")) or "유튜브"


def add_youtube(music_dir: Path, url: str) -> Track:
    """유튜브 주소의 소리만 받아 음악 폴더에 '아티스트 - 제목.확장자'로 넣고 목록 맨 뒤에 붙인다."""
    _check_dir(music_dir)
    url = url.strip()
    if not YOUTUBE_RE.match(url):
        raise MusicError("유튜브 주소(https://www.youtube.com/... 또는 https://youtu.be/...)만 넣을 수 있습니다.")
    try:
        import yt_dlp  # type: ignore[import-not-found]
    except ImportError as exc:
        raise MusicError("yt-dlp가 설치돼 있지 않아 유튜브에서 받을 수 없습니다(관리자에게 설치 요청).") from exc

    DATA_DIR.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="yt-", dir=DATA_DIR) as tmpdir:
        opts = {
            "format": "bestaudio[ext=m4a]/bestaudio[ext=webm]/bestaudio",
            "outtmpl": str(Path(tmpdir) / "%(id)s.%(ext)s"),
            "noplaylist": True,
            "quiet": True,
            "no_warnings": True,
            "noprogress": True,
        }
        try:
            with yt_dlp.YoutubeDL(opts) as ydl:
                info = ydl.extract_info(url, download=True)
                got = Path(ydl.prepare_filename(info))
        except Exception as exc:  # yt-dlp 오류는 종류가 많다
            raise MusicError(f"유튜브에서 받지 못했습니다: {exc}") from exc
        if not got.is_file():
            raise MusicError(f"받은 파일을 찾을 수 없습니다: {got.name}")
        with _LOCK:
            dest = _unique_path(music_dir, youtube_file_stem(info), got.suffix.lower())
            shutil.move(str(got), str(dest))
            _append_to_order(music_dir, dest.name)
            t = _track(dest)
    t.url = url
    t.duration = info.get("duration")
    return t


def track_dict(t: Track) -> dict:
    return asdict(t)
