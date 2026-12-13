"""로컬 폴더·파일 실행."""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

# 중계 프로세스: 기본 프로그램으로 연 뒤 바로 끝난다.
# 서버가 직접 os.startfile을 부르면, PowerPoint가 꺼져 있을 때 새로 뜬 PowerPoint가 서버의 자식이 된다.
# 그 PowerPoint에서 예배 PPT 쇼를 돌리다 서버가 재시작되면(taskkill /T) 쇼까지 모두 꺼진다 — 그래서 분리해서 연다.
_RELAY_CODE = """
import os, sys
try:
    os.startfile(sys.argv[1])
except Exception as exc:
    sys.stderr.buffer.write(str(exc).encode("utf-8"))
    sys.exit(1)
"""
RELAY_TIMEOUT_SEC = 20


def open_path(target: Path) -> None:
    """Windows 탐색기 또는 기본 프로그램으로 경로를 연다(서버 프로세스 트리 밖에서)."""
    if not target.exists():
        raise FileNotFoundError(f"경로를 찾을 수 없습니다: {target}")

    if sys.platform != "win32":
        subprocess.Popen(["xdg-open", str(target)], start_new_session=True)  # noqa: S603, S607
        return
    _startfile_detached(str(target), "파일")


def open_url(url: str) -> None:
    """기본 브라우저로 웹 주소를 연다(서버 프로세스 트리 밖에서 — 서버 재시작에 브라우저가 휩쓸리지 않게)."""
    if not url.startswith(("http://", "https://")):
        raise ValueError(f"http(s) 주소만 열 수 있습니다: {url}")
    if sys.platform != "win32":
        subprocess.Popen(["xdg-open", url], start_new_session=True)  # noqa: S603, S607
        return
    _startfile_detached(url, "주소")


def _startfile_detached(target: str, what: str) -> None:
    command = [sys.executable, "-I", "-c", _RELAY_CODE, target]
    flags = subprocess.CREATE_NO_WINDOW | subprocess.CREATE_NEW_PROCESS_GROUP
    common: dict[str, object] = {"stdin": subprocess.DEVNULL, "stdout": subprocess.DEVNULL, "stderr": subprocess.PIPE}
    try:
        # 서버가 Job 개체 안에 있어도 함께 종료되지 않게 Job에서도 분리
        relay = subprocess.Popen(command, creationflags=flags | subprocess.CREATE_BREAKAWAY_FROM_JOB, **common)  # noqa: S603
    except OSError:
        relay = subprocess.Popen(command, creationflags=flags, **common)  # noqa: S603
    try:
        _, err = relay.communicate(timeout=RELAY_TIMEOUT_SEC)
    except subprocess.TimeoutExpired as exc:
        relay.kill()
        relay.communicate()
        raise OSError(f"{what} 열기가 {RELAY_TIMEOUT_SEC}초 안에 끝나지 않았습니다: {target}") from exc
    if relay.returncode != 0:
        detail = (err or b"").decode("utf-8", errors="replace").strip() or f"코드 {relay.returncode}"
        raise OSError(f"{what}을(를) 열지 못했습니다 ({detail}): {target}")


def reveal_path(target: Path) -> None:
    """탐색기에서 파일이 들어 있는 폴더를 열고 그 파일을 선택해 둔다(서버 프로세스 트리 밖에서).

    Windows가 아니면 들어 있는 폴더만 연다.
    """
    if not target.exists():
        raise FileNotFoundError(f"경로를 찾을 수 없습니다: {target}")
    if sys.platform != "win32" or target.is_dir():
        open_path(target if target.is_dir() else target.parent)
        return

    command = ["explorer.exe", f"/select,{target}"]
    flags = subprocess.CREATE_NEW_PROCESS_GROUP | subprocess.DETACHED_PROCESS
    common: dict[str, object] = {"stdin": subprocess.DEVNULL, "stdout": subprocess.DEVNULL,
                                 "stderr": subprocess.DEVNULL, "close_fds": True}
    try:
        subprocess.Popen(command, creationflags=flags | subprocess.CREATE_BREAKAWAY_FROM_JOB, **common)  # noqa: S603, S607
    except OSError:
        try:
            subprocess.Popen(command, creationflags=flags, **common)  # noqa: S603, S607
        except OSError:
            # 탐색기를 직접 못 띄우면 폴더만 연다
            open_path(target.parent)
