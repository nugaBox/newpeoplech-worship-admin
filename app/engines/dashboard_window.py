"""예배 대시보드 창 실행기 — Chrome(--app) 창을 정해진 모니터·위치·크기로 띄운다.

- 모니터/크기/기준 모서리는 .env(DASHBOARD_*)로 바꿀 수 있다. 기본값은 2026-11-08 실측값
  (1번 모니터 1280×1024, 보이는 창 843×357, 좌측 하단).
- 크기·위치는 "눈에 보이는 창" 기준(제목 표시줄 포함, 물리 px). Windows 창에는 보이지 않는
  크기 조절 테두리(96 DPI에서 보통 좌·우·아래 7px)가 있어 SetWindowPos/GetWindowRect 값과 보이는
  영역이 다르다. 창을 띄운 뒤 DwmGetWindowAttribute(DWMWA_EXTENDED_FRAME_BOUNDS)로 그 차이를
  재서, 보이는 영역이 정확히 목표 사각형이 되도록 바깥 사각형을 보정한다.
  창이 뜨기 전(dry-run, GET 계획)에 내는 바깥 사각형은 "보정 전 예상값"이다.
- 예배 중 프레젠터 리모컨 입력이 PowerPoint로 가야 하므로 창을 옮기거나 되살릴 때 포커스를
  가져가지 않는다(SW_SHOWNOACTIVATE / SWP_NOACTIVATE).
- 좌표는 모두 물리 픽셀. 모니터마다 배율이 다를 수 있어 이 스레드만 Per-Monitor DPI 인식으로
  바꿔서 조회·이동한다 (서버 프로세스 전체 설정은 건드리지 않음).
- 이미 떠 있는 대시보드 창(제목 일치)이 있으면 새로 띄우지 않고 그 창만 옮긴다.
- 실패는 DashboardWindowError(한국어 메시지)로만 올린다 — 서버가 죽지 않도록.

CLI: python -m app.engines.dashboard_window [--dry-run]
"""

from __future__ import annotations

import ctypes
import os
import re
import subprocess
import sys
import time
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

from pydantic import BaseModel, Field

DATA_DIR = Path(__file__).resolve().parent.parent / "data"
PROFILE_DIR = DATA_DIR / "dashboard-browser"

# templates/dashboard.html 의 <title> 과 반드시 같아야 한다 (창 찾기 기준)
DASHBOARD_TITLE = "예배 대시보드 · 예배 준비실"
DASHBOARD_PATH = "/dashboard"

ANCHORS = ("bottom-left", "bottom-right", "top-left", "top-right")
FIND_TIMEOUT_SEC = 10.0

# Win32 상수
_DPI_CONTEXT_PER_MONITOR_V2 = -4
_SW_SHOWNOACTIVATE = 4
_WPF_RESTORETOMAXIMIZED = 0x0002
_DWMWA_EXTENDED_FRAME_BOUNDS = 9
_STARTF_USESHOWWINDOW = 0x00000001
# 96 DPI 기준 Windows 10 보이지 않는 테두리 (좌, 위, 우, 아래) — 예상값 계산용, 실제는 창을 띄운 뒤 측정
_ASSUMED_FRAME_96 = (7, 0, 7, 7)
_HWND_TOPMOST = -1
_HWND_NOTOPMOST = -2
_SWP_NOACTIVATE = 0x0010
_SWP_SHOWWINDOW = 0x0040
_SWP_NOOWNERZORDER = 0x0200


class DashboardWindowError(Exception):
    """사용자에게 그대로 보여줄 한국어 메시지."""


class Rect(BaseModel):
    x: int
    y: int
    width: int
    height: int


class FrameMargins(BaseModel):
    """바깥 사각형(GetWindowRect) - 보이는 사각형(DWM) 차이."""

    left: int = 0
    top: int = 0
    right: int = 0
    bottom: int = 0


class MonitorInfo(BaseModel):
    device: str
    left: int
    top: int
    right: int
    bottom: int
    work_left: int
    work_top: int
    work_right: int
    work_bottom: int
    primary: bool
    dpi: int = 96

    @property
    def size_label(self) -> str:
        return f"{self.right - self.left}x{self.bottom - self.top}"


class DashboardWindowPlan(BaseModel):
    url: str
    browser: str = ""
    monitor: MonitorInfo
    monitor_spec: str
    anchor: str
    # 보이는 창 기준 목표 사각형 (DASHBOARD_WIDTH/HEIGHT 그대로)
    rect: Rect
    # SetWindowPos 에 넣을 바깥 사각형 — 보정 전 예상값 (창을 띄운 뒤 실측해서 다시 맞춘다)
    estimated_outer_rect: Rect
    estimated_frame: FrameMargins
    rect_note: str = (
        "rect 는 보이는 창 기준 목표값입니다. estimated_outer_rect 는 보이지 않는 테두리를 "
        "DPI로 짐작한 보정 전 예상값이며, 실제 값은 창을 띄운 뒤 측정해 보정합니다."
    )
    always_on_top: bool
    monitors: list[MonitorInfo]
    warnings: list[str] = Field(default_factory=list)


class DashboardWindowResult(BaseModel):
    ok: bool
    action: str  # opened / moved / dry_run
    message: str
    plan: DashboardWindowPlan
    # 보정 후 실측: 보이는 영역 / 바깥 사각형 / 측정한 테두리
    actual_rect: Rect | None = None
    outer_rect: Rect | None = None
    frame_margins: FrameMargins | None = None
    focus_note: str = ""


# ── DPI ──────────────────────────────────────────────────────────────


@contextmanager
def _per_monitor_dpi() -> Iterator[None]:
    """현재 스레드만 Per-Monitor v2 DPI 인식으로 (물리 좌표 사용). 끝나면 원래대로."""
    user32 = ctypes.windll.user32
    func = getattr(user32, "SetThreadDpiAwarenessContext", None)
    old = None
    if func is not None:
        func.restype = ctypes.c_void_p
        func.argtypes = [ctypes.c_void_p]
        old = func(ctypes.c_void_p(_DPI_CONTEXT_PER_MONITOR_V2))
    try:
        yield
    finally:
        if func is not None and old:
            func(ctypes.c_void_p(old))


def _monitor_dpi(hmonitor: int) -> int:
    try:
        dx, dy = ctypes.c_uint(), ctypes.c_uint()
        ctypes.windll.shcore.GetDpiForMonitor(int(hmonitor), 0, ctypes.byref(dx), ctypes.byref(dy))
        return int(dx.value) or 96
    except Exception:  # noqa: BLE001 — 구형 Windows
        return 96


# ── 모니터 ────────────────────────────────────────────────────────────


def _list_monitors_raw() -> list[MonitorInfo]:
    import win32api

    monitors: list[MonitorInfo] = []
    for hmon, _hdc, _rect in win32api.EnumDisplayMonitors():
        info = win32api.GetMonitorInfo(hmon)
        l, t, r, b = info["Monitor"]
        wl, wt, wr, wb = info["Work"]
        monitors.append(
            MonitorInfo(
                device=str(info.get("Device", "")),
                left=l, top=t, right=r, bottom=b,
                work_left=wl, work_top=wt, work_right=wr, work_bottom=wb,
                primary=bool(info.get("Flags", 0) & 1),
                dpi=_monitor_dpi(int(hmon)),
            )
        )
    return monitors


def list_monitors() -> list[MonitorInfo]:
    """모니터 목록(물리 좌표). 읽기 전용."""
    _require_windows()
    try:
        with _per_monitor_dpi():
            monitors = _list_monitors_raw()
    except ImportError as exc:
        raise DashboardWindowError("pywin32가 설치되어 있지 않아 모니터 정보를 읽을 수 없습니다.") from exc
    except Exception as exc:  # noqa: BLE001
        raise DashboardWindowError(f"모니터 정보를 읽지 못했습니다: {exc}") from exc
    if not monitors:
        raise DashboardWindowError("연결된 모니터를 찾지 못했습니다.")
    return monitors


def _device_number(device: str) -> str:
    m = re.search(r"DISPLAY(\d+)", device, re.IGNORECASE)
    return m.group(1) if m else ""


def select_monitor(monitors: list[MonitorInfo], spec: str) -> tuple[MonitorInfo, list[str]]:
    """설정값으로 모니터 고르기. 못 찾으면 주 모니터 + 경고."""
    warnings: list[str] = []
    primary = next((m for m in monitors if m.primary), monitors[0])
    value = (spec or "").strip()
    if not value or value.lower() == "primary":
        return primary, warnings

    size = re.fullmatch(r"(\d+)\s*[x×*X]\s*(\d+)", value)
    if size:
        w, h = int(size.group(1)), int(size.group(2))
        matched = [m for m in monitors if (m.right - m.left, m.bottom - m.top) == (w, h)]
        if matched:
            if len(matched) > 1:
                warnings.append(
                    f"해상도 {w}x{h} 모니터가 {len(matched)}대라 첫 번째({matched[0].device})를 사용합니다."
                )
            return matched[0], warnings
        warnings.append(f"해상도 {w}x{h} 모니터가 없어 주 모니터({primary.device})에 띄웁니다.")
        return primary, warnings

    number = re.sub(r"^[\\.]+", "", value.upper()).removeprefix("DISPLAY")
    if number.isdigit():
        for m in monitors:
            if _device_number(m.device) == number:
                return m, warnings
        warnings.append(f"DISPLAY{number} 모니터가 없어 주 모니터({primary.device})에 띄웁니다.")
        return primary, warnings

    warnings.append(
        f"DASHBOARD_MONITOR 값 '{value}'을(를) 이해하지 못해 주 모니터에 띄웁니다. "
        "(예: 1280x1024, primary, 1)"
    )
    return primary, warnings


def compute_rect(monitor: MonitorInfo, width: int, height: int, anchor: str) -> Rect:
    """작업 영역 기준 모서리에 붙인 창 사각형. 작업 영역보다 크면 줄인다."""
    work_w = monitor.work_right - monitor.work_left
    work_h = monitor.work_bottom - monitor.work_top
    w = max(200, min(int(width), work_w))
    h = max(150, min(int(height), work_h))
    x = monitor.work_left if anchor.endswith("left") else monitor.work_right - w
    y = monitor.work_bottom - h if anchor.startswith("bottom") else monitor.work_top
    return Rect(x=x, y=y, width=w, height=h)


# ── 브라우저 ──────────────────────────────────────────────────────────


def _app_path_from_registry(exe_name: str) -> Path | None:
    try:
        import winreg
    except ImportError:
        return None
    sub = rf"SOFTWARE\Microsoft\Windows\CurrentVersion\App Paths\{exe_name}"
    for root in (winreg.HKEY_CURRENT_USER, winreg.HKEY_LOCAL_MACHINE):
        try:
            with winreg.OpenKey(root, sub) as key:
                value, _ = winreg.QueryValueEx(key, "")
        except OSError:
            continue
        path = Path(str(value).strip('"'))
        if path.is_file():
            return path
    return None


def find_browser(override: str = "") -> Path:
    """Chrome 우선, 없으면 Edge. override(.env DASHBOARD_BROWSER)가 있으면 그것만 쓴다."""
    if override.strip():
        path = Path(override.strip().strip('"'))
        if path.is_file():
            return path
        raise DashboardWindowError(f"DASHBOARD_BROWSER 경로에 브라우저 실행 파일이 없습니다: {path}")

    env = os.environ
    candidates: list[Path | None] = [_app_path_from_registry("chrome.exe")]
    for base in (env.get("PROGRAMFILES"), env.get("PROGRAMFILES(X86)"), env.get("LOCALAPPDATA")):
        if base:
            candidates.append(Path(base) / "Google" / "Chrome" / "Application" / "chrome.exe")
    candidates.append(_app_path_from_registry("msedge.exe"))
    for base in (env.get("PROGRAMFILES(X86)"), env.get("PROGRAMFILES")):
        if base:
            candidates.append(Path(base) / "Microsoft" / "Edge" / "Application" / "msedge.exe")

    for path in candidates:
        if path and path.is_file():
            return path
    raise DashboardWindowError(
        "Chrome 또는 Edge를 찾을 수 없습니다. 설치하거나 .env 의 DASHBOARD_BROWSER 에 실행 파일 경로를 적어 주세요."
    )


# ── 창 찾기·이동 ──────────────────────────────────────────────────────


def _find_windows(pid: int | None = None) -> list[int]:
    """대시보드 앱 창 핸들. 제목이 정확히 일치하는 Chrome/Edge 최상위 창 (일반 탭 창은 ' - Chrome' 이 붙어 제외)."""
    import win32gui
    import win32process

    found: list[int] = []

    def _cb(hwnd: int, _arg: object) -> bool:
        try:
            if not win32gui.IsWindowVisible(hwnd) and not win32gui.IsIconic(hwnd):
                return True
            if not win32gui.GetClassName(hwnd).startswith("Chrome_WidgetWin"):
                return True
            title = win32gui.GetWindowText(hwnd)
            if title == DASHBOARD_TITLE:
                found.append(hwnd)
            elif pid is not None and title and win32process.GetWindowThreadProcessId(hwnd)[1] == pid:
                # 제목이 아직 바뀌기 전(로딩 중)인 새 창
                if "dashboard" in title.lower() or "127.0.0.1" in title:
                    found.append(hwnd)
        except Exception:  # noqa: BLE001 — 사라진 창 등은 무시
            pass
        return True

    win32gui.EnumWindows(_cb, None)
    return found


def _window_rect(hwnd: int) -> Rect:
    import win32gui

    l, t, r, b = win32gui.GetWindowRect(hwnd)
    return Rect(x=l, y=t, width=r - l, height=b - t)


def _visible_rect(hwnd: int) -> Rect | None:
    """DWM 기준 눈에 보이는 창 사각형 (보이지 않는 테두리 제외). 실패하면 None."""
    from ctypes import wintypes

    rect = wintypes.RECT()
    try:
        hr = ctypes.windll.dwmapi.DwmGetWindowAttribute(
            wintypes.HWND(hwnd),
            wintypes.DWORD(_DWMWA_EXTENDED_FRAME_BOUNDS),
            ctypes.byref(rect),
            wintypes.DWORD(ctypes.sizeof(rect)),
        )
    except Exception:  # noqa: BLE001 — DWM 없음 등
        return None
    if hr != 0:
        return None
    return Rect(x=rect.left, y=rect.top, width=rect.right - rect.left, height=rect.bottom - rect.top)


def _frame_margins(hwnd: int) -> FrameMargins:
    outer = _window_rect(hwnd)
    visible = _visible_rect(hwnd)
    if visible is None:
        return FrameMargins()
    return FrameMargins(
        left=visible.x - outer.x,
        top=visible.y - outer.y,
        right=(outer.x + outer.width) - (visible.x + visible.width),
        bottom=(outer.y + outer.height) - (visible.y + visible.height),
    )


def estimate_frame(dpi: int) -> FrameMargins:
    """창이 뜨기 전 예상 테두리 (DPI 비례)."""
    scale = (dpi or 96) / 96
    l, t, r, b = (round(v * scale) for v in _ASSUMED_FRAME_96)
    return FrameMargins(left=l, top=t, right=r, bottom=b)


def outer_for_visible(target: Rect, m: FrameMargins) -> Rect:
    """보이는 영역이 target 이 되도록 하는 바깥 사각형."""
    return Rect(
        x=target.x - m.left,
        y=target.y - m.top,
        width=target.width + m.left + m.right,
        height=target.height + m.top + m.bottom,
    )


def _restore_no_activate(hwnd: int) -> None:
    """최소화/최대화된 창을 포커스 없이 보통 상태로 되살린다."""
    import win32gui

    # pywin32 312의 win32gui에는 IsZoomed가 없어 user32를 직접 부른다
    if win32gui.IsIconic(hwnd) or ctypes.windll.user32.IsZoomed(hwnd):
        flags, _show, pt_min, pt_max, rc_normal = win32gui.GetWindowPlacement(hwnd)
        win32gui.SetWindowPlacement(
            hwnd, (flags & ~_WPF_RESTORETOMAXIMIZED, _SW_SHOWNOACTIVATE, pt_min, pt_max, rc_normal)
        )
    elif not win32gui.IsWindowVisible(hwnd):
        win32gui.ShowWindow(hwnd, _SW_SHOWNOACTIVATE)


def _place_window(hwnd: int, target: Rect, always_on_top: bool) -> tuple[Rect, Rect, FrameMargins]:
    """보이는 영역이 target 이 되도록 창을 옮긴다 (포커스는 빼앗지 않음).

    테두리 두께는 창이 놓인 모니터의 DPI에 따라 달라서, 목표 모니터로 옮긴 뒤 다시 재고
    다시 맞춘다. 반환: (보이는 사각형, 바깥 사각형, 측정한 테두리)."""
    import win32gui

    _restore_no_activate(hwnd)
    insert_after = _HWND_TOPMOST if always_on_top else _HWND_NOTOPMOST
    flags = _SWP_NOACTIVATE | _SWP_SHOWWINDOW | _SWP_NOOWNERZORDER

    margins = _frame_margins(hwnd)
    visible = target
    for _ in range(5):
        outer = outer_for_visible(target, margins)
        win32gui.SetWindowPos(hwnd, insert_after, outer.x, outer.y, outer.width, outer.height, flags)
        time.sleep(0.25)
        margins = _frame_margins(hwnd)
        visible = _visible_rect(hwnd) or _window_rect(hwnd)
        if visible == target:
            break
    return visible, _window_rect(hwnd), margins


def _return_focus(prev_hwnd: int, dashboard_hwnd: int) -> str:
    """새 창이 포커스를 가져갔으면 원래 창(예: PowerPoint 쇼)에 돌려준다. 최선 노력."""
    import win32gui

    try:
        if win32gui.GetForegroundWindow() != dashboard_hwnd:
            return ""
        if not prev_hwnd or prev_hwnd == dashboard_hwnd or not win32gui.IsWindow(prev_hwnd):
            return "대시보드 창이 포커스를 가져갔습니다."
        win32gui.SetForegroundWindow(prev_hwnd)
    except Exception:  # noqa: BLE001 — Windows 포그라운드 잠금으로 실패할 수 있다
        pass
    try:
        if win32gui.GetForegroundWindow() == dashboard_hwnd:
            return "대시보드 창이 포커스를 가져갔습니다. 발표 화면을 한 번 눌러 주세요."
    except Exception:  # noqa: BLE001
        pass
    return "포커스를 원래 창으로 돌려놓았습니다."


# ── 공개 함수 ─────────────────────────────────────────────────────────


def _require_windows() -> None:
    if sys.platform != "win32":
        raise DashboardWindowError("대시보드 창 실행은 Windows에서만 지원합니다.")


def _dashboard_url() -> str:
    from app.runtime_settings import load_runtime_settings

    try:
        port = load_runtime_settings().port
    except Exception:  # noqa: BLE001 — 설정 파일 손상 시 기본 포트
        port = 8000
    return f"http://127.0.0.1:{port}{DASHBOARD_PATH}"


def build_plan() -> DashboardWindowPlan:
    """창을 어디에 띄울지 계산만 한다 (부작용 없음)."""
    from app.config import settings

    anchor = (settings.dashboard_anchor or "bottom-left").strip().lower()
    warnings: list[str] = []
    if anchor not in ANCHORS:
        warnings.append(f"DASHBOARD_ANCHOR 값 '{anchor}'은(는) 지원하지 않아 bottom-left 로 둡니다.")
        anchor = "bottom-left"

    monitors = list_monitors()
    monitor, monitor_warnings = select_monitor(monitors, settings.dashboard_monitor)
    warnings.extend(monitor_warnings)
    rect = compute_rect(monitor, settings.dashboard_width, settings.dashboard_height, anchor)
    frame = estimate_frame(monitor.dpi)

    browser = ""
    try:
        browser = str(find_browser(settings.dashboard_browser))
    except DashboardWindowError as exc:
        warnings.append(str(exc))

    return DashboardWindowPlan(
        url=_dashboard_url(),
        browser=browser,
        monitor=monitor,
        monitor_spec=settings.dashboard_monitor,
        anchor=anchor,
        rect=rect,
        estimated_outer_rect=outer_for_visible(rect, frame),
        estimated_frame=frame,
        always_on_top=settings.dashboard_always_on_top,
        monitors=monitors,
        warnings=warnings,
    )


def _launch_browser(browser: Path, plan: DashboardWindowPlan) -> int:
    PROFILE_DIR.mkdir(parents=True, exist_ok=True)
    # 창이 뜨기 전이라 예상 테두리로 계산한 바깥 사각형 (뜬 뒤 실측해 다시 맞춘다)
    r = plan.estimated_outer_rect
    args = [
        str(browser),
        f"--app={plan.url}",
        f"--window-size={r.width},{r.height}",
        f"--window-position={r.x},{r.y}",
        # 전용 프로필 — 평소 Chrome 창·탭과 섞이지 않고, 저장된 창 위치 복원도 피한다
        f"--user-data-dir={PROFILE_DIR}",
        "--no-first-run",
        "--no-default-browser-check",
    ]
    flags = getattr(subprocess, "DETACHED_PROCESS", 0) | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
    # 첫 창을 포커스 없이 띄워 달라고 요청 (브라우저가 따르지 않을 수 있어 뒤에서 포커스를 돌려준다)
    startupinfo = subprocess.STARTUPINFO()
    startupinfo.dwFlags |= _STARTF_USESHOWWINDOW
    startupinfo.wShowWindow = _SW_SHOWNOACTIVATE
    try:
        proc = subprocess.Popen(  # noqa: S603 — 인자 목록 고정
            args,
            startupinfo=startupinfo,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            close_fds=True,
            creationflags=flags,
        )
    except OSError as exc:
        raise DashboardWindowError(f"브라우저를 실행하지 못했습니다 ({browser.name}): {exc}") from exc
    return proc.pid


def open_dashboard_window(*, dry_run: bool = False) -> DashboardWindowResult:
    """대시보드 창을 띄우거나(없으면) 정해진 자리로 옮긴다(있으면)."""
    _require_windows()
    plan = build_plan()
    r = plan.rect
    where = f"{plan.monitor.device} {plan.monitor.size_label} · 보이는 창 ({r.x}, {r.y}) {r.width}×{r.height}"

    if dry_run:
        o = plan.estimated_outer_rect
        return DashboardWindowResult(
            ok=True,
            action="dry_run",
            message=f"계산만 했습니다: {where} / 바깥 사각형 보정 전 예상값 ({o.x}, {o.y}) {o.width}×{o.height}",
            plan=plan,
        )

    try:
        import win32gui  # noqa: F401
    except ImportError as exc:
        raise DashboardWindowError("pywin32가 설치되어 있지 않아 창 위치를 맞출 수 없습니다.") from exc

    with _per_monitor_dpi():
        existing = _find_windows()
        if existing:
            try:
                visible, outer, margins = _place_window(existing[0], r, plan.always_on_top)
            except Exception as exc:  # noqa: BLE001
                raise DashboardWindowError(f"열려 있는 대시보드 창을 옮기지 못했습니다: {exc}") from exc
            return DashboardWindowResult(
                ok=visible == r,
                action="moved",
                message=_placed_message("이미 열린 대시보드 창을 제자리로 옮겼습니다.", where, visible, r),
                plan=plan,
                actual_rect=visible,
                outer_rect=outer,
                frame_margins=margins,
            )

        if not plan.browser:
            raise DashboardWindowError(next((w for w in plan.warnings if "브라우저" in w or "Chrome" in w),
                                            "Chrome 또는 Edge를 찾을 수 없습니다."))
        import win32gui

        try:
            prev_foreground = win32gui.GetForegroundWindow()
        except Exception:  # noqa: BLE001
            prev_foreground = 0
        pid = _launch_browser(Path(plan.browser), plan)

        deadline = time.monotonic() + FIND_TIMEOUT_SEC
        hwnds: list[int] = []
        while time.monotonic() < deadline:
            hwnds = _find_windows(pid)
            if hwnds:
                break
            time.sleep(0.3)
        if not hwnds:
            return DashboardWindowResult(
                ok=False,
                action="opened",
                message=(
                    f"브라우저는 실행했지만 {int(FIND_TIMEOUT_SEC)}초 안에 대시보드 창을 찾지 못해 위치를 맞추지 못했습니다. "
                    "서버가 켜져 있는지 확인하고 한 번 더 눌러 주세요."
                ),
                plan=plan,
            )
        # 페이지 제목이 바뀌기 전에 잡힌 경우가 있어 한 번 더 잠깐 기다렸다가 맞춘다
        time.sleep(0.3)
        try:
            visible, outer, margins = _place_window(hwnds[0], r, plan.always_on_top)
        except Exception as exc:  # noqa: BLE001
            raise DashboardWindowError(f"대시보드 창 위치를 맞추지 못했습니다: {exc}") from exc
        focus_note = _return_focus(prev_foreground, hwnds[0])

    return DashboardWindowResult(
        ok=visible == r,
        action="opened",
        message=_placed_message("대시보드 창을 열었습니다.", where, visible, r),
        plan=plan,
        actual_rect=visible,
        outer_rect=outer,
        frame_margins=margins,
        focus_note=focus_note,
    )


def _placed_message(head: str, where: str, visible: Rect, target: Rect) -> str:
    if visible == target:
        return f"{head} ({where})"
    return (
        f"{head} 다만 위치가 목표와 다릅니다 — 목표 ({target.x}, {target.y}) {target.width}×{target.height}, "
        f"실제 ({visible.x}, {visible.y}) {visible.width}×{visible.height}. 한 번 더 눌러 주세요."
    )


def _main(argv: list[str]) -> int:
    dry_run = "--dry-run" in argv
    try:
        result = open_dashboard_window(dry_run=dry_run)
    except DashboardWindowError as exc:
        print(f"[오류] {exc}")
        return 1
    plan = result.plan
    print(result.message)
    print(f"  주소: {plan.url}")
    print(f"  브라우저: {plan.browser or '(없음)'}")
    print(f"  모니터 설정: {plan.monitor_spec} → {plan.monitor.device} ({plan.monitor.size_label}, DPI {plan.monitor.dpi})")
    o = plan.estimated_outer_rect
    print(f"  바깥 사각형(보정 전 예상값): ({o.x}, {o.y}) {o.width}×{o.height}  테두리 {plan.estimated_frame.model_dump()}")
    if result.outer_rect and result.frame_margins:
        q = result.outer_rect
        print(f"  바깥 사각형(실측 보정): ({q.x}, {q.y}) {q.width}×{q.height}  테두리 {result.frame_margins.model_dump()}")
    if result.focus_note:
        print(f"  포커스: {result.focus_note}")
    for w in plan.warnings:
        print(f"  [주의] {w}")
    if dry_run:
        print("  모니터 목록:")
        for m in plan.monitors:
            mark = " (주 모니터)" if m.primary else ""
            print(
                f"    {m.device}{mark}: ({m.left},{m.top})-({m.right},{m.bottom}) "
                f"작업영역 ({m.work_left},{m.work_top})-({m.work_right},{m.work_bottom}) DPI {m.dpi}"
            )
    return 0 if result.ok else 1


if __name__ == "__main__":
    sys.exit(_main(sys.argv[1:]))
