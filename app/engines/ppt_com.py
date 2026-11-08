"""PowerPoint COM 인스턴스 공용 처리.

PowerPoint는 프로세스가 하나뿐이라 Dispatch하면 사용자가 띄워 둔 PowerPoint(예배 중
찬송가 쇼 등)에 그대로 붙는다. 여기서 Quit()을 부르면 사용자 PPT까지 모두 닫히므로,
우리가 연 프레젠테이션만 Close()하고 Quit()은 "우리가 새로 띄웠고 남은 창이 없을 때"만 한다.
"""

from __future__ import annotations

import logging
import subprocess
import sys
import threading
import time
import traceback
from dataclasses import dataclass
from typing import Any, Callable, TypeVar

logger = logging.getLogger(__name__)

T = TypeVar("T")

# 낮예배 생성과 성경 PPT가 동시에 같은 PowerPoint를 잡고 Quit 판단이 꼬이지 않도록 직렬화
POWERPOINT_LOCK = threading.RLock()


@dataclass
class PowerPointSession:
    app: Any
    was_running: bool


def is_powerpoint_running() -> bool:
    if sys.platform != "win32":
        return False
    try:
        result = subprocess.run(
            ["tasklist", "/FI", "IMAGENAME eq POWERPNT.EXE", "/NH"],
            capture_output=True,
            text=True,
            encoding="cp949",
            errors="replace",
            check=False,
        )
        return "POWERPNT.EXE" in (result.stdout or "").upper()
    except Exception:
        # 확인 실패 시 실행 중으로 간주 — 사용자 PPT를 닫는 쪽보다 프로세스를 남기는 쪽이 안전
        return True


def acquire_powerpoint() -> PowerPointSession:
    import win32com.client as win32

    was_running = is_powerpoint_running()
    app = win32.gencache.EnsureDispatch("PowerPoint.Application")
    return PowerPointSession(app=app, was_running=was_running)


def _wait_powerpoint_exit(timeout: float = 8.0) -> None:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if not is_powerpoint_running():
            return
        time.sleep(0.25)
    logger.warning("PowerPoint 프로세스 종료 대기 시간 초과")


def release_powerpoint(session: PowerPointSession | None, presentation: Any) -> None:
    """우리가 연 프레젠테이션만 닫고, 안전할 때만 PowerPoint를 종료한다."""
    if presentation is not None:
        try:
            presentation.Saved = True
            presentation.Close()
        except Exception:
            logger.debug("presentation.Close 실패", exc_info=True)

    if session is None:
        return
    if session.was_running:
        return

    try:
        remaining = session.app.Presentations.Count
    except Exception:
        logger.debug("Presentations.Count 조회 실패 — Quit 생략", exc_info=True)
        return
    if remaining > 0:
        # 생성 중에 사용자가 다른 PPT를 열었으면 그대로 둔다
        return

    try:
        session.app.Quit()
    except Exception:
        logger.debug("ppt.Quit 실패", exc_info=True)
        return
    _wait_powerpoint_exit()


def com_call(func: Callable[..., T], *args: Any, **kwargs: Any) -> T:
    """스레드 풀 워커에서 COM 작업을 실행한다. CoInitialize/CoUninitialize 짝을 맞춘다."""
    import pythoncom

    pythoncom.CoInitialize()
    try:
        return func(*args, **kwargs)
    except BaseException as exc:
        # 트레이스백 프레임이 COM 객체를 붙잡은 채 CoUninitialize되지 않게 지역 변수를 비운다
        if exc.__traceback__ is not None:
            traceback.clear_frames(exc.__traceback__.tb_next)
        raise
    finally:
        pythoncom.CoUninitialize()
