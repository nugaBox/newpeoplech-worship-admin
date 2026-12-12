"""PowerPoint COM 인스턴스 공용 처리.

PowerPoint는 프로세스가 하나뿐이라 Dispatch하면 사용자가 띄워 둔 PowerPoint(예배 중
찬송가 쇼 등)에 그대로 붙는다. 여기서 Quit()을 부르면 사용자 PPT까지 모두 닫히므로,
우리가 연 프레젠테이션만 Close()하고 Quit()은 "우리가 새로 띄웠고 남은 창이 없을 때"만 한다.
"""

from __future__ import annotations

import csv
import io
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

# 슬라이드쇼 중처럼 Office가 바쁠 때 돌아오는 오류 — 잠시 뒤 다시 부르면 된다
RPC_E_CALL_REJECTED = -2147418111  # 0x80010001
RPC_E_SERVERCALL_RETRYLATER = -2147417846  # 0x8001010A
BUSY_RETRY_TIMEOUT = 30.0


def _is_busy_error(exc: BaseException) -> bool:
    hresult = getattr(exc, "hresult", None)
    if hresult is None and getattr(exc, "args", None):
        hresult = exc.args[0]
    return hresult in (RPC_E_CALL_REJECTED, RPC_E_SERVERCALL_RETRYLATER)


def retry_busy(func: Callable[..., T], *args: Any, **kwargs: Any) -> T:
    deadline = time.monotonic() + BUSY_RETRY_TIMEOUT
    delay = 0.1
    while True:
        try:
            return func(*args, **kwargs)
        except Exception as exc:
            if not _is_busy_error(exc) or time.monotonic() >= deadline:
                raise
            logger.debug("COM 호출이 거부됨(프로그램이 바쁨) — %.1f초 뒤 재시도", delay)
            time.sleep(delay)
            delay = min(delay * 2, 1.0)


def _is_com_object(value: Any) -> bool:
    return hasattr(value, "_oleobj_")


def _unwrap(value: Any) -> Any:
    return value._obj if isinstance(value, ComRetryProxy) else value


def _wrap(value: Any) -> Any:
    return ComRetryProxy(value) if _is_com_object(value) else value


class _RetryMethod:
    __slots__ = ("_method",)

    def __init__(self, method: Callable[..., Any]) -> None:
        self._method = method

    def __call__(self, *args: Any, **kwargs: Any) -> Any:
        args = tuple(_unwrap(a) for a in args)
        kwargs = {k: _unwrap(v) for k, v in kwargs.items()}
        return _wrap(retry_busy(self._method, *args, **kwargs))


class ComRetryProxy:
    """COM 객체 감싸기 — 모든 호출·속성 접근을 RPC_E_CALL_REJECTED 때 재시도한다.
    pywin32에 CoRegisterMessageFilter가 없어 IMessageFilter 대신 이 방식을 쓴다."""

    __slots__ = ("_obj",)

    def __init__(self, obj: Any) -> None:
        object.__setattr__(self, "_obj", obj)

    def __getattr__(self, name: str) -> Any:
        value = retry_busy(getattr, self._obj, name)
        if callable(value) and not _is_com_object(value):
            return _RetryMethod(value)
        return _wrap(value)

    def __setattr__(self, name: str, value: Any) -> None:
        retry_busy(setattr, self._obj, name, _unwrap(value))

    def __call__(self, *args: Any, **kwargs: Any) -> Any:
        return _RetryMethod(self._obj)(*args, **kwargs)

    def __iter__(self):
        items = retry_busy(lambda: list(self._obj))
        return iter([_wrap(item) for item in items])

    def __len__(self) -> int:
        return retry_busy(len, self._obj)

    def __getitem__(self, key: Any) -> Any:
        return _wrap(retry_busy(lambda: self._obj[_unwrap(key)]))

    def __eq__(self, other: object) -> bool:
        return self._obj == _unwrap(other)

    # COM 객체는 해시가 안 되므로 프록시도 해시 불가로 둔다 (__eq__를 정의하면 기본 해시가 사라진다)
    __hash__ = None  # type: ignore[assignment]

    def __bool__(self) -> bool:
        return True


@dataclass
class PowerPointSession:
    app: Any
    was_running: bool


def list_process_ids(image_name: str) -> set[int] | None:
    """실행 중인 프로세스 PID 목록. 확인하지 못하면 None."""
    if sys.platform != "win32":
        return set()
    try:
        result = subprocess.run(
            ["tasklist", "/FI", f"IMAGENAME eq {image_name}", "/FO", "CSV", "/NH"],
            capture_output=True,
            text=True,
            encoding="cp949",
            errors="replace",
            check=False,
        )
    except Exception:
        logger.debug("tasklist 실행 실패", exc_info=True)
        return None
    if result.returncode != 0:
        logger.debug("tasklist 실패 (코드 %s): %s", result.returncode, result.stderr)
        return None
    pids: set[int] = set()
    for row in csv.reader(io.StringIO(result.stdout or "")):
        if len(row) >= 2 and row[0].strip().lower() == image_name.lower():
            try:
                pids.add(int(row[1]))
            except ValueError:
                continue
    return pids


def is_powerpoint_running() -> bool:
    pids = list_process_ids("POWERPNT.EXE")
    # 확인 실패 시 실행 중으로 간주 — 사용자 PPT를 닫는 쪽보다 프로세스를 남기는 쪽이 안전
    return True if pids is None else bool(pids)


def acquire_powerpoint() -> PowerPointSession:
    import win32com.client as win32

    was_running = is_powerpoint_running()
    app = retry_busy(win32.gencache.EnsureDispatch, "PowerPoint.Application")
    return PowerPointSession(app=ComRetryProxy(app), was_running=was_running)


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


SHOW_EXTS = {".ppsx", ".pps", ".ppsm"}


def _run_show(path_str: str) -> str:
    """PowerPoint에 직접 열고 쇼를 시작한다(쇼 진행 중에도). 이미 열려 있으면 그 쇼를 처음부터 다시 띄운다.
    PowerPoint를 끄거나(Quit) 다른 프레젠테이션을 닫지 않는다."""
    import os

    import win32com.client as win32

    app = ComRetryProxy(retry_busy(win32.Dispatch, "PowerPoint.Application"))
    try:
        app.Visible = True  # COM으로 새로 뜬 경우 창이 숨겨지지 않게
    except Exception:
        logger.debug("PowerPoint Visible 설정 실패", exc_info=True)
    target = os.path.normcase(os.path.abspath(path_str))
    pres = None
    for p in app.Presentations:
        try:
            if os.path.normcase(str(p.FullName)) == target:
                pres = p
                break
        except Exception:
            continue
    if pres is not None:
        # 이미 쇼 중이면 그 쇼 창을 앞으로, 아니면 새로 시작
        for sw in app.SlideShowWindows:
            if sw.Presentation.FullName == pres.FullName:
                sw.View.First()
                sw.Activate()
                return "already"
    else:
        pres = app.Presentations.Open(path_str, True, False, False)  # ReadOnly, Untitled=False, WithWindow=False
    pres.SlideShowSettings.Run()
    deadline = time.monotonic() + 5
    while time.monotonic() < deadline:
        for sw in app.SlideShowWindows:
            if sw.Presentation.FullName == pres.FullName:
                try:
                    sw.Activate()
                except Exception:
                    logger.debug("쇼 창 활성화 실패", exc_info=True)
                return "started"
        time.sleep(0.2)
    raise RuntimeError(f"PowerPoint가 쇼를 시작하지 않았습니다: {path_str}")


def run_slideshow(path_str: str) -> str:
    """ppsx 쇼 시작(스레드 풀에서 불러도 된다). 반환: started | already."""
    with POWERPOINT_LOCK:
        return com_call(_run_show, path_str)
