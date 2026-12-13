"""설교 원고 파일 — 원고 폴더 검색, 그 주 폴더에 hwpx 준비, 작업본 내려받기·올리기.

- 원본 루트(`sermon_source_dir`, 보통 UNC)에서 주보 설교 제목과 비슷한 .hwp/.hwpx 후보를 찾는다.
  UNC가 안 열리면 로컬 동기화 폴더(`sermon_source_fallback_dir`)를 쓴다.
- 그 주 폴더 `<sermon_video_root>\\YYYY\\YYYYMMDD` 에 작업본 `주일낮예배_<제목>.hwpx`·`주일찬양예배_<제목>.hwpx`를
  하나씩 둔다(2026-12-12부터 `_원본.hwpx`는 만들지 않는다). 파일명에서 제목의 '^'(PPT 줄바꿈 표시)는 띄어쓰기,
  Windows가 못 쓰는 글자(\\ / : * ? " < > |)는 뺀다. .hwp 원본은 한글 COM으로 hwpx 변환한다(임시 폴더에서 변환 후 옮김).
- 예전 주의 `<제목>.hwpx`(접두 없는 이름)도 작업본으로 찾는다. `_원본`·`_백업`·`_형광펜전백업`은 작업본이 아니다.
- 이미 있는 파일은 덮어쓰지 않는다. 작업본 올리기는 덮어쓰기 전에 `<작업본 이름>_백업.hwpx` 하나를 남긴다
  (없을 때만 — 처음 올리기 전 상태를 지킨다).
"""

from __future__ import annotations

import difflib
import io
import logging
import os
import re
import shutil
import tempfile
import threading
import uuid
import time
import zipfile
from concurrent.futures import ThreadPoolExecutor, TimeoutError as FutureTimeout
from dataclasses import dataclass
from datetime import date, datetime
from pathlib import Path
from typing import Any
from xml.etree import ElementTree as ET

from app.config import settings

logger = logging.getLogger(__name__)

SOURCE_SUFFIXES = {".hwp", ".hwpx"}
HWPX_MIMETYPE = b"application/hwp+zip"
MAX_UPLOAD_BYTES = 32 * 1024 * 1024
SCAN_TTL = 5 * 60
TOP_N = 5
MIN_SCORE = 0.25
UNC_CHECK_TIMEOUT = 8.0
ORIGINAL_SUFFIX = "_원본"  # 예전 prepare가 만든 원본 — 작업본 찾기에서 빼려고만 남겨 둔다
HIGHLIGHT_BACKUP_SUFFIX = "_형광펜전백업"  # 예전 업로드가 만든 백업 — 작업본 찾기에서 빼려고만 남겨 둔다
BACKUP_SUFFIX = "_백업"  # 작업본 올리기 전 상태(작업본마다 하나)
# 예배별 작업본 파일명 접두: 주일낮예배_<제목>.hwpx / 주일찬양예배_<제목>.hwpx
SERVICE_FILE_PREFIX = {"day": "주일낮예배", "praise": "주일찬양예배"}
# 작업본이 아닌 파일(원본·백업) 표시
_NON_WORK_RE = re.compile(r"(_원본|_형광펜전백업|_백업(-\d{6})?)$")
_WIN_FORBIDDEN_RE = re.compile(r'[\\/:*?"<>|\x00-\x1f]')


class SermonFileError(Exception):
    """사용자에게 그대로 보여 줄 오류. status는 HTTP 상태 코드."""

    def __init__(self, message: str, status: int = 400) -> None:
        super().__init__(message)
        self.status = status


# ──────────────────────────────────────────────────────────────
# 원본 루트와 폴더 훑기(캐시)
# ──────────────────────────────────────────────────────────────

@dataclass(frozen=True)
class SourceRoot:
    path: Path
    fallback: bool
    note: str = ""


@dataclass(frozen=True)
class SourceEntry:
    rel: str          # 루트 기준 상대경로(역슬래시)
    name: str
    folder: str
    mtime: float


_scan_cache: dict[str, tuple[float, list[SourceEntry]]] = {}
_scan_lock = threading.Lock()


def _is_dir_with_timeout(path: Path, timeout: float = UNC_CHECK_TIMEOUT) -> bool:
    """UNC 경로는 네트워크가 끊기면 오래 멈출 수 있어 시간 제한을 둔다."""
    pool = ThreadPoolExecutor(max_workers=1)
    try:
        return bool(pool.submit(path.is_dir).result(timeout=timeout))
    except FutureTimeout:
        logger.warning("원고 폴더 확인 시간 초과: %s", path)
        return False
    except OSError:
        return False
    finally:
        pool.shutdown(wait=False)


def resolve_source_root() -> SourceRoot:
    primary = Path(settings.sermon_source_dir) if settings.sermon_source_dir else None
    fallback = Path(settings.sermon_source_fallback_dir) if settings.sermon_source_fallback_dir else None
    if primary and _is_dir_with_timeout(primary):
        return SourceRoot(primary, False)
    if fallback and _is_dir_with_timeout(fallback):
        return SourceRoot(fallback, True,
                          f"원고 폴더 {primary}에 접근할 수 없어 로컬 동기화 폴더 {fallback}를 썼습니다.")
    raise SermonFileError(
        f"설교 원고 폴더에 접근할 수 없습니다: {primary} (대체 경로 {fallback}도 없음). "
        "NAS(churchCloud) 연결이나 .env SERMON_SOURCE_DIR을 확인하세요.", status=503)


def _excluded_dirs() -> list[str]:
    return [p.strip().strip("\\/").replace("/", "\\").casefold()
            for p in settings.sermon_exclude_dirs.split(",") if p.strip()]


def _scan(root: Path) -> list[SourceEntry]:
    excluded = _excluded_dirs()
    entries: list[SourceEntry] = []
    for dirpath, dirnames, filenames in os.walk(root):
        rel_dir = os.path.relpath(dirpath, root)
        rel_dir = "" if rel_dir == "." else rel_dir
        # 제외 폴더는 하위까지 들어가지 않는다
        dirnames[:] = [d for d in dirnames
                       if os.path.join(rel_dir, d).casefold() not in excluded and not d.startswith(".")]
        for fn in filenames:
            if fn.startswith(("~$", ".")) or Path(fn).suffix.lower() not in SOURCE_SUFFIXES:
                continue
            try:
                mtime = os.path.getmtime(os.path.join(dirpath, fn))
            except OSError:
                mtime = 0.0
            entries.append(SourceEntry(os.path.join(rel_dir, fn), fn, rel_dir, mtime))
    return entries


def list_sources(root: Path, refresh: bool = False) -> list[SourceEntry]:
    key = str(root).casefold()
    with _scan_lock:
        hit = _scan_cache.get(key)
        if hit and not refresh and time.monotonic() - hit[0] < SCAN_TTL:
            return hit[1]
        entries = _scan(root)
        _scan_cache[key] = (time.monotonic(), entries)
        return entries


# ──────────────────────────────────────────────────────────────
# 제목 비교 점수
# ──────────────────────────────────────────────────────────────

_LEAD_NUM_RE = re.compile(r"^\s*\d+(?:-\d+)?\s*[.\-_)]\s*")
_ISSUE_RE = re.compile(r"\(\s*제?\s*\d+\s*호\s*\)")
_AUTHOR_RE = re.compile(r"^[^\s\-_]{2,8}목사\s*-\s*")
_SERVICE_PREFIX_RE = re.compile(r"^(주일낮예배|주일오후예배|주일찬양예배|수요예배|금요기도회)_")
_WORD_RE = re.compile(r"[0-9A-Za-z가-힣]+")


def clean_name(name: str) -> str:
    """파일명에서 확장자·앞 번호·(제NNN호)·설교자/예배 접두를 뺀다."""
    stem = Path(name).stem if Path(name).suffix.lower() in SOURCE_SUFFIXES else name
    stem = _ISSUE_RE.sub(" ", stem)
    stem = _LEAD_NUM_RE.sub("", stem)
    stem = _AUTHOR_RE.sub("", stem)
    stem = _SERVICE_PREFIX_RE.sub("", stem)
    return stem.strip()


def _compact(text: str) -> str:
    return "".join(_WORD_RE.findall(text)).casefold()


def _words(text: str) -> list[str]:
    return [w.casefold() for w in _WORD_RE.findall(text) if len(w) >= 2]


def _word_match(a: str, b: str) -> float:
    """같으면 1, 한쪽이 다른 쪽을 품으면 0.9, 앞 2~3글자 어간이 같으면 0.6~0.75 ('채우십시다'↔'채우라')."""
    if a == b:
        return 1.0
    if len(a) >= 2 and len(b) >= 2 and (a in b or b in a):
        return 0.9
    common = len(os.path.commonprefix([a, b]))
    if common >= 3:
        return 0.75
    if common >= 2:
        return 0.6
    return 0.0


def score_title(title: str, name: str, mtime: float = 0.0, now: float | None = None) -> float:
    cleaned = clean_name(name)
    ratio = difflib.SequenceMatcher(None, _compact(title), _compact(cleaned)).ratio()
    tw, nw = _words(title), _words(cleaned)
    overlap = (sum(max((_word_match(t, n) for n in nw), default=0.0) for t in tw) / len(tw)) if tw else 0.0
    # 최근 수정 가중치: 1년 안이면 최대 0.03, 5년 지나면 0
    age_days = max(0.0, ((now or time.time()) - mtime) / 86400) if mtime else 9999
    recency = 0.03 * max(0.0, 1 - age_days / 1825)
    return round(0.55 * ratio + 0.42 * overlap + recency, 3)


def _index_rows() -> dict[str, dict[str, Any]]:
    """원고 색인(문서 첫머리 제목·본문). 아직 없거나 읽지 못하면 빈 dict — 파일명만으로 찾는다."""
    from app.engines import sermon_index
    try:
        return {r["path"]: r for r in sermon_index.all_rows()}
    except Exception:
        logger.warning("원고 색인을 읽지 못해 파일명만으로 찾습니다", exc_info=True)
        return {}


def search_candidates(title: str, root: Path, limit: int = TOP_N, reference: str = "") -> list[dict[str, Any]]:
    """파일명과 문서 안 제목 중 더 잘 맞는 쪽으로 점수를 매기고, 본문(권·장·절)이 맞으면 조금 더 준다."""
    from app.engines.sermon_index import parse_reference_loose, reference_score

    now = time.time()
    index = _index_rows()
    want = parse_reference_loose(reference) if reference else None
    scored: list[tuple[float, SourceEntry, dict[str, Any] | None]] = []
    for e in list_sources(root):
        row = index.get(e.rel)
        s = score_title(title, e.name, e.mtime, now)
        if row:
            s = max(s, score_title(title, row["title"], e.mtime, now))
            if want and want.abbr:
                s += 0.15 * reference_score(want, row)
        scored.append((round(s, 3), e, row))
    scored = [x for x in scored if x[0] >= MIN_SCORE]
    scored.sort(key=lambda x: (-x[0], -x[1].mtime))
    return [{
        "path": e.rel,
        "name": e.name,
        "folder": e.folder,
        "modified": datetime.fromtimestamp(e.mtime).isoformat(timespec="seconds") if e.mtime else None,
        "score": s,
        "doc_title": row["title"] if row else None,
        "doc_reference": row["reference"] if row else None,
    } for s, e, row in scored[:limit]]


# ──────────────────────────────────────────────────────────────
# 그 주 폴더
# ──────────────────────────────────────────────────────────────

def video_root() -> Path:
    return Path(settings.sermon_video_root)


def week_dir(sunday: date) -> Path:
    return video_root() / f"{sunday:%Y}" / f"{sunday:%Y%m%d}"


def safe_filename(title: str) -> str:
    """제목 → 파일명 부분. '^'(PPT 줄바꿈 표시)는 띄어쓰기, Windows 금지 글자는 빼고, 연속 공백은 하나로,
    끝의 마침표·공백은 뗀다."""
    name = re.sub(r"\s+", " ", (title or "").replace("^", " "))  # 줄바꿈·탭도 띄어쓰기로(금지 글자로 지우기 전에)
    name = _WIN_FORBIDDEN_RE.sub("", name)
    name = re.sub(r"\s+", " ", name).strip().rstrip(". ")
    if not name:
        raise SermonFileError(f"설교 제목으로 파일명을 만들 수 없습니다: {title!r}")
    return name[:120].rstrip(". ")


def work_filename(service: str, title: str) -> str:
    """예배별 작업본 파일명: 주일낮예배_<제목>.hwpx / 주일찬양예배_<제목>.hwpx."""
    if service not in SERVICE_FILE_PREFIX:
        raise SermonFileError(f"알 수 없는 예배입니다: {service!r} (day 또는 praise)")
    return f"{SERVICE_FILE_PREFIX[service]}_{safe_filename(title)}.hwpx"


def is_work_name(stem: str) -> bool:
    return not _NON_WORK_RE.search(stem) and not stem.startswith("~$")


def _split_prefix(stem: str) -> tuple[str | None, str]:
    """'주일낮예배_제목' → ('day', '제목'). 접두가 없으면 (None, stem)."""
    for svc, prefix in SERVICE_FILE_PREFIX.items():
        if stem.startswith(prefix + "_"):
            return svc, stem[len(prefix) + 1:]
    return None, stem


def _best_match(target: str, items: list[tuple[Path, str]]) -> Path | None:
    """(경로, 비교할 이름) 중 글자만 같은 것, 없으면 아주 비슷한 것(0.9 이상, 문장부호 차이 등)."""
    for p, name in items:
        if _compact(name) == target:
            return p
    best = max(items, key=lambda it: difflib.SequenceMatcher(None, target, _compact(it[1])).ratio(), default=None)
    if best and difflib.SequenceMatcher(None, target, _compact(best[1])).ratio() >= 0.9:
        return best[0]
    return None


def find_work_file(folder: Path, title: str, service: str | None = None) -> Path | None:
    """주 폴더에서 그 예배·제목의 작업본 hwpx(원본·백업 제외).

    1) `주일낮예배_<제목>.hwpx`(service의 접두) — 낮·찬양 제목이 같아도 섞이지 않는다.
    2) 예전 이름 `<제목>.hwpx`(접두 없음, 2026-12-12 이전 주) — 다른 예배 접두가 붙은 파일은 보지 않는다.
    service가 없으면 어느 예배 접두든 본다(옛 호출 호환).
    """
    if not folder.is_dir():
        return None
    target = _compact(safe_filename(title))
    if service is not None:
        exact = folder / work_filename(service, title)
        if exact.is_file():
            return exact
    works = [p for p in folder.glob("*.hwpx") if p.is_file() and is_work_name(p.stem)]
    prefixed: list[tuple[Path, str]] = []
    legacy: list[tuple[Path, str]] = []
    for p in works:
        svc, rest = _split_prefix(p.stem)
        if svc is None:
            legacy.append((p, rest))
        elif service is None or svc == service:
            prefixed.append((p, rest))
    return _best_match(target, prefixed) or _best_match(target, legacy)


def backup_of(work: Path) -> Path:
    return work.with_name(f"{work.stem}{BACKUP_SUFFIX}{work.suffix}")


# ──────────────────────────────────────────────────────────────
# 경로 검사
# ──────────────────────────────────────────────────────────────

def resolve_source_file(root: Path, rel: str) -> Path:
    """루트 기준 상대경로 → 실제 경로. 루트 밖(.., 절대경로, 드라이브)으로 나가면 거부."""
    rel = (rel or "").strip().replace("/", "\\")
    if not rel:
        raise SermonFileError("원고 경로가 비어 있습니다.")
    pure = Path(rel)
    if pure.is_absolute() or pure.drive or rel.startswith("\\") or ".." in pure.parts:
        raise SermonFileError(f"원고 경로는 원고 폴더 기준 상대경로여야 합니다(.. 금지): {rel}")
    full = (root / pure).resolve()
    root_abs = root.resolve()
    try:
        inside = os.path.commonpath([os.path.normcase(str(full)), os.path.normcase(str(root_abs))]) \
            == os.path.normcase(str(root_abs))
    except ValueError:
        inside = False
    if not inside:
        raise SermonFileError(f"원고 폴더 밖의 경로는 쓸 수 없습니다: {rel}")
    if full.suffix.lower() not in SOURCE_SUFFIXES:
        raise SermonFileError(f"한글 원고(.hwp/.hwpx)만 쓸 수 있습니다: {rel}")
    if not full.is_file():
        raise SermonFileError(f"원고 폴더에 그 파일이 없습니다: {root}\\{rel}", status=404)
    return full


# ──────────────────────────────────────────────────────────────
# hwpx 텍스트·검사
# ──────────────────────────────────────────────────────────────

def _local(tag: str) -> str:
    return tag.rsplit("}", 1)[-1]


def _t_text(t: ET.Element) -> str:
    parts = [t.text or ""]
    for child in t:
        name = _local(child.tag)
        if name == "tab":
            parts.append("\t")
        elif name == "lineBreak":
            parts.append("\n")
        parts.append(child.tail or "")
    return "".join(parts)


def hwpx_text(data: bytes | Path) -> str:
    """Contents/section*.xml 의 <hp:t>를 문단(<hp:p>)마다 한 줄로 이어 붙인다."""
    src = io.BytesIO(data) if isinstance(data, bytes) else data
    with zipfile.ZipFile(src) as z:
        names = [n for n in z.namelist() if re.fullmatch(r"Contents/section\d+\.xml", n)]
        names.sort(key=lambda n: int(re.search(r"\d+", n.rsplit("/", 1)[-1]).group()))
        lines: list[str] = []
        for n in names:
            root = ET.fromstring(z.read(n))
            for p in root.iter():
                if _local(p.tag) != "p":
                    continue
                text = "".join(_t_text(t) for run in p if _local(run.tag) == "run"
                               for t in run if _local(t.tag) == "t")
                lines.append(text)
    # 빈 문단은 한 줄 공백으로 남기되 연속된 빈 줄은 줄인다
    return re.sub(r"\n{3,}", "\n\n", "\n".join(lines)).strip()


def check_hwpx_bytes(data: bytes) -> None:
    if not data:
        raise SermonFileError("올린 파일이 비어 있습니다.")
    if len(data) > MAX_UPLOAD_BYTES:
        raise SermonFileError(f"파일이 너무 큽니다({len(data) // 1024 // 1024}MB, 최대 32MB).", status=413)
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as z:
            if "mimetype" not in z.namelist():
                raise SermonFileError("hwpx가 아닙니다: zip 안에 mimetype이 없습니다.")
            mime = z.read("mimetype").strip()
            if mime != HWPX_MIMETYPE:
                raise SermonFileError(f"hwpx가 아닙니다: mimetype이 {mime.decode(errors='replace')!r}입니다.")
            if not any(re.fullmatch(r"Contents/section\d+\.xml", n) for n in z.namelist()):
                raise SermonFileError("hwpx에 본문(Contents/section0.xml)이 없습니다.")
            bad = z.testzip()
            if bad:
                raise SermonFileError(f"hwpx 압축이 깨져 있습니다: {bad}")
    except zipfile.BadZipFile as exc:
        raise SermonFileError("hwpx(zip) 파일이 아닙니다.") from exc


# ──────────────────────────────────────────────────────────────
# hwp → hwpx 변환 (한글 COM)
# ──────────────────────────────────────────────────────────────

def convert_hwp_to_hwpx(src: Path, dst: Path) -> float:
    """한글 COM으로 .hwp를 .hwpx로 저장한다. 원본은 임시 폴더에 복사해서 연다. 걸린 초를 돌려준다.

    스레드 풀 워커에서 부르면 CoInitialize가 필요하다 — `com_call`로 감싸서 부를 것.
    """
    from app.engines.hwp_engine import HWP_IMAGE, HWP_LOCK, _get_hwp, _is_own_instance
    from app.engines.ppt_com import list_process_ids

    started = time.monotonic()
    with HWP_LOCK, tempfile.TemporaryDirectory(prefix="sermon_hwp_") as tmp:
        tmp_dir = Path(tmp)
        tmp_src = tmp_dir / "source.hwp"
        tmp_out = tmp_dir / "converted.hwpx"
        shutil.copy2(src, tmp_src)
        hwp = None
        document = None
        own_instance = False
        try:
            before = list_process_ids(HWP_IMAGE)
            hwp = _get_hwp()
            own_instance = _is_own_instance(before, list_process_ids(HWP_IMAGE))
            if own_instance:
                try:
                    hwp.XHwpWindows.Item(0).Visible = False
                except Exception:
                    pass
            else:
                # 사용자가 연 한글에 붙었을 수 있음 — 새 문서 탭에서만 작업하고 그 탭만 닫는다
                try:
                    document = hwp.XHwpDocuments.Add(True)
                except Exception as exc:
                    raise SermonFileError(
                        "실행 중인 한글에 새 문서를 만들지 못했습니다. 열려 있는 한글 문서를 저장하고 "
                        "한글을 닫은 뒤 다시 시도하세요.", status=500) from exc
            if not hwp.Open(str(tmp_src), "HWP", "forceopen:true;versionwarning:false"):
                raise SermonFileError(f"한글에서 원고를 열지 못했습니다: {src}", status=500)
            hwp.SaveAs(str(tmp_out), "HWPX", "")
            if not tmp_out.is_file():
                raise SermonFileError(f"한글이 hwpx로 저장하지 못했습니다: {src}", status=500)
        finally:
            if hwp is not None:
                if own_instance:
                    try:
                        hwp.Clear(1)
                    except Exception:
                        logger.warning("한글 문서 비우기 실패", exc_info=True)
                    try:
                        hwp.Quit()  # Clear가 실패해도 종료는 시도한다
                    except Exception:
                        logger.warning("한글 종료 실패 — Hwp.exe가 남았을 수 있습니다", exc_info=True)
                elif document is not None:
                    try:
                        document.Close(False)
                    except Exception:
                        logger.warning("변환 문서 닫기 실패 — 한글에 문서 탭이 남았을 수 있습니다", exc_info=True)
            hwp = document = None
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(tmp_out, dst)
    return round(time.monotonic() - started, 1)


# ──────────────────────────────────────────────────────────────
# 준비·올리기
# ──────────────────────────────────────────────────────────────

def _copy_new(src: Path, dst: Path) -> None:
    """dst가 없을 때만 복사한다(같은 폴더 임시 파일 → 교체 없이 이름 바꾸기)."""
    if dst.exists():
        raise SermonFileError(f"이미 파일이 있어 만들지 않았습니다: {dst}", status=409)
    tmp = dst.with_name(f"~${dst.name}.{uuid.uuid4().hex[:8]}.tmp")  # 요청마다 다른 임시 이름
    shutil.copyfile(src, tmp)
    try:
        os.rename(tmp, dst)  # 대상이 있으면 실패 — 덮어쓰지 않음
    except FileExistsError as exc:
        raise SermonFileError(f"이미 파일이 있어 만들지 않았습니다: {dst}", status=409) from exc
    finally:
        tmp.unlink(missing_ok=True)


@dataclass
class PrepareResult:
    file: str
    original_file: str | None  # 늘 None — _원본은 더 만들지 않는다(응답 필드 호환용)
    existing: bool
    text: str
    source: str | None = None
    converted_seconds: float | None = None
    notes: list[str] | None = None


_file_lock = threading.RLock()  # 준비·올리기를 한 번에 하나씩 (동시 요청이 같은 파일을 두 번 만들지 않게)


def prepare_service(sunday: date, title: str, root: Path | None, rel: str | None,
                    service: str = "day") -> PrepareResult:
    with _file_lock:
        return _prepare_service(sunday, title, root, rel, service)


def _prepare_service(sunday: date, title: str, root: Path | None, rel: str | None,
                     service: str = "day") -> PrepareResult:
    """그 주 폴더에 `<예배>_<제목>.hwpx` 작업본 하나를 만든다(이미 있으면 그대로 쓴다). `_원본`은 만들지 않는다.

    root·rel은 새로 만들어야 할 때만 쓰인다. COM 변환이 있으므로 `com_call` 안에서 부를 것.
    """
    folder = week_dir(sunday)
    notes: list[str] = []
    name = work_filename(service, title)
    work = find_work_file(folder, title, service)
    if work:
        if work.name != name:
            notes.append(f"예전 이름의 작업본 {work.name}을 그대로 썼습니다(새 이름은 {name}).")
        return PrepareResult(str(work), None, True, hwpx_text(work), None, None, notes)

    if not (root and rel):
        raise SermonFileError(f"'{title}' 원고를 고르지 않았습니다(picks에 경로가 필요합니다).")
    src = resolve_source_file(root, rel)
    work = folder / name
    converted: float | None = None
    folder.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="sermon_prep_") as tmp:
        tmp_hwpx = Path(tmp) / "work.hwpx"
        if src.suffix.lower() == ".hwpx":
            shutil.copyfile(src, tmp_hwpx)
        else:
            converted = convert_hwp_to_hwpx(src, tmp_hwpx)
        check_hwpx_bytes(tmp_hwpx.read_bytes())
        _copy_new(tmp_hwpx, work)
    return PrepareResult(str(work), None, False, hwpx_text(work), str(src), converted, notes)


def upload_work_file(work: Path, data: bytes) -> str:
    with _file_lock:
        return _upload_work_file(work, data)


def _upload_work_file(work: Path, data: bytes) -> str:
    """작업본을 덮어쓴다. 백업은 `<작업본 이름>_백업.hwpx` 하나만 둔다 — 없을 때만 덮어쓰기 전 작업본을 복사하므로
    처음 올리기 전 상태(prepare가 만든 원고 그대로)가 남는다. 백업 경로를 돌려준다."""
    check_hwpx_bytes(data)
    if not is_work_name(work.stem):
        raise SermonFileError(f"원본·백업 파일은 바꿀 수 없습니다: {work.name}", status=403)
    backup = backup_of(work)
    if not backup.exists():
        shutil.copy2(work, backup)
    tmp = work.with_name(f"~${work.name}.{uuid.uuid4().hex[:8]}.tmp")
    tmp.write_bytes(data)
    try:
        os.replace(tmp, work)
    except PermissionError as exc:
        raise SermonFileError(
            f"작업본이 다른 프로그램(한글 등)에서 열려 있어 저장하지 못했습니다. 닫고 다시 올리세요: {work}",
            status=423) from exc
    finally:
        tmp.unlink(missing_ok=True)
    return str(backup)
