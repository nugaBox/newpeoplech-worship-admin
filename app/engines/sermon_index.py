"""설교 원고 색인 — 원고 폴더의 모든 .hwp/.hwpx 첫머리에서 제목과 성경 본문을 뽑아 worship.db에 둔다.

- .hwp: OLE 안의 `PrvText`(한글이 저장하는 미리보기 텍스트)를 읽는다. 없으면 `BodyText/Section0` 앞부분을 푼다.
  한글 COM은 쓰지 않는다(빠르고 한글이 없어도 된다).
- .hwpx: `sermon_files.hwpx_text` 앞부분.
- 제목: `제목 :` 줄 → 없으면 첫 줄(앞 [..]·<..> 꼬리표 제거) → 없으면 파일명.
- 본문: `본문 :`·`성경본문 :` 줄. 권·장·절로도 나눠 두어 본문으로 찾을 수 있게 한다.
- 원고 내용(설교 텍스트·성경 본문)은 저장하지 않는다 — 제목·본문 표기만 둔다(AGENTS §3).

폴더는 계속 바뀌므로 `start_background()`가 `sermon_index_interval_minutes`마다 다시 훑는다.
크기·수정 시각이 그대로인 파일은 다시 읽지 않는다.
"""

from __future__ import annotations

import logging
import os
import re
import sqlite3
import struct
import threading
import time
import zlib
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any

from app.config import settings
from app.database import get_connection

logger = logging.getLogger(__name__)

SOURCE_SUFFIXES = {".hwp", ".hwpx"}
HEAD_CHARS = 1500       # 제목·본문을 찾을 앞부분 길이
HEAD_LINES = 8          # 그중 앞 몇 줄만 본다
MAX_TITLE_CHARS = 80

_SCHEMA = """
CREATE TABLE IF NOT EXISTS sermon_index (
    rel TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    folder TEXT NOT NULL,
    size INTEGER NOT NULL,
    mtime REAL NOT NULL,
    title TEXT NOT NULL,
    title_source TEXT NOT NULL,
    reference TEXT,
    book_abbr TEXT,
    chapter INTEGER,
    verse_start INTEGER,
    verse_end INTEGER,
    error TEXT,
    indexed_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS sermon_index_ref ON sermon_index (book_abbr, chapter);
CREATE TABLE IF NOT EXISTS sermon_index_meta (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL
);
"""

_schema_ready = False
_scan_lock = threading.Lock()
_stop = threading.Event()
_thread: threading.Thread | None = None


def _ensure_schema(conn: sqlite3.Connection) -> None:
    global _schema_ready
    if not _schema_ready:
        conn.executescript(_SCHEMA)
        _schema_ready = True


# ──────────────────────────────────────────────────────────────
# 문서 앞부분 읽기
# ──────────────────────────────────────────────────────────────

# HWP 5 문단 텍스트(HWPTAG_PARA_TEXT)에서 1글자짜리 제어 문자. 나머지 제어 문자(0~31)는 8글자(16바이트)를 차지한다.
_HWP_CHAR_CONTROLS = {0, 10, 13, *range(24, 32)}
_HWPTAG_PARA_TEXT = 67


def _hwp_para_text(data: bytes) -> str:
    units = struct.unpack(f"<{len(data) // 2}H", data[: len(data) // 2 * 2])
    out: list[str] = []
    i = 0
    while i < len(units):
        u = units[i]
        if u < 32:
            if u in (10, 13):
                out.append("\n")
            elif u == 9:
                out.append("\t")
            i += 1 if u in _HWP_CHAR_CONTROLS else 8
            continue
        out.append(chr(u))
        i += 1
    return "".join(out)


def _hwp_body_head(ole: Any, limit: int = HEAD_CHARS) -> str:
    """PrvText가 없는 .hwp — BodyText/Section0 레코드에서 문단 텍스트를 앞에서부터 모은다."""
    header = ole.openstream("FileHeader").read()
    flags = struct.unpack("<I", header[36:40])[0] if len(header) >= 40 else 0
    if flags & 0x2:
        raise ValueError("암호가 걸린 한글 문서입니다")
    raw = ole.openstream("BodyText/Section0").read()
    if flags & 0x1:
        raw = zlib.decompressobj(-15).decompress(raw, 256 * 1024)
    lines: list[str] = []
    pos = 0
    total = 0
    while pos + 4 <= len(raw) and total < limit:
        h = struct.unpack_from("<I", raw, pos)[0]
        pos += 4
        tag, size = h & 0x3FF, h >> 20
        if size == 0xFFF:
            if pos + 4 > len(raw):
                break
            size = struct.unpack_from("<I", raw, pos)[0]
            pos += 4
        if tag == _HWPTAG_PARA_TEXT:
            text = _hwp_para_text(raw[pos:pos + size]).rstrip("\n")
            lines.append(text)
            total += len(text) + 1
        pos += size
    return "\n".join(lines)


def read_head(path: Path) -> str:
    """문서 첫머리 텍스트(줄바꿈 \\n). 읽지 못하면 예외."""
    if path.suffix.lower() == ".hwpx":
        from app.engines.sermon_files import hwpx_text
        return hwpx_text(path)[:HEAD_CHARS]
    import olefile

    if not olefile.isOleFile(str(path)):
        raise ValueError("한글 5.0 형식(.hwp)이 아닙니다(한글 97 이전 문서일 수 있음)")
    with olefile.OleFileIO(str(path)) as ole:
        if ole.exists("PrvText"):
            text = ole.openstream("PrvText").read().decode("utf-16-le", "replace")
            if text.strip():
                return text.replace("\r\n", "\n").replace("\r", "\n")[:HEAD_CHARS]
        return _hwp_body_head(ole)


# ──────────────────────────────────────────────────────────────
# 제목·본문 뽑기
# ──────────────────────────────────────────────────────────────

# 한 줄에 '제목 : …      본문 : …'처럼 둘 다 있거나, 앞에 교회명·설교자가 오기도 한다 — 줄 어디서든 찾는다
_TITLE_LABEL_RE = re.compile(
    r"(?:^|\s|[•·▪■□◎○●◆◇▶*\-])(?:설교\s*)?제\s*목\s*[:：]\s*(.*?)(?=\s+[(\[]?\s*(?:성경\s*)?본\s*문\s*[:：]|$)")
_REF_LABEL_RE = re.compile(r"(?:^|\s|[(\[•·▪■□◎○●◆◇▶*\-])(?:성경\s*)?본\s*문\s*[:：]\s*(.*?)\s*[)\]]?\s*$")
# 제목 뒤에 붙는 교회명·설교자·날짜·행사 안내 — 여기서부터 자른다
_TITLE_TAIL_RE = re.compile(
    r"\s*(?:\(?\s*광주새백성교회.*"
    r"|\s(?:[가-힣]\s*){2,3}목사.*"
    r"|설교자?\s*[:：].*"
    r"|\(?\s*`?\d{2,4}\s*\.\s*\d{1,2}\s*\..*)$")
_SERIES_RE = re.compile(r"\s*\(\s*\d+\s*\)\s*$")
_LEAD_SERIES_RE = re.compile(r"^\s*\(\s*\d+\s*\)\s*")
_ASCII_PAREN_RE = re.compile(r"\s*\([\x20-\x7e]+\)\s*$")
_ISSUE_RE = re.compile(r"\s*\(\s*제?\s*\d+\s*호\s*\)\s*$")
_TAG_PREFIX_RE = re.compile(r"^\s*(?:\[[^\]]*\]|<[^>]*>|【[^】]*】)\s*")
_QUOTES = "\"'“”‘’「」『』"
# 첫 줄이 제목이 아닌 경우(날짜·설교자·일시 표기)
_NOT_TITLE_RE = re.compile(r"^\s*(?:\d{4}\s*[.년]|설교자?\s*[:：]|\W?\s*일\s*시\s*[:：])")

_REF_RE = re.compile(
    r"^\s*[:：]?\s*(\d+)\s*(?:장|편)?\s*[:：]?\s*(?:(\d+)\s*절?)?"
    r"\s*(?:[-~～]\s*(?:(\d+)\s*(?:장|편|[:：])\s*)?(\d+)\s*절?)?"
)


def _clean_title(text: str) -> str:
    text = _TITLE_TAIL_RE.sub("", " " + text.strip())
    text = re.split(r"\s{2,}|\t", text.strip())[0]   # 제목 뒤 넓은 공백 다음은 행사 안내
    text = _LEAD_SERIES_RE.sub("", text)
    for pattern in (_ISSUE_RE, _SERIES_RE, _ASCII_PAREN_RE):
        text = pattern.sub("", text)
    text = text.strip().strip(_QUOTES).strip()
    return re.sub(r"\s+", " ", text)


@dataclass(frozen=True)
class Reference:
    text: str
    abbr: str | None = None
    book_name: str | None = None
    chapter: int | None = None
    verse_start: int | None = None
    verse_end: int | None = None

    @property
    def label(self) -> str:
        if not (self.book_name and self.chapter):
            return self.text
        if self.verse_start is None:
            return f"{self.book_name} {self.chapter}장"
        if self.verse_end and self.verse_end != self.verse_start:
            return f"{self.book_name} {self.chapter}:{self.verse_start}-{self.verse_end}"
        return f"{self.book_name} {self.chapter}:{self.verse_start}"


def parse_reference_loose(text: str) -> Reference:
    """'시편 23편 1~6절', '벧전 1장 1~12절', '마가복음 10장 45절 장 실 목사' → 권·장·절. 못 알아보면 text만."""
    text = re.sub(r"\s+", " ", (text or "").strip())
    if not text:
        return Reference("")
    from app.engines.scripture import ScriptureError, _match_book

    try:
        abbr, book_name, rest = _match_book(text)
    except ScriptureError:
        return Reference(text)
    m = _REF_RE.match(rest)
    if not m:
        return Reference(text, abbr, book_name)
    chapter = int(m.group(1))
    vs = int(m.group(2)) if m.group(2) else None
    ve = int(m.group(4)) if m.group(4) else vs
    if m.group(3) and int(m.group(3)) != chapter:
        ve = None  # 장을 넘는 범위(1:1-2:3)는 시작 장만 맞춘다
    # 설교자 이름 등 뒤에 붙은 것은 뺀 표기
    consumed = len(text) - len(rest) + m.end()
    return Reference(text[:consumed].strip(), abbr, book_name, chapter, vs, ve)


@dataclass(frozen=True)
class DocHeader:
    title: str
    title_source: str   # label / first_line / filename
    reference: Reference | None


def extract_header(head: str, filename: str) -> DocHeader:
    lines = [ln.strip() for ln in head.split("\n")]
    lines = [ln for ln in lines if ln][:HEAD_LINES]
    title: str | None = None
    source = "filename"
    ref: Reference | None = None
    for i, line in enumerate(lines):
        m = _TITLE_LABEL_RE.search(line)
        if m and title is None:
            value = _clean_title(m.group(1))
            if not value and i + 1 < len(lines) and not _REF_LABEL_RE.search(lines[i + 1]):
                value = _clean_title(lines[i + 1])   # '제 목 :' 다음 줄에 제목
            if value:
                title, source = value[:MAX_TITLE_CHARS], "label"
        m = _REF_LABEL_RE.search(line)
        if m and ref is None and m.group(1).strip():
            ref = parse_reference_loose(m.group(1))
    if title is None:
        for line in lines[:3]:
            if _NOT_TITLE_RE.match(line):
                continue
            value = _clean_title(_TAG_PREFIX_RE.sub("", _TAG_PREFIX_RE.sub("", line)))
            if 2 <= len(value) <= MAX_TITLE_CHARS and not _REF_LABEL_RE.search(line):
                title, source = value, "first_line"
                break
    if title is None:
        from app.engines.sermon_files import clean_name
        title = clean_name(filename) or Path(filename).stem
    return DocHeader(title, source, ref)


# ──────────────────────────────────────────────────────────────
# 폴더 훑기
# ──────────────────────────────────────────────────────────────

@dataclass
class ScanStats:
    root: str
    total: int = 0
    added: int = 0
    updated: int = 0
    removed: int = 0
    errors: int = 0
    seconds: float = 0.0
    finished_at: str = ""


def _walk(root: Path) -> dict[str, tuple[str, str, int, float]]:
    """rel → (name, folder, size, mtime)"""
    found: dict[str, tuple[str, str, int, float]] = {}
    for dirpath, dirnames, filenames in os.walk(root):
        rel_dir = os.path.relpath(dirpath, root)
        rel_dir = "" if rel_dir == "." else rel_dir
        dirnames[:] = [d for d in dirnames if not d.startswith(".")]
        for fn in filenames:
            if fn.startswith(("~$", ".")) or Path(fn).suffix.lower() not in SOURCE_SUFFIXES:
                continue
            try:
                st = os.stat(os.path.join(dirpath, fn))
            except OSError:
                continue
            found[os.path.join(rel_dir, fn)] = (fn, rel_dir, st.st_size, st.st_mtime)
    return found


def _index_file(root: Path, rel: str, name: str) -> tuple[DocHeader, str | None]:
    try:
        head = read_head(root / rel)
    except Exception as exc:  # 깨진 파일 하나 때문에 전체가 멈추지 않게
        return extract_header("", name), str(exc)[:200]
    return extract_header(head, name), None


def scan(force: bool = False) -> ScanStats:
    """원고 폴더를 훑어 색인을 맞춘다. force면 바뀌지 않은 파일도 다시 읽는다."""
    from app.engines.sermon_files import resolve_source_root

    with _scan_lock:
        started = time.monotonic()
        root = resolve_source_root().path
        stats = ScanStats(root=str(root))
        found = _walk(root)
        stats.total = len(found)
        now = datetime.now().isoformat(timespec="seconds")
        with get_connection() as conn:
            _ensure_schema(conn)
            known = {r["rel"]: (r["size"], r["mtime"]) for r in
                     conn.execute("SELECT rel, size, mtime FROM sermon_index")}
            gone = [rel for rel in known if rel not in found]
            conn.executemany("DELETE FROM sermon_index WHERE rel = ?", [(r,) for r in gone])
            stats.removed = len(gone)
            for rel, (name, folder, size, mtime) in found.items():
                old = known.get(rel)
                if old and not force and old[0] == size and abs(old[1] - mtime) < 1:
                    continue
                header, error = _index_file(root, rel, name)
                ref = header.reference
                conn.execute(
                    """INSERT OR REPLACE INTO sermon_index
                       (rel, name, folder, size, mtime, title, title_source, reference,
                        book_abbr, chapter, verse_start, verse_end, error, indexed_at)
                       VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                    (rel, name, folder, size, mtime, header.title, header.title_source,
                     ref.text if ref else None, ref.abbr if ref else None, ref.chapter if ref else None,
                     ref.verse_start if ref else None, ref.verse_end if ref else None, error, now))
                stats.errors += bool(error)
                if old:
                    stats.updated += 1
                else:
                    stats.added += 1
            stats.seconds = round(time.monotonic() - started, 2)
            stats.finished_at = now
            conn.executemany(
                "INSERT OR REPLACE INTO sermon_index_meta (key, value) VALUES (?, ?)",
                [("root", stats.root), ("last_scan", now), ("last_seconds", str(stats.seconds))])
        if stats.added or stats.updated or stats.removed:
            logger.info("설교 원고 색인: 전체 %s, 새로 %s, 바뀜 %s, 지움 %s, 읽기 실패 %s (%.1f초)",
                        stats.total, stats.added, stats.updated, stats.removed, stats.errors, stats.seconds)
        return stats


def _loop(interval: float) -> None:
    while not _stop.is_set():
        try:
            scan()
        except Exception as exc:  # NAS가 잠깐 끊겨도 다음 주기에 다시
            logger.warning("설교 원고 색인 실패(다음 주기에 다시 시도): %s", exc)
        _stop.wait(interval)


def start_background() -> None:
    """서버 시작 때 부른다. 바로 한 번 훑고, 이후 주기마다 다시 훑는다."""
    global _thread
    minutes = settings.sermon_index_interval_minutes
    if minutes <= 0 or (_thread and _thread.is_alive()):
        return
    _stop.clear()
    _thread = threading.Thread(target=_loop, args=(minutes * 60.0,), name="sermon-index", daemon=True)
    _thread.start()


def stop_background() -> None:
    _stop.set()


# ──────────────────────────────────────────────────────────────
# 조회
# ──────────────────────────────────────────────────────────────

def status() -> dict[str, Any]:
    with get_connection() as conn:
        _ensure_schema(conn)
        meta = {r["key"]: r["value"] for r in conn.execute("SELECT key, value FROM sermon_index_meta")}
        row = conn.execute(
            """SELECT COUNT(*) AS total,
                      SUM(title_source = 'label') AS labeled,
                      SUM(reference IS NOT NULL) AS with_reference,
                      SUM(error IS NOT NULL) AS errors
               FROM sermon_index""").fetchone()
    return {
        "root": meta.get("root"),
        "last_scan": meta.get("last_scan"),
        "last_seconds": float(meta["last_seconds"]) if meta.get("last_seconds") else None,
        "interval_minutes": settings.sermon_index_interval_minutes,
        "scanning": _scan_lock.locked(),
        "total": row["total"] or 0,
        "labeled": row["labeled"] or 0,
        "with_reference": row["with_reference"] or 0,
        "errors": row["errors"] or 0,
    }


def ensure_built() -> None:
    """한 번도 훑은 적이 없으면 지금 훑는다(서버 시작 직후 검색 등)."""
    with get_connection() as conn:
        _ensure_schema(conn)
        if conn.execute("SELECT 1 FROM sermon_index_meta WHERE key = 'last_scan'").fetchone():
            return
    scan()


def _row(r: sqlite3.Row) -> dict[str, Any]:
    return {
        "path": r["rel"],
        "name": r["name"],
        "folder": r["folder"],
        "title": r["title"],
        "title_source": r["title_source"],
        "reference": r["reference"],
        "book": r["book_abbr"],
        "chapter": r["chapter"],
        "verse_start": r["verse_start"],
        "verse_end": r["verse_end"],
        "modified": datetime.fromtimestamp(r["mtime"]).isoformat(timespec="seconds") if r["mtime"] else None,
        "error": r["error"],
        "_mtime": r["mtime"] or 0.0,
    }


def all_rows() -> list[dict[str, Any]]:
    with get_connection() as conn:
        _ensure_schema(conn)
        return [_row(r) for r in conn.execute("SELECT * FROM sermon_index")]


def lookup(rels: list[str]) -> dict[str, dict[str, Any]]:
    """상대경로 → 색인 행 (sermon_files 후보에 제목·본문을 붙일 때)."""
    if not rels:
        return {}
    with get_connection() as conn:
        _ensure_schema(conn)
        out: dict[str, dict[str, Any]] = {}
        for i in range(0, len(rels), 500):
            chunk = rels[i:i + 500]
            q = f"SELECT * FROM sermon_index WHERE rel IN ({','.join('?' * len(chunk))})"
            out.update({r["rel"]: _row(r) for r in conn.execute(q, chunk)})
        return out


def reference_score(want: Reference, row: dict[str, Any]) -> float:
    """같은 권·장이면 0.6, 절이 겹치면 1.0, 같은 권이면 0.2."""
    if not want.abbr or row.get("book") != want.abbr:
        return 0.0
    if want.chapter is None:
        return 0.6
    if row.get("chapter") != want.chapter:
        return 0.2
    if want.verse_start is None or row.get("verse_start") is None:
        return 0.6
    a1, a2 = want.verse_start, want.verse_end or want.verse_start
    b1, b2 = row["verse_start"], row.get("verse_end") or row["verse_start"]
    return 1.0 if a1 <= b2 and b1 <= a2 else 0.6


def search(q: str = "", ref: str = "", folder: str = "", limit: int = 20) -> dict[str, Any]:
    """제목(q)·본문(ref)으로 찾는다. q가 '요한복음 3:16'처럼 본문 표기면 본문으로 찾는다."""
    from app.engines.sermon_files import score_title

    q, ref, folder = (q or "").strip(), (ref or "").strip(), (folder or "").strip()
    want = parse_reference_loose(ref) if ref else None
    if q and not want:
        guess = parse_reference_loose(q)
        if guess.abbr and guess.chapter and len(guess.text) >= len(q) - 1:
            want, q = guess, ""
    if ref and want and not want.abbr:
        return {"query": q, "reference": None,
                "note": f"본문 '{ref}'에서 성경 권 이름을 알아보지 못했습니다(예: 요한복음 3:16, 시 23).",
                "results": []}
    rows = all_rows()
    if folder:
        f = folder.casefold()
        rows = [r for r in rows if f in r["folder"].casefold()]
    q_compact = re.sub(r"\s+", "", q).casefold()
    results: list[tuple[float, dict[str, Any]]] = []
    for r in rows:
        score = 0.0
        if want:
            rs = reference_score(want, r)
            if rs < 0.6:
                continue
            score += rs
        if q:
            ts = max(score_title(q, r["title"]), score_title(q, r["name"]))
            if q_compact and q_compact in re.sub(r"\s+", "", r["title"]).casefold():
                ts = max(ts, 0.9)
            if ts < 0.35:
                continue
            score += ts
        results.append((score, r))
    results.sort(key=lambda x: (-x[0], -x[1]["_mtime"]))
    out = []
    for s, r in results[:max(1, min(limit, 200))]:
        r = {k: v for k, v in r.items() if k != "_mtime"}
        r["score"] = round(s, 3)
        out.append(r)
    return {"query": q, "reference": want.label if want else None, "total": len(results), "results": out}
