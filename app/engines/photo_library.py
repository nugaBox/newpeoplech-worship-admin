"""사진 라이브러리(연도\\YYYYMMDD 행사명) 스캔·미리보기·업로드용 변환.

원본 폴더는 읽기만 한다. 썸네일 캐시와 변환 사본은 라이브러리 밖에 둔다.
"""

from __future__ import annotations

import hashlib
import io
import os
import re
import unicodedata
from dataclasses import dataclass
from datetime import date
from pathlib import Path

import pillow_heif
from PIL import Image, ImageOps, UnidentifiedImageError

from app.path_settings import DATA_DIR

pillow_heif.register_heif_opener()

THUMB_CACHE_DIR = DATA_DIR / "photo_thumbs"
THUMB_EDGE = 360
PREVIEW_EDGE = 1600
UPLOAD_MAX_EDGE = 2560
UPLOAD_JPEG_QUALITY = 85
SETTLE_MINUTES = 30

_YEAR_RE = re.compile(r"^\d{4}$")
_EVENT_RE = re.compile(r"^(\d{4})(\d{2})(\d{2})[ _](.+)$")
_IMAGE_EXTS = {".jpg", ".jpeg", ".png", ".heic", ".heif", ".gif", ".webp", ".bmp", ".tif", ".tiff"}
_VIDEO_EXTS = {
    ".mp4", ".mov", ".avi", ".mkv", ".wmv", ".flv", ".webm", ".m4v", ".3gp", ".mpg", ".mpeg", ".mts",
}
_PROBLEM_MESSAGES = {
    "name": "폴더명이 'YYYYMMDD 행사명' 형식이 아닙니다",
    "year": "폴더명의 연도와 상위 연도 폴더가 다릅니다",
    "date": "폴더명의 날짜가 올바르지 않습니다",
}


class PhotoLibraryError(Exception):
    """사용자에게 그대로 보여줄 수 있는 사진 라이브러리 오류."""


@dataclass(frozen=True)
class PhotoEvent:
    event_id: str
    path: Path
    year: str
    date: str
    title: str
    photo_count: int
    excluded_count: int
    newest_mtime: float


@dataclass(frozen=True)
class PhotoFile:
    name: str
    path: Path
    size: int


@dataclass(frozen=True)
class ExcludedFile:
    name: str
    reason: str


@dataclass(frozen=True)
class FolderProblem:
    folder: str
    reason: str


def _is_hidden(name: str) -> bool:
    return name.startswith((".", "@", "#")) or name.lower() in {"desktop.ini", "thumbs.db"}


def _parse_event_name(year: str, folder_name: str) -> tuple[str, str] | str:
    """(날짜, 행사명)을 돌려주고, 형식이 맞지 않으면 문제 코드를 돌려준다."""
    match = _EVENT_RE.match(unicodedata.normalize("NFC", folder_name))
    if not match:
        return "name"
    yy, mm, dd, title = match.groups()
    if yy != year:
        return "year"
    try:
        parsed = date(int(yy), int(mm), int(dd))
    except ValueError:
        return "date"
    return parsed.isoformat(), title.strip()


def _files_in(folder: Path) -> list[os.DirEntry[str]]:
    with os.scandir(folder) as entries:
        files = [e for e in entries if e.is_file() and not _is_hidden(e.name)]
    return sorted(files, key=lambda e: _natural_key(e.name))


def _natural_key(name: str) -> list[tuple[int, int, str]]:
    return [
        (0, int(part), "") if part.isdigit() else (1, 0, part.lower())
        for part in re.split(r"(\d+)", unicodedata.normalize("NFC", name))
        if part
    ]


def _arrived_at(stat: os.stat_result) -> float:
    # 윈도우 st_ctime은 생성 시각(복사·동기화로 이 PC에 들어온 시각)이다.
    return max(stat.st_mtime, stat.st_ctime)


def _build_event(year: str, folder: Path, parsed: tuple[str, str]) -> PhotoEvent:
    # 확장자만 본다. 파일 내용 검사는 행사를 열 때 한다.
    photo_count = excluded = 0
    newest = 0.0
    for file in _files_in(folder):
        newest = max(newest, _arrived_at(file.stat()))
        if Path(file.name).suffix.lower() in _IMAGE_EXTS:
            photo_count += 1
        else:
            excluded += 1
    event_date, title = parsed
    return PhotoEvent(
        event_id=f"{year}/{folder.name}",
        path=folder,
        year=year,
        date=event_date,
        title=title,
        photo_count=photo_count,
        excluded_count=excluded,
        newest_mtime=newest,
    )


def scan_library(root: Path) -> tuple[list[PhotoEvent], list[FolderProblem]]:
    """연도 폴더 아래 행사 폴더를 모은다. 형식이 틀린 폴더는 추정하지 않고 문제로 보고한다."""
    if not root.is_dir():
        raise PhotoLibraryError(f"사진 라이브러리 폴더를 찾을 수 없습니다: {root}")

    events: list[PhotoEvent] = []
    problems: list[FolderProblem] = []
    with os.scandir(root) as entries:
        year_dirs = [e for e in entries if e.is_dir() and _YEAR_RE.match(e.name)]

    for year_dir in year_dirs:
        with os.scandir(year_dir.path) as entries:
            folders = [e for e in entries if e.is_dir() and not _is_hidden(e.name)]
        for folder in folders:
            label = f"{year_dir.name}\\{folder.name}"
            parsed = _parse_event_name(year_dir.name, folder.name)
            if isinstance(parsed, str):
                problems.append(FolderProblem(label, _PROBLEM_MESSAGES[parsed]))
                continue
            events.append(_build_event(year_dir.name, Path(folder.path), parsed))
    events.sort(key=lambda ev: (ev.date, ev.title), reverse=True)
    return events, problems


def resolve_event(root: Path, event_id: str) -> PhotoEvent:
    """event_id(연도/폴더명)를 실제 행사 폴더로 바꾼다. 라이브러리 밖 경로는 받지 않는다."""
    year, sep, folder_name = event_id.partition("/")
    if (
        not sep
        or not _YEAR_RE.match(year)
        or not folder_name
        or folder_name != Path(folder_name).name
        or _is_hidden(folder_name)
    ):
        raise PhotoLibraryError(f"행사 폴더 경로가 올바르지 않습니다: {event_id}")
    folder = root / year / folder_name
    if not folder.is_dir():
        raise PhotoLibraryError(f"행사 폴더를 찾을 수 없습니다: {year}\\{folder_name}")
    parsed = _parse_event_name(year, folder_name)
    if isinstance(parsed, str):
        raise PhotoLibraryError(f"{year}\\{folder_name}: {_PROBLEM_MESSAGES[parsed]}")
    return _build_event(year, folder, parsed)


def _sniff(path: Path) -> str:
    with path.open("rb") as fh:
        head = fh.read(12)
    if head[:3] == b"\xff\xd8\xff":
        return "jpeg"
    if head[:4] == b"\x89PNG":
        return "png"
    if head[4:8] == b"ftyp":
        return "heif"
    return "unknown"


def collect_photos(event: PhotoEvent) -> tuple[list[PhotoFile], list[ExcludedFile]]:
    """폴더 안 파일을 업로드 후보와 제외 파일로 나눈다. 하위 폴더는 보지 않는다."""
    photos: list[PhotoFile] = []
    excluded: list[ExcludedFile] = []
    for entry in _files_in(event.path):
        name = entry.name
        ext = Path(name).suffix.lower()
        size = entry.stat().st_size
        path = Path(entry.path)
        if ext in _VIDEO_EXTS:
            excluded.append(ExcludedFile(name, "동영상"))
        elif ext not in _IMAGE_EXTS:
            excluded.append(ExcludedFile(name, "이미지 파일 아님"))
        elif size <= 0:
            excluded.append(ExcludedFile(name, "빈 파일"))
        else:
            try:
                kind = _sniff(path)
            except OSError as exc:
                excluded.append(ExcludedFile(name, f"읽기 실패: {exc}"))
                continue
            # 확장자만 jpg인 HEIC는 아이폰 공유에서 흔하므로 받아들이고, 그 외 불일치는 제외한다.
            mismatch = (
                (ext in {".jpg", ".jpeg"} and kind not in {"jpeg", "heif"})
                or (ext == ".png" and kind != "png")
                or (ext in {".heic", ".heif"} and kind != "heif")
            )
            if mismatch:
                excluded.append(ExcludedFile(name, "확장자와 파일 내용이 다름"))
            else:
                photos.append(PhotoFile(name, path, size))
    return photos, excluded


def find_photo(event: PhotoEvent, file_name: str) -> PhotoFile:
    if file_name != Path(file_name).name or _is_hidden(file_name):
        raise PhotoLibraryError(f"파일 이름이 올바르지 않습니다: {file_name}")
    path = event.path / file_name
    if not path.is_file() or path.suffix.lower() not in _IMAGE_EXTS:
        raise PhotoLibraryError(f"사진을 찾을 수 없습니다: {file_name}")
    return PhotoFile(file_name, path, path.stat().st_size)


def render_jpeg(path: Path, max_edge: int, quality: int) -> bytes:
    """EXIF 방향을 반영해 긴 변을 줄인 JPEG를 만든다. EXIF(위치 정보 포함)는 남기지 않는다."""
    try:
        with Image.open(path) as source:
            image = ImageOps.exif_transpose(source)
            image.thumbnail((max_edge, max_edge), Image.Resampling.LANCZOS)
            if image.mode in {"RGBA", "LA", "P"}:
                rgba = image.convert("RGBA")
                image = Image.new("RGB", rgba.size, (255, 255, 255))
                image.paste(rgba, mask=rgba.getchannel("A"))
            elif image.mode != "RGB":
                image = image.convert("RGB")
            buffer = io.BytesIO()
            image.save(buffer, format="JPEG", quality=quality, optimize=True)
            return buffer.getvalue()
    except (UnidentifiedImageError, Image.DecompressionBombError, OSError, ValueError) as exc:
        raise PhotoLibraryError(f"사진을 열 수 없습니다: {path.name} ({exc})") from exc


def get_thumbnail(photo: PhotoFile) -> bytes:
    stat = photo.path.stat()
    key = f"{photo.path}|{stat.st_mtime_ns}|{stat.st_size}|{THUMB_EDGE}"
    cached = THUMB_CACHE_DIR / f"{hashlib.sha1(key.encode('utf-8')).hexdigest()}.jpg"
    if cached.is_file():
        return cached.read_bytes()
    data = render_jpeg(photo.path, THUMB_EDGE, 80)
    THUMB_CACHE_DIR.mkdir(parents=True, exist_ok=True)
    temp = cached.with_name(f"{cached.stem}.{os.getpid()}.{id(data)}.tmp")
    temp.write_bytes(data)
    os.replace(temp, cached)
    return data


def get_preview(photo: PhotoFile) -> bytes:
    return render_jpeg(photo.path, PREVIEW_EDGE, 85)


def render_upload(photo: PhotoFile) -> bytes:
    return render_jpeg(photo.path, UPLOAD_MAX_EDGE, UPLOAD_JPEG_QUALITY)
