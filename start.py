"""
서버 시작 진입점.

터미널에서 한 번만 실행하면 됩니다:
    python start.py

이후에는 크롬 브라우저(또는 크롬 웹앱)로 접속해 사용합니다.
재시작은 웹 UI 설정 화면에서 할 수 있습니다.
"""

from __future__ import annotations

import os
import sys
import webbrowser
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))
os.chdir(ROOT)

from app.config import settings as app_settings  # noqa: E402
from app.runtime_settings import load_runtime_settings  # noqa: E402


def _find_listening_pid(port: int) -> int | None:
    """Windows: 포트를 점유 중인 LISTENING 프로세스 PID."""
    if os.name != "nt":
        return None
    import subprocess

    result = subprocess.run(
        ["netstat", "-ano"],
        capture_output=True,
        text=True,
        encoding="cp949",
        errors="replace",
    )
    needle = f":{port}"
    for line in result.stdout.splitlines():
        if "LISTENING" not in line or needle not in line:
            continue
        parts = line.split()
        if parts:
            try:
                return int(parts[-1])
            except ValueError:
                continue
    return None


TRAY_MUTEX = "Local\\newpeoplech-worship-tray"  # bin/tray.py single_instance()와 같은 이름


def _tray_running() -> bool:
    import ctypes

    handle = ctypes.windll.kernel32.OpenMutexW(0x00100000, False, TRAY_MUTEX)  # SYNCHRONIZE
    if handle:
        ctypes.windll.kernel32.CloseHandle(handle)
        return True
    return False


def ensure_tray() -> None:
    """서버를 어떤 방법으로 켜든 트레이 아이콘도 함께 띄운다(이미 떠 있으면 그대로).

    cmd /c start 로 한 번 거쳐 띄운다 — 서버의 자식으로 두면 서버 중지·재시작(taskkill /T)
    때 트레이까지 같이 꺼진다. WORSHIP_NO_TRAY=1 이면 띄우지 않는다.
    """
    if os.name != "nt" or os.environ.get("WORSHIP_NO_TRAY") == "1":
        return
    try:
        if _tray_running():
            return
        import subprocess

        pyw = ROOT / ".venv" / "Scripts" / "pythonw.exe"
        tray = ROOT / "bin" / "tray.py"
        if not pyw.is_file() or not tray.is_file():
            return
        subprocess.Popen(
            ["cmd", "/c", "start", "", str(pyw), str(tray)],
            cwd=str(ROOT),
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            creationflags=subprocess.CREATE_NO_WINDOW,  # type: ignore[attr-defined]
        )
    except Exception as exc:  # 트레이가 안 떠도 서버는 켠다
        print(f"[안내] 트레이 아이콘을 띄우지 못했습니다: {exc}")


def main() -> None:
    import socket

    ensure_tray()
    import uvicorn

    from app.logging_setup import setup_logging

    setup_logging()

    rt = load_runtime_settings()
    check_host = "127.0.0.1" if rt.host in ("0.0.0.0", "::") else rt.host
    url = app_settings.public_url.rstrip("/") or f"http://{check_host}:{rt.port}"

    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        if sock.connect_ex((check_host, rt.port)) == 0:
            pid = _find_listening_pid(rt.port)
            print(f"\n[오류] 포트 {rt.port}이(가) 이미 사용 중입니다.")
            if pid:
                print(f"  - 점유 프로세스 PID: {pid}")
                print(f"  - 종료: taskkill /F /T /PID {pid}")
            print("  - 시스템 > 서버에서 중지/재시작을 누르거나")
            print("  - 이전에 켜 둔 터미널/서버를 종료한 뒤 다시 실행하세요.")
            print(f"  - 긴급 제어: 브라우저에서 {url}/control")
            print(f"  - 또는 설정에서 포트를 바꾼 뒤 재시작하세요.\n")
            raise SystemExit(1)

    if rt.open_browser:
        webbrowser.open(url)

    hidden_start = os.environ.get("WORSHIP_HIDDEN_START") == "1"
    use_reload = rt.is_development and not hidden_start
    reload_dirs = [str(ROOT)] if use_reload else None
    uvicorn.run(
        "app.main:app",
        host=rt.host,
        port=rt.port,
        reload=use_reload,
        reload_dirs=reload_dirs,
        proxy_headers=app_settings.trust_proxy_headers,
        forwarded_allow_ips=app_settings.forwarded_allow_ips,
    )


if __name__ == "__main__":
    main()
