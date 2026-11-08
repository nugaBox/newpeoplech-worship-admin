"""SQLite 연결 및 인증 스키마 초기화 (worship.db 공용)."""

from __future__ import annotations

import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Iterator

from app.path_settings import DATA_DIR, DB_FILE

DEFAULT_ADMIN_DISPLAY_NAME = "청지기"

_SCHEMA = """
CREATE TABLE IF NOT EXISTS admin (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    username TEXT NOT NULL UNIQUE,
    password_hash TEXT,
    display_name TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS sessions (
    token TEXT PRIMARY KEY,
    username TEXT NOT NULL,
    expires_at TEXT NOT NULL,
    remember INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS bible_chapter_verses (
    book_abbr TEXT NOT NULL,
    chapter INTEGER NOT NULL,
    max_verse INTEGER NOT NULL,
    PRIMARY KEY (book_abbr, chapter)
);

CREATE TABLE IF NOT EXISTS photo_album_posts (
    event_key TEXT PRIMARY KEY,
    title TEXT NOT NULL,
    event_date TEXT NOT NULL,
    photo_count INTEGER,
    seq TEXT NOT NULL,
    public_url TEXT NOT NULL,
    uploaded_at TEXT NOT NULL
);
"""


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _ensure_admin_display_name_column(conn: sqlite3.Connection) -> None:
    columns = {
        row["name"]
        for row in conn.execute("PRAGMA table_info(admin)").fetchall()
    }
    if "display_name" not in columns:
        conn.execute("ALTER TABLE admin ADD COLUMN display_name TEXT")
    conn.execute(
        """
        UPDATE admin
        SET display_name = ?
        WHERE display_name IS NULL OR TRIM(display_name) = ''
        """,
        (DEFAULT_ADMIN_DISPLAY_NAME,),
    )


def _ensure_admin_profile_image_column(conn: sqlite3.Connection) -> None:
    columns = {
        row["name"]
        for row in conn.execute("PRAGMA table_info(admin)").fetchall()
    }
    if "profile_image" not in columns:
        conn.execute("ALTER TABLE admin ADD COLUMN profile_image TEXT")


def _ensure_bible_metadata_table(conn: sqlite3.Connection) -> None:
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS bible_chapter_verses (
            book_abbr TEXT NOT NULL,
            chapter INTEGER NOT NULL,
            max_verse INTEGER NOT NULL,
            PRIMARY KEY (book_abbr, chapter)
        )
        """
    )


def init_db(admin_username: str) -> None:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    with get_connection() as conn:
        conn.executescript(_SCHEMA)
        _ensure_admin_display_name_column(conn)
        _ensure_admin_profile_image_column(conn)
        _ensure_bible_metadata_table(conn)
        row = conn.execute(
            "SELECT id FROM admin WHERE username = ?",
            (admin_username,),
        ).fetchone()
        if row is None:
            now = _utc_now()
            conn.execute(
                """
                INSERT INTO admin (username, password_hash, display_name, created_at, updated_at)
                VALUES (?, NULL, ?, ?, ?)
                """,
                (admin_username, DEFAULT_ADMIN_DISPLAY_NAME, now, now),
            )


@contextmanager
def get_connection() -> Iterator[sqlite3.Connection]:
    conn = sqlite3.connect(DB_FILE)
    conn.row_factory = sqlite3.Row
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def db_path() -> Path:
    return DB_FILE
