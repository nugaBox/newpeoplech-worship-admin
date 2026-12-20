"""템플릿·작업 폴더 경로 — SQLite 저장."""

from __future__ import annotations

import os
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from typing import Literal, TypedDict

ROOT_DIR = Path(__file__).resolve().parent.parent
DATA_DIR = Path(__file__).resolve().parent / "data"
DB_FILE = DATA_DIR / "worship.db"

PathKind = Literal["file", "dir"]
PathGroup = Literal["document", "quick_start", "broadcast", "dashboard", "photo"]

PATH_GROUP_LABELS: dict[PathGroup, str] = {
    "document": "문서·생성",
    "quick_start": "빠른 시작",
    "broadcast": "방송 (OBS·Snaz)",
    "dashboard": "대시보드 바로가기",
    "photo": "교회 사진",
}


class PathDefinition(TypedDict):
    label: str
    kind: PathKind
    default: str
    env_key: str
    group: PathGroup
    hint: str


PATH_DEFINITIONS: dict[str, PathDefinition] = {
    "hwp_template": {
        "label": "주보 hwpx 템플릿",
        "kind": "file",
        "default": r"C:\Users\churchCom\Documents\churchCloud\교회 문서\03 주보\새백성교회보\편집\광주새백성교회_주보_2026_메일머지.hwpx",
        "env_key": "HWP_TEMPLATE_PATH",
        "group": "document",
        "hint": "",
    },
    "bulletin_issues_root": {
        "label": "주보 완성본 폴더",
        "kind": "dir",
        "default": r"C:\Users\churchCom\Documents\churchCloud\교회 문서\03 주보\새백성교회보",
        "env_key": "BULLETIN_ISSUES_ROOT",
        "group": "document",
        "hint": "새백성교회보 · 연도 폴더/YYYYMMDD-호수.hwpx로 저장",
    },
    "bulletin_edit_dir": {
        "label": "주보 편집 폴더",
        "kind": "dir",
        "default": r"C:\Users\churchCom\Documents\churchCloud\교회 문서\03 주보\새백성교회보\편집",
        "env_key": "BULLETIN_EDIT_DIR",
        "group": "document",
        "hint": "새백성교회보/편집 · 주보_메일머지필드.xlsx",
    },
    "meditation_dir": {
        "label": "1분 묵상 폴더",
        "kind": "dir",
        "default": r"C:\Users\churchCom\Documents\churchCloud\교회 문서\03 주보\_1분 묵상\콰이어트툰",
        "env_key": "MEDITATION_DIR",
        "group": "document",
        "hint": "콰이어트툰 그림(YYMMDD.png/jpg)과 말씀.txt",
    },
    "day_ppt_template": {
        "label": "주일낮예배 PPT 템플릿",
        "kind": "file",
        "default": r"C:\Users\churchCom\Documents\churchCloud\교회 문서\05 PPT\예배 PPT\_보관\주일낮예배-2026-템플릿.pptx",
        "env_key": "DAY_PPT_TEMPLATE_PATH",
        "group": "document",
        "hint": "",
    },
    "hymn_ppt_dir": {
        "label": "찬송가 PPT 폴더",
        "kind": "dir",
        "default": r"C:\Users\churchCom\Documents\churchCloud\교회 문서\05 PPT\찬송가 PPT",
        "env_key": "HYMN_PPT_DIR",
        "group": "document",
        "hint": "주일낮예배 PPT 생성 시 사용",
    },
    "responsive_ppt_dir": {
        "label": "교독문 PPT 폴더",
        "kind": "dir",
        "default": r"C:\Users\churchCom\Documents\churchCloud\교회 문서\05 PPT\교독문 PPT",
        "env_key": "RESPONSIVE_PPT_DIR",
        "group": "document",
        "hint": "주일낮예배 PPT 생성 시 사용",
    },
    "output_dir": {
        "label": "생성 파일 출력 폴더",
        "kind": "dir",
        "default": str(ROOT_DIR / "app" / "data" / "output"),
        "env_key": "OUTPUT_DIR",
        "group": "document",
        "hint": "",
    },
    "hymn_slideshow_dir": {
        "label": "찬송가 슬라이드쇼 폴더",
        "kind": "dir",
        "default": r"C:\Users\churchCom\Documents\churchCloud\찬양 자료\찬송가 PPT",
        "env_key": "HYMN_SLIDESHOW_DIR",
        "group": "quick_start",
        "hint": "홈 빠른 시작 · 찬001_…ppsx (1~645장)",
    },
    "responsive_slideshow_dir": {
        "label": "교독문 슬라이드쇼 폴더",
        "kind": "dir",
        "default": r"C:\Users\churchCom\Documents\churchCloud\교회 문서\05 PPT\교독문 PPT",
        "env_key": "RESPONSIVE_SLIDESHOW_DIR",
        "group": "quick_start",
        "hint": "홈 빠른 시작 · 교독문001_…ppsx",
    },
    "bible_nkrv_csv": {
        "label": "개역개정 성경 CSV",
        "kind": "file",
        "default": str(ROOT_DIR / "docs" / "bible_nkrv.csv"),
        "env_key": "BIBLE_NKRV_CSV",
        "group": "quick_start",
        "hint": "교회 보유 성경 본문 데이터",
    },
    "scripture_ppt_template": {
        "label": "성경 슬라이드 PPT 템플릿",
        "kind": "file",
        "default": str(ROOT_DIR / "docs" / "성경구절-템플릿.pptx"),
        "env_key": "SCRIPTURE_PPT_TEMPLATE_PATH",
        "group": "quick_start",
        "hint": "고정 · docs/성경구절-템플릿.pptx ({{참조}}/{{본문}})",
    },
    "obs_exe": {
        "label": "OBS 실행 파일",
        "kind": "file",
        "default": r"C:\Program Files\obs-studio\bin\64bit\obs64.exe",
        "env_key": "OBS_EXE_PATH",
        "group": "broadcast",
        "hint": "홈 OBS+Snaz 켜기 · obs64.exe",
    },
    "snaz_exe": {
        "label": "Snaz 실행 파일",
        "kind": "file",
        # 교회 PC 설치 위치. 다른 PC는 설정에서 직접 지정
        "default": r"C:\Program Files\Snaz\Snaz.exe",
        "env_key": "SNAZ_EXE_PATH",
        "group": "broadcast",
        "hint": "홈 OBS+Snaz 켜기 · Snaz.exe",
    },
    "music_dir": {
        "label": "예배 준비 음악 폴더",
        "kind": "dir",
        "default": r"C:\Users\churchCom\Documents\churchCloud\교회 문서\06 방송\찬양 예배준비",
        "env_key": "MUSIC_DIR",
        "group": "broadcast",
        "hint": "대시보드 음악 플레이어 · 이 폴더의 mp3 등(팟플레이어 '예배준비' 목록과 같은 폴더)",
    },
    "dash_praise_ppt_dir": {
        "label": "찬양 PPT 폴더",
        "kind": "dir",
        "default": r"C:\Users\churchCom\Documents\churchCloud\찬양 자료\★찬양팀 자료\PPT",
        "env_key": "DASH_PRAISE_PPT_DIR",
        "group": "dashboard",
        "hint": "대시보드 '찬양 PPT' 버튼 · 탐색기로 연다",
    },
    "dash_praise_order_dir": {
        "label": "찬양 순서 폴더",
        "kind": "dir",
        "default": r"C:\Users\churchCom\Documents\churchCloud\찬양 자료\★찬양팀 자료\찬양순서",
        "env_key": "DASH_PRAISE_ORDER_DIR",
        "group": "dashboard",
        "hint": "대시보드 '찬양 순서' 버튼 · 탐색기로 연다",
    },
    "dash_praise_root_dir": {
        "label": "찬양 자료 폴더",
        "kind": "dir",
        "default": r"C:\Users\churchCom\Documents\churchCloud\찬양 자료",
        "env_key": "DASH_PRAISE_ROOT_DIR",
        "group": "dashboard",
        "hint": "대시보드 '찬양 자료' 버튼 · 탐색기로 연다",
    },
    "dash_notice_ppt_dir": {
        "label": "광고 PPT 폴더",
        "kind": "dir",
        "default": r"C:\Users\churchCom\Documents\churchCloud\교회 문서\05 PPT\광고 PPT",
        "env_key": "DASH_NOTICE_PPT_DIR",
        "group": "dashboard",
        "hint": "대시보드 '광고 PPT' 버튼 · 탐색기로 연다",
    },
    "dash_design_dir": {
        "label": "디자인 폴더",
        "kind": "dir",
        "default": r"X:\교회 문서\07 디자인",
        "env_key": "DASH_DESIGN_DIR",
        "group": "dashboard",
        "hint": "대시보드 '디자인' 버튼 · 탐색기로 연다",
    },
    "ytmusic_exe": {
        "label": "YouTube Music 앱",
        "kind": "file",
        "default": r"C:\Users\churchCom\AppData\Local\youtube_music_desktop_app\youtube-music-desktop-app.exe",
        "env_key": "YTMUSIC_EXE_PATH",
        "group": "dashboard",
        "hint": "대시보드 음악줄 'Music' 버튼 · youtube-music-desktop-app.exe",
    },
    "photo_library_dir": {
        "label": "사진 라이브러리 폴더",
        "kind": "dir",
        "default": r"D:\PhotoLibrary",
        "env_key": "PHOTO_LIBRARY_ROOT",
        "group": "photo",
        "hint": "연도\\YYYYMMDD 행사명 · 읽기만 함",
    },
}


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _connect() -> sqlite3.Connection:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(DB_FILE)
    conn.row_factory = sqlite3.Row
    return conn


def _seed_value(key: str) -> str:
    defn = PATH_DEFINITIONS[key]
    env_val = os.getenv(defn["env_key"], "").strip()
    if env_val:
        path = Path(env_val)
        if not path.is_absolute():
            path = ROOT_DIR / path
        return str(path)
    return defn["default"]


# 옮긴 폴더(이전 → 새 위치). 저장된 경로가 이전 위치를 가리키고 새 위치에 실제로 있으면 시작할 때 바꾼다.
MOVED_FOLDERS: list[tuple[str, str]] = [
    ("\\교회 문서\\■ PPT\\주일낮예배-2026-템플릿.pptx", "\\교회 문서\\05 PPT\\예배 PPT\\_보관\\주일낮예배-2026-템플릿.pptx"),
    ("\\교회 문서\\■ PPT\\", "\\교회 문서\\05 PPT\\"),  # 2026-12-06 ■ PPT → 05 PPT
    ("\\03 주보\\■ 새백성교회보", "\\03 주보\\새백성교회보"),  # ■ 새백성교회보 → 새백성교회보
    ("\\03 주보\\1분 묵상\\", "\\03 주보\\_1분 묵상\\"),  # 1분 묵상 → _1분 묵상
]

# 저장된 파일이 없어졌으면 기본값으로 되돌리는 키 (기본값이 실제로 있을 때만)
RESET_TO_DEFAULT_IF_MISSING: tuple[str, ...] = ("scripture_ppt_template",)


def _migrate_moved_paths(conn: sqlite3.Connection) -> None:
    for row in conn.execute("SELECT key, path FROM path_settings").fetchall():
        old = str(row["path"])
        if row["key"] in RESET_TO_DEFAULT_IF_MISSING and old and not Path(old).exists():
            default = PATH_DEFINITIONS[row["key"]]["default"]
            if default != old and Path(default).exists():
                conn.execute("UPDATE path_settings SET path = ?, updated_at = ? WHERE key = ?",
                             (default, _now(), row["key"]))
            continue
        for before, after in MOVED_FOLDERS:
            if before in old:
                new = old.replace(before, after, 1)
                if Path(new).exists() and not Path(old).exists():
                    conn.execute("UPDATE path_settings SET path = ?, updated_at = ? WHERE key = ?",
                                 (new, _now(), row["key"]))
                break


def init_path_db() -> None:
    """DB 테이블 생성 및 누락된 경로 키 시드. 옮긴 폴더를 가리키는 저장값은 새 위치로 바꾼다."""
    with _connect() as conn:
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS path_settings (
                key TEXT PRIMARY KEY,
                path TEXT NOT NULL,
                updated_at TEXT NOT NULL
            )
            """
        )
        for key in PATH_DEFINITIONS:
            row = conn.execute(
                "SELECT 1 FROM path_settings WHERE key = ?",
                (key,),
            ).fetchone()
            if row is None:
                conn.execute(
                    "INSERT INTO path_settings (key, path, updated_at) VALUES (?, ?, ?)",
                    (key, _seed_value(key), _now()),
                )
        _migrate_moved_paths(conn)
        conn.commit()


def get_stored_path(key: str) -> str | None:
    if key not in PATH_DEFINITIONS:
        raise KeyError(f"알 수 없는 경로 키입니다: {key}")
    with _connect() as conn:
        row = conn.execute(
            "SELECT path FROM path_settings WHERE key = ?",
            (key,),
        ).fetchone()
    return str(row["path"]) if row else None


def get_resolved_path(key: str) -> Path:
    stored = get_stored_path(key)
    if stored:
        path = Path(stored)
        if key == "output_dir" and not path.is_absolute():
            return ROOT_DIR / path
        return path
    return Path(_seed_value(key))


def is_path_set(key: str) -> bool:
    """저장값·환경변수·기본값 중 하나라도 경로가 있으면 True (Snaz처럼 기본값 없는 키용)."""
    return bool((get_stored_path(key) or _seed_value(key)).strip())


def is_path_optional(key: str) -> bool:
    """기본값이 없는 키(Snaz 등) — 비워 두어도 되는 선택 항목."""
    return not PATH_DEFINITIONS[key]["default"].strip()


def set_path(key: str, path: str) -> None:
    if key not in PATH_DEFINITIONS:
        raise KeyError(f"알 수 없는 경로 키입니다: {key}")
    cleaned = path.strip()
    if not cleaned:
        if not is_path_optional(key):
            raise ValueError("경로가 비어 있습니다.")
        # 선택 항목은 빈 값 저장 = 미설정으로 되돌리기
        with _connect() as conn:
            conn.execute("DELETE FROM path_settings WHERE key = ?", (key,))
            conn.commit()
        return
    with _connect() as conn:
        conn.execute(
            """
            INSERT INTO path_settings (key, path, updated_at)
            VALUES (?, ?, ?)
            ON CONFLICT(key) DO UPDATE SET
                path = excluded.path,
                updated_at = excluded.updated_at
            """,
            (key, cleaned, _now()),
        )
        conn.commit()


def path_exists(key: str, path: Path) -> bool:
    kind = PATH_DEFINITIONS[key]["kind"]
    return path.is_file() if kind == "file" else path.is_dir()


def list_path_checks() -> list[dict[str, str | bool]]:
    rows: list[dict[str, str | bool]] = []
    for key, defn in PATH_DEFINITIONS.items():
        path = get_resolved_path(key)
        group = defn["group"]
        is_set = is_path_set(key)
        rows.append(
            {
                "key": key,
                "label": defn["label"],
                "path": str(path) if is_set else "",
                "exists": is_set and path_exists(key, path),
                "kind": defn["kind"],
                "group": group,
                "group_label": PATH_GROUP_LABELS[group],
                "hint": defn.get("hint", ""),
                "optional": is_path_optional(key),
            }
        )
    return rows
