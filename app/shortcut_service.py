"""Windows 바탕화면 바로가기 생성."""

from __future__ import annotations

import os
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parent.parent
BIN_DIR = ROOT_DIR / "bin"
FAVICON_ICO = ROOT_DIR / "static" / "images" / "favicon" / "favicon.ico"

BAT_LABELS: dict[str, str] = {
    "startup": "서버 시작",
    "shutdown": "서버 중지",
    "reboot": "서버 재시작",
    "status": "서버 상태",
    "admin-check": "관리자 비밀번호 확인",
    "admin-reset": "관리자 비밀번호 초기화",
    "dashboard": "예배 대시보드 창",
}

BAT_DESCRIPTIONS: dict[str, str] = {
    "startup": "백그라운드에서 예배 준비실 서버를 시작합니다.",
    "shutdown": "실행 중인 서버를 중지합니다.",
    "reboot": "서버를 재시작합니다.",
    "status": "서버 실행 상태를 확인합니다.",
    "admin-check": "관리자 비밀번호 설정 여부를 확인합니다.",
    "admin-reset": "관리자 비밀번호와 로그인 세션을 초기화합니다.",
    "dashboard": "예배 대시보드를 1번 모니터 좌측 하단 작은 창으로 엽니다 (열려 있으면 제자리로 옮김).",
}


def list_bat_scripts() -> list[dict[str, str]]:
    if not BIN_DIR.is_dir():
        return []
    items: list[dict[str, str]] = []
    for path in sorted(BIN_DIR.glob("*.bat")):
        if path.name.startswith("_"):
            continue
        stem = path.stem
        items.append(
            {
                "id": stem,
                "filename": path.name,
                "label": BAT_LABELS.get(stem, stem),
                "description": BAT_DESCRIPTIONS.get(stem, ""),
            }
        )
    return items


def create_bat_shortcut(script_id: str) -> str:
    if os.name != "nt":
        raise OSError("Windows에서만 바로가기를 만들 수 있습니다.")

    bat_path = BIN_DIR / f"{script_id}.bat"
    if not bat_path.is_file():
        raise FileNotFoundError(f"스크립트를 찾을 수 없습니다: {script_id}")

    import win32com.client

    shell = win32com.client.Dispatch("WScript.Shell")
    desktop = shell.SpecialFolders("Desktop")
    label = BAT_LABELS.get(script_id, script_id)
    link_name = f"예배준비실 — {label}.lnk"
    link_path = Path(desktop) / link_name

    shortcut = shell.CreateShortCut(str(link_path))
    shortcut.Targetpath = str(bat_path.resolve())
    shortcut.WorkingDirectory = str(BIN_DIR.resolve())
    if FAVICON_ICO.is_file():
        shortcut.IconLocation = f"{FAVICON_ICO.resolve()},0"
    shortcut.Description = f"예배 준비실 — {label}"
    shortcut.save()
    return str(link_path)
