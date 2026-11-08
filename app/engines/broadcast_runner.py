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


# 중계 프로세스: 대상을 분리 실행하고 바로 끝난다. 셸을 거치지 않아 경로의 %, &, ^ 가 해석되지 않는다.
_RELAY_CODE = """
import subprocess, sys
cwd, exe, *args = sys.argv[1:]
flags = subprocess.DETACHED_PROCESS | subprocess.CREATE_NEW_PROCESS_GROUP
kw = dict(cwd=cwd, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, close_fds=True)
try:
    try:
        subprocess.Popen([exe, *args], creationflags=flags | subprocess.CREATE_BREAKAWAY_FROM_JOB, **kw)
    except PermissionError:
        subprocess.Popen([exe, *args], creationflags=flags, **kw)
except Exception as exc:
    sys.stderr.buffer.write(str(exc).encode("utf-8"))
    sys.exit(1)
"""

RELAY_TIMEOUT_SEC = 10


def launch_detached(exe_path: Path, args: list[str] | None = None) -> None:
    """서버 프로세스 트리 밖에서 실행. cwd는 실행파일 폴더 (OBS는 작업 폴더가 맞아야 뜬다).

    Windows: 짧게 떴다 끝나는 중계 python이 대상을 띄우므로 부모 연결이 끊긴다.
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

    command = [sys.executable, "-I", "-c", _RELAY_CODE, str(exe_path.parent), str(exe_path), *args]
    base_flags = subprocess.CREATE_NO_WINDOW | subprocess.CREATE_NEW_PROCESS_GROUP
    common: dict[str, object] = {
        "stdin": subprocess.DEVNULL,
        "stdout": subprocess.DEVNULL,
        "stderr": subprocess.PIPE,
        "close_fds": True,
    }
    try:
        # 서버가 Job 개체 안에 있어도 함께 종료되지 않게 Job에서도 분리
        relay = subprocess.Popen(command, creationflags=base_flags | subprocess.CREATE_BREAKAWAY_FROM_JOB, **common)  # noqa: S603
    except OSError:
        # Job이 분리를 허용하지 않으면 분리 없이 실행
        relay = subprocess.Popen(command, creationflags=base_flags, **common)  # noqa: S603
    try:
        _, err = relay.communicate(timeout=RELAY_TIMEOUT_SEC)
    except subprocess.TimeoutExpired as exc:
        # venv python.exe는 실제 python을 자식으로 띄우므로 중계 트리 전체를 정리
        try:
            for child in psutil.Process(relay.pid).children(recursive=True):
                child.kill()
        except psutil.Error:
            pass
        relay.kill()
        relay.communicate()
        raise OSError(f"실행 중계 프로세스가 {RELAY_TIMEOUT_SEC}초 안에 끝나지 않았습니다: {exe_path}") from exc
    if relay.returncode != 0:
        detail = (err or b"").decode("utf-8", errors="replace").strip() or f"코드 {relay.returncode}"
        raise OSError(f"실행 명령이 실패했습니다 ({detail}): {exe_path}")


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
