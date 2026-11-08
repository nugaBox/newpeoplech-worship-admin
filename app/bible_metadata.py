"""성경 권·장·절 메타데이터 — 교회 보유 CSV 기준 DB 저장."""

from __future__ import annotations

from pathlib import Path

from app.database import get_connection
from app.engines.scripture import ScriptureError, get_chapter_verse_structure, load_bible_index


def sync_bible_metadata_from_csv(csv_path: Path) -> int:
    """CSV에서 장·절 상한을 추출해 DB에 저장한다. 저장된 행 수를 반환."""
    load_bible_index(csv_path)
    structure = get_chapter_verse_structure()
    rows: list[tuple[str, int, int]] = []
    for abbr, chapters in structure.items():
        for chapter, max_verse in chapters.items():
            rows.append((abbr, chapter, max_verse))

    with get_connection() as conn:
        conn.execute("DELETE FROM bible_chapter_verses")
        conn.executemany(
            """
            INSERT INTO bible_chapter_verses (book_abbr, chapter, max_verse)
            VALUES (?, ?, ?)
            """,
            rows,
        )
    return len(rows)


def get_book_chapters(book_abbr: str) -> list[dict[str, int]]:
    with get_connection() as conn:
        book_rows = conn.execute(
            """
            SELECT chapter, max_verse
            FROM bible_chapter_verses
            WHERE book_abbr = ?
            ORDER BY chapter
            """,
            (book_abbr,),
        ).fetchall()
    return [
        {"chapter": int(row["chapter"]), "max_verse": int(row["max_verse"])}
        for row in book_rows
    ]


def get_chapter_max_verse(book_abbr: str, chapter: int) -> int | None:
    with get_connection() as conn:
        row = conn.execute(
            """
            SELECT max_verse
            FROM bible_chapter_verses
            WHERE book_abbr = ? AND chapter = ?
            """,
            (book_abbr, chapter),
        ).fetchone()
    if not row:
        return None
    return int(row["max_verse"])


def metadata_row_count() -> int:
    with get_connection() as conn:
        row = conn.execute("SELECT COUNT(*) AS cnt FROM bible_chapter_verses").fetchone()
    return int(row["cnt"]) if row else 0


def get_all_structure() -> dict[str, list[dict[str, int]]]:
    with get_connection() as conn:
        rows = conn.execute(
            """
            SELECT book_abbr, chapter, max_verse
            FROM bible_chapter_verses
            ORDER BY book_abbr, chapter
            """
        ).fetchall()
    result: dict[str, list[dict[str, int]]] = {}
    for row in rows:
        abbr = str(row["book_abbr"])
        result.setdefault(abbr, []).append(
            {
                "chapter": int(row["chapter"]),
                "max_verse": int(row["max_verse"]),
            }
        )
    return result


def ensure_bible_metadata_ready(csv_path: Path) -> int:
    """테이블이 없거나 비어 있으면 CSV에서 메타를 동기화."""
    if not csv_path.is_file():
        raise ScriptureError(f"성경 데이터 파일을 찾을 수 없습니다: {csv_path}")
    count = metadata_row_count()
    if count > 0:
        return count
    return sync_bible_metadata_from_csv(csv_path)


def ensure_bible_metadata(csv_path: Path) -> int:
    """DB에 메타가 없으면 CSV에서 동기화."""
    if not csv_path.is_file():
        raise ScriptureError(f"성경 데이터 파일을 찾을 수 없습니다: {csv_path}")
    if metadata_row_count() > 0:
        return metadata_row_count()
    return sync_bible_metadata_from_csv(csv_path)
