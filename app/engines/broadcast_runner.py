"""OBS·Snaz 실행 — 이미 떠 있으면 건너뛴다."""

from __future__ import annotations

import logging
import subprocess
import sys
from pathlib import Path
from typing import Literal

import psutil

logger = logging.getLogger(__name__)

LaunchStatus = Literal["started", "already_running", "failed"]


def is_process_running(exe_name: str) -> bool:
    """실행파일명(대소문자 무시)으로 프로세스가 떠 있는지 확인."""
    target = exe_name.strip().lower()
    if not target:
        return False
    for proc in psutil.process_iter(["name"]):
        name = (proc.info.get("name") or "").lower()
        if name == target:
            return True
    return False


def _win_start_command(exe_path: Path, args: list[str]) -> str:
    """cmd의 start로 실행할 명령줄. 경로에 공백이 있어도 되게 따옴표로 감싼다."""
    quoted_args = "".join(f' "{a}"' for a in args)
    return f'cmd.exe /d /c start "" /D "{exe_path.parent}" "{exe_path}"{quoted_args}'


def launch_detached(exe_path: Path, args: list[str] | None = None) -> None:
    """서버 프로세스 트리 밖에서 실행. cwd는 실행파일 폴더 (OBS는 작업 폴더가 맞아야 뜬다).

    Windows: cmd /c start 로 띄우고 cmd는 곧바로 끝나므로 부모 연결이 끊긴다.
    개발모드 재시작의 taskkill /T(트리 종료)에 OBS·Snaz가 휩쓸리지 않게 하기 위함.
    """
    args = args or []
    if sys.platform != "win32":
        subprocess.Popen(  # noqa: S603
            [str(exe_path), *args],
            cwd=str(exe_path.parent),
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            close_fds=True,
            start_new_session=True,
        )
        return

    command = _win_start_command(exe_path, args)
    base_flags = subprocess.CREATE_NO_WINDOW | subprocess.CREATE_NEW_PROCESS_GROUP
    common: dict[str, object] = {
        "cwd": str(exe_path.parent),
        "stdin": subprocess.DEVNULL,
        "stdout": subprocess.DEVNULL,
        "stderr": subprocess.DEVNULL,
        "close_fds": True,
    }
    try:
        # 서버가 Job 개체 안에 있어도 함께 종료되지 않게 Job에서도 분리
        proc = subprocess.Popen(command, creationflags=base_flags | subprocess.CREATE_BREAKAWAY_FROM_JOB, **common)
    except OSError:
        # Job이 분리를 허용하지 않으면 분리 없이 실행
        proc = subprocess.Popen(command, creationflags=base_flags, **common)
    try:
        proc.wait(timeout=10)
    except subprocess.TimeoutExpired:
        logger.warning("실행 중계 cmd가 10초 안에 끝나지 않았습니다: %s", exe_path)
    if proc.returncode not in (0, None):
        raise OSError(f"실행 명령이 실패했습니다 (코드 {proc.returncode}): {exe_path}")


def run_program(
    *,
    label: str,
    exe_path: Path | None,
    fallback_exe_name: str = "",
    setting_label: str,
) -> tuple[LaunchStatus, str]:
    """프로그램 하나 실행. 어떤 예외도 밖으로 던지지 않는다."""
    try:
        exe_name = exe_path.name if exe_path else fallback_exe_name
        if exe_name and is_process_running(exe_name):
            return "already_running", f"{label}은(는) 이미 실행 중입니다."

        if exe_path is None:
            return "failed", f"{label} 실행 파일 경로가 설정되지 않았습니다. 설정 > 경로 설정 > '{setting_label}'을(를) 지정해 주세요."
        if not exe_path.is_file():
            return "failed", f"{label} 실행 파일을 찾을 수 없습니다: {exe_path}. 설정 > 경로 설정 > '{setting_label}'을(를) 확인해 주세요."

        launch_detached(exe_path)
        return "started", f"{label} 실행 요청을 보냈습니다."
    except Exception as exc:  # noqa: BLE001 — 실행 실패가 서버로 번지지 않게 격리
        logger.exception("%s 실행 실패", label)
        return "failed", f"{label} 실행 실패: {exc}"
