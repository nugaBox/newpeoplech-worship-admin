"""성경 본문 조회 API."""

from __future__ import annotations

from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel

from app.bible_metadata import ensure_bible_metadata_ready, get_book_chapters
from app.engines.scripture import (
    ScriptureError,
    build_slides,
    ensure_bible_loaded,
    format_reference_label,
    get_loaded_verse_count,
    list_books,
    lookup_verses,
    parse_reference,
)
from app.path_settings import get_resolved_path

router = APIRouter(prefix="/api/scripture", tags=["scripture"])


class VerseItem(BaseModel):
    verse: int
    text: str
    reference: str


class ScriptureLookupResponse(BaseModel):
    reference_input: str
    reference_label: str
    book: str
    chapter: int
    verse_start: int
    verse_end: int
    verses: list[VerseItem]
    slide_count: int


class ScriptureStatusResponse(BaseModel):
    loaded: bool
    verse_count: int
    csv_path: str


class BookListItem(BaseModel):
    abbr: str
    name: str
    testament: str


class BookListResponse(BaseModel):
    items: list[BookListItem]


class ChapterItem(BaseModel):
    chapter: int
    max_verse: int


class BookStructureResponse(BaseModel):
    book_abbr: str
    chapters: list[ChapterItem]


def _book_structure_response(book_abbr: str) -> BookStructureResponse:
    chapters = get_book_chapters(book_abbr)
    if not chapters:
        raise HTTPException(status_code=404, detail="성경 권을 찾을 수 없습니다.")
    return BookStructureResponse(
        book_abbr=book_abbr,
        chapters=[ChapterItem(**item) for item in chapters],
    )


@router.get("/structure", response_model=BookStructureResponse)
async def book_structure_query(
    book: str = Query(..., min_length=1, description="성경 권 약어 (예: 시, 창)"),
) -> BookStructureResponse:
    csv_path = get_resolved_path("bible_nkrv_csv")
    try:
        ensure_bible_metadata_ready(csv_path)
    except ScriptureError as exc:
        raise HTTPException(status_code=500, detail=str(exc)) from exc
    return _book_structure_response(book.strip())


@router.get("/structure/{book_abbr}", response_model=BookStructureResponse)
async def book_structure_path(book_abbr: str) -> BookStructureResponse:
    csv_path = get_resolved_path("bible_nkrv_csv")
    try:
        ensure_bible_metadata_ready(csv_path)
    except ScriptureError as exc:
        raise HTTPException(status_code=500, detail=str(exc)) from exc
    return _book_structure_response(book_abbr.strip())


@router.get("/books", response_model=BookListResponse)
async def scripture_books() -> BookListResponse:
    try:
        ensure_bible_loaded()
        items = [
            BookListItem(abbr=book.abbr, name=book.name, testament=book.testament)
            for book in list_books()
        ]
        return BookListResponse(items=items)
    except ScriptureError as exc:
        raise HTTPException(status_code=500, detail=str(exc)) from exc


@router.get("/status", response_model=ScriptureStatusResponse)
async def scripture_status() -> ScriptureStatusResponse:
    csv_path = get_resolved_path("bible_nkrv_csv")
    try:
        ensure_bible_loaded()
        count = get_loaded_verse_count()
        return ScriptureStatusResponse(loaded=True, verse_count=count, csv_path=str(csv_path))
    except ScriptureError as exc:
        raise HTTPException(status_code=500, detail=str(exc)) from exc


@router.get("", response_model=ScriptureLookupResponse)
async def lookup_scripture(
    ref: str = Query(..., min_length=1, description="예: 시 1:1, 시편 1:1-3"),
) -> ScriptureLookupResponse:
    try:
        parsed = parse_reference(ref)
        verses = lookup_verses(ref)
        slides = build_slides(ref)
    except ScriptureError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    return ScriptureLookupResponse(
        reference_input=ref,
        reference_label=format_reference_label(verses),
        book=parsed.book_name,
        chapter=parsed.chapter,
        verse_start=parsed.verse_start,
        verse_end=parsed.verse_end,
        verses=[
            VerseItem(verse=item.verse, text=item.text, reference=item.reference)
            for item in verses
        ],
        slide_count=len(slides),
    )
