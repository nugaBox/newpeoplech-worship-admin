"""성경 본문 조회 — 교회 보유 개역개정 CSV."""

from __future__ import annotations

import csv
import json
import re
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import Literal

ROOT_DIR = Path(__file__).resolve().parent.parent.parent
DEFAULT_BIBLE_CSV = ROOT_DIR / "docs" / "bible_nkrv.csv"
ALIASES_PATH = Path(__file__).resolve().parent.parent / "data" / "bible_book_aliases.json"

SECTION_HEADING_RE = re.compile(r"^<[^>]+>\s*")
CHAPTER_VERSE_RE = re.compile(
    r"^\s*(\d+)\s*(?:[장편]\s*)?"  # 시편은 '90편 4절'처럼 '편'으로 쓴다
    r"(?:(?:[:：]\s*|\s+|(?<=[장편]))(\d+)\s*(?:절)?)?"
    r"(?:\s*(?:-|~|～)\s*(\d+)\s*절?)?"
    r"\s*$"
)

# CSV보내기 오류로 절 번호가 깨진 행 (교회 데이터 기준 수동 보정)
VERSE_CELL_FIXUPS: dict[tuple[str, int, str], int] = {
    ("렘", 23, "내"): 9,
    ("요", 5, "이"): 18,
    ("롬", 16, "우리"): 24,
}

# 한 슬라이드당 최대 절 수 (가독성 기준, 추후 템플릿에 맞게 조정)
MAX_VERSES_PER_SLIDE = 5


@dataclass(frozen=True)
class BookInfo:
    abbr: str
    name: str
    testament: Literal["ot", "nt"]


@dataclass(frozen=True)
class Verse:
    abbr: str
    book_name: str
    chapter: int
    verse: int
    text: str
    reference: str


@dataclass(frozen=True)
class ScriptureSlide:
    reference_label: str
    body: str
    verses: tuple[Verse, ...]


@dataclass(frozen=True)
class ParsedReference:
    abbr: str
    book_name: str
    chapter: int
    verse_start: int
    verse_end: int


class ScriptureError(ValueError):
    """성경 조회·파싱 오류."""


# 주보 본문 필드(R_A_본문 등)·슬라이드 제목의 '책 N장 M~K절' / 시편 '책 N편 M~K절'.
# 그룹: 1 책, 2 장(편) 번호, 3 '장'|'편', 4 절(범위·쉼표 가능)
REF_TEXT_RE = re.compile(r"([가-힣]+)\s*(\d+)\s*([장편])\s*([\d~\-,]+)\s*절")
PSALMS_ABBR = "시"


def chapter_unit(book: str) -> str:
    """장 단위 글자. 시편만 '편'(시편 90편), 나머지는 '장'."""
    key = _normalize_book_token(book or "")
    if not key:
        return "장"
    try:
        alias_map, _ = _load_book_maps()
    except OSError:
        return "편" if key in ("시", "시편") else "장"
    return "편" if alias_map.get(key) == PSALMS_ABBR else "장"


@dataclass(frozen=True)
class TextReference:
    """글 속 '책 N장 M~K절'(시편은 '편') 한 곳."""

    book: str
    chapter: str
    verses: str
    start: int
    end: int

    @property
    def unit(self) -> str:
        return chapter_unit(self.book)

    @property
    def label(self) -> str:
        """'에스더 2장 1~7절', '시편 90편 1~6절'."""
        return f"{self.book} {self.chapter}{self.unit} {self.verses}절"

    @property
    def compact(self) -> str:
        """공백 없는 비교용 '시편90편1~6절'."""
        return f"{self.book}{self.chapter}{self.unit}{self.verses}절"


def find_text_reference(text: str) -> TextReference | None:
    """주보 본문 필드·슬라이드 글에서 첫 '책 N장(편) M~K절'. 없으면 None."""
    m = REF_TEXT_RE.search(text or "")
    if not m:
        return None
    return TextReference(m.group(1), m.group(2), m.group(4), m.start(), m.end())


def format_text_reference(raw: str) -> str:
    """'시편90편 1~6절' → '시편 90편 1~6절'. 못 읽으면 앞뒤 공백만 뗀 원문."""
    ref = find_text_reference(raw)
    return ref.label if ref else (raw or "").strip()


_bible_index: dict[tuple[str, int, int], Verse] | None = None
_chapter_verse_counts: dict[tuple[str, int], int] | None = None
_alias_to_abbr: dict[str, str] | None = None
_abbr_to_name: dict[str, str] | None = None


def get_default_bible_csv_path() -> Path:
    return DEFAULT_BIBLE_CSV


def _load_book_maps() -> tuple[dict[str, str], dict[str, str]]:
    global _alias_to_abbr, _abbr_to_name
    if _alias_to_abbr is not None and _abbr_to_name is not None:
        return _alias_to_abbr, _abbr_to_name

    data = json.loads(ALIASES_PATH.read_text(encoding="utf-8"))
    alias_map: dict[str, str] = {}
    name_map: dict[str, str] = {}

    for item in data["books"]:
        abbr = item["abbr"]
        name = item["name"]
        name_map[abbr] = name
        for token in [abbr, name, *item.get("aliases", [])]:
            key = _normalize_book_token(token)
            if key:
                alias_map[key] = abbr

    _alias_to_abbr = alias_map
    _abbr_to_name = name_map
    return alias_map, name_map


def _normalize_book_token(token: str) -> str:
    return re.sub(r"\s+", "", token.strip().lower())


def _clean_verse_text(text: str) -> str:
    return SECTION_HEADING_RE.sub("", text).strip()


def _parse_verse_numbers(cell: str) -> list[int]:
    raw = cell.strip()
    if "-" in raw or "~" in raw:
        parts = re.split(r"[-~～]", raw, maxsplit=1)
        if len(parts) == 2 and parts[0].isdigit() and parts[1].isdigit():
            start, end = int(parts[0]), int(parts[1])
            if start <= end:
                return list(range(start, end + 1))
    if raw.isdigit():
        return [int(raw)]
    raise ScriptureError(f"절 번호 형식을 인식하지 못했습니다: {cell}")


def _resolve_verse_numbers(abbr: str, chapter: int, cell: str) -> list[int]:
    raw = cell.strip()
    fixup = VERSE_CELL_FIXUPS.get((abbr, chapter, raw))
    if fixup is not None:
        return [fixup]
    return _parse_verse_numbers(raw)


def load_bible_index(csv_path: Path | None = None) -> int:
    """CSV를 메모리에 로드한다. 로드된 절 수를 반환."""
    global _bible_index, _chapter_verse_counts

    path = csv_path or get_default_bible_csv_path()
    if not path.is_file():
        raise ScriptureError(f"성경 데이터 파일을 찾을 수 없습니다: {path}")

    _, name_map = _load_book_maps()
    index: dict[tuple[str, int, int], Verse] = {}
    chapter_counts: dict[tuple[str, int], int] = {}

    with path.open(encoding="utf-8-sig", newline="") as handle:
        reader = csv.DictReader(handle)
        required = {"색인", "장", "절", "장절", "내용"}
        if not reader.fieldnames or not required.issubset(reader.fieldnames):
            raise ScriptureError(
                f"성경 CSV 열이 올바르지 않습니다. 필요한 열: {sorted(required)}"
            )

        for row in reader:
            abbr = row["색인"].strip()
            if abbr not in name_map:
                raise ScriptureError(f"알 수 없는 성경 권 약어입니다: {abbr}")

            chapter = int(row["장"])
            verse_numbers = _resolve_verse_numbers(abbr, chapter, row["절"])
            text = _clean_verse_text(row["내용"])
            reference_label = row["장절"].strip()

            for verse in verse_numbers:
                key = (abbr, chapter, verse)
                if key in index:
                    existing = index[key]
                    merged_text = f"{existing.text}\n{text}" if text else existing.text
                    index[key] = Verse(
                        abbr=abbr,
                        book_name=name_map[abbr],
                        chapter=chapter,
                        verse=verse,
                        text=merged_text,
                        reference=existing.reference,
                    )
                else:
                    index[key] = Verse(
                        abbr=abbr,
                        book_name=name_map[abbr],
                        chapter=chapter,
                        verse=verse,
                        text=text,
                        reference=reference_label,
                    )
                chapter_counts[(abbr, chapter)] = max(
                    chapter_counts.get((abbr, chapter), 0), verse
                )

    _bible_index = index
    _chapter_verse_counts = chapter_counts
    return len(index)


def ensure_bible_loaded() -> None:
    if _bible_index is None:
        load_bible_index()


def get_loaded_verse_count() -> int:
    ensure_bible_loaded()
    assert _bible_index is not None
    return len(_bible_index)


def get_chapter_verse_structure() -> dict[str, dict[int, int]]:
    """권별 {장: 최대절} 구조를 반환."""
    ensure_bible_loaded()
    assert _chapter_verse_counts is not None
    result: dict[str, dict[int, int]] = {}
    for (abbr, chapter), max_verse in _chapter_verse_counts.items():
        result.setdefault(abbr, {})[chapter] = max_verse
    return result


def list_books() -> list[BookInfo]:
    ensure_bible_loaded()
    data = json.loads(ALIASES_PATH.read_text(encoding="utf-8"))
    books: list[BookInfo] = []
    for index, item in enumerate(data["books"]):
        testament: Literal["ot", "nt"] = "ot" if index < 39 else "nt"
        books.append(
            BookInfo(abbr=item["abbr"], name=item["name"], testament=testament)
        )
    return books


def _match_book(reference: str) -> tuple[str, str, str]:
    alias_map, name_map = _load_book_maps()
    normalized = reference.strip()
    if not normalized:
        raise ScriptureError("성경 권 이름을 찾을 수 없습니다.")

    lowered = _normalize_book_token(normalized)
    candidates: list[tuple[int, str, str]] = []

    for alias, abbr in alias_map.items():
        if lowered.startswith(alias):
            # 원문 기준으로 권 이름 길이만큼 잘라 장·절 부분을 얻는다.
            alias_len = len(alias)
            consumed = 0
            compact_pos = 0
            for ch in normalized:
                if compact_pos >= alias_len:
                    break
                if not ch.isspace():
                    compact_pos += 1
                consumed += 1
            rest = normalized[consumed:].strip()
            candidates.append((len(alias), abbr, rest))

    if not candidates:
        raise ScriptureError(f"성경 권을 인식하지 못했습니다: {reference}")

    _, abbr, rest = max(candidates, key=lambda item: item[0])
    return abbr, name_map[abbr], rest


def parse_reference(reference: str) -> ParsedReference:
    """'시편 1:1', '시 1:1-3', '요한복음3:16', '고린도후서 12장 9절', '시편 90편 4절', '시 90편 4~6절' 등을 파싱."""
    raw = reference.strip()
    if not raw:
        raise ScriptureError("구절 참조가 비어 있습니다.")

    abbr, book_name, rest = _match_book(raw)
    if not rest:
        raise ScriptureError(
            f"장·절을 입력하세요. 예: {book_name} 1:1 또는 {abbr} 1:1-3"
        )

    match = CHAPTER_VERSE_RE.match(rest)
    if not match:
        raise ScriptureError(
            f"구절 형식을 인식하지 못했습니다: {reference} "
            f"(예: {book_name} 3:16, {abbr} 1:1-3)"
        )

    chapter = int(match.group(1))
    verse_single = match.group(2)
    verse_end_group = match.group(3)

    ensure_bible_loaded()
    assert _chapter_verse_counts is not None

    max_verse = _chapter_verse_counts.get((abbr, chapter))
    if max_verse is None:
        raise ScriptureError(f"{book_name} {chapter}{chapter_unit(abbr)}을 찾을 수 없습니다.")

    if verse_single is None:
        verse_start, verse_end = 1, max_verse
    elif verse_end_group:
        verse_start = int(verse_single)
        verse_end = int(verse_end_group)
    else:
        verse_start = verse_end = int(verse_single)

    if verse_start < 1 or verse_end < verse_start or verse_end > max_verse:
        raise ScriptureError(
            f"{book_name} {chapter}{chapter_unit(abbr)}에는 {max_verse}절까지 있습니다. "
            f"요청: {verse_start}~{verse_end}절"
        )

    return ParsedReference(
        abbr=abbr,
        book_name=book_name,
        chapter=chapter,
        verse_start=verse_start,
        verse_end=verse_end,
    )


def lookup_verses(reference: str) -> list[Verse]:
    ensure_bible_loaded()
    assert _bible_index is not None

    parsed = parse_reference(reference)
    verses: list[Verse] = []
    for verse_no in range(parsed.verse_start, parsed.verse_end + 1):
        key = (parsed.abbr, parsed.chapter, verse_no)
        item = _bible_index.get(key)
        if item is None:
            raise ScriptureError(
                f"{parsed.book_name} {parsed.chapter}:{verse_no} 구절을 찾을 수 없습니다."
            )
        if (
            verses
            and verses[-1].text == item.text
            and verses[-1].reference == item.reference
        ):
            continue
        verses.append(item)
    return verses


def format_reference_label(verses: list[Verse]) -> str:
    if not verses:
        return ""

    first = verses[0]
    last = verses[-1]
    unit = "편" if first.abbr == PSALMS_ABBR else "장"  # 시편 90편 4절
    if first.chapter == last.chapter and first.verse == last.verse:
        return f"{first.book_name} {first.chapter}{unit} {first.verse}절"
    if first.chapter == last.chapter:
        return f"{first.book_name} {first.chapter}{unit} {first.verse}~{last.verse}절"
    return (
        f"{first.book_name} {first.chapter}:{first.verse}"
        f"~{last.chapter}:{last.verse}"
    )


def format_slide_body(verses: list[Verse]) -> str:
    lines: list[str] = []
    for item in verses:
        lines.append(f"{item.verse}  {item.text}")
    return "\n".join(lines)


def build_slides(reference: str, max_verses_per_slide: int = MAX_VERSES_PER_SLIDE) -> list[ScriptureSlide]:
    verses = lookup_verses(reference)
    if not verses:
        raise ScriptureError("조회된 구절이 없습니다.")

    slides: list[ScriptureSlide] = []
    chunk_size = max(1, max_verses_per_slide)
    for start in range(0, len(verses), chunk_size):
        chunk = verses[start : start + chunk_size]
        slides.append(
            ScriptureSlide(
                reference_label=format_reference_label(chunk),
                body=format_slide_body(chunk),
                verses=tuple(chunk),
            )
        )
    return slides


@lru_cache(maxsize=256)
def lookup_reference_cached(reference: str) -> tuple[Verse, ...]:
    return tuple(lookup_verses(reference))
