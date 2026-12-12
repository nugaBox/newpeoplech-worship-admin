"""서버 감시 — 작업 스케줄러 '예배관리 서버 감시'가 5분마다 pythonw로 실행한다(창 없음).

- 포트가 닫혀 있으면(서버 꺼짐) 바로 다시 띄운다.
- 포트는 열려 있는데 /health가 두 번 연속(약 10분) 응답하지 않으면 멈춘 것으로 보고 끄고 다시 띄운다.
- 트레이에서 '서버 중지'를 눌러 app/data/server.paused가 있으면 꺼져 있어도 띄우지 않는다.
- 한 일은 app/data/logs/watchdog.log에 남긴다(정상일 때는 남기지 않는다).

수동 확인: .venv\\Scripts\\python.exe bin\\_watchdog.py
"""

from __future__ import annotations

import subprocess
import sys
import time
import urllib.request
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from _server import ROOT, cmd_kill, cmd_wait_free, cmd_wait_up, is_port_open, load_host, load_port  # noqa: E402

LOG = ROOT / "app" / "data" / "logs" / "watchdog.log"
STATE = ROOT / "app" / "data" / "logs" / "watchdog.health-fail"
START = Path(__file__).resolve().parent / "_start_server.py"
PAUSED = ROOT / "app" / "data" / "server.paused"  # 트레이 '서버 중지'


def log(msg: str) -> None:
    LOG.parent.mkdir(parents=True, exist_ok=True)
    with open(LOG, "a", encoding="utf-8") as f:
        f.write(f"{datetime.now():%Y-%m-%d %H:%M:%S} {msg}\n")


def healthy(host: str, port: int) -> bool:
    try:
        with urllib.request.urlopen(f"http://{host}:{port}/health", timeout=15) as r:
            return r.status == 200
    except Exception:
        return False


def start() -> None:
    py = ROOT / ".venv" / "Scripts" / "python.exe"
    flags = subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0  # type: ignore[attr-defined]
    # 출력을 파이프로 받지 않는다 — 띄운 서버가 핸들을 물려받아 파이프가 닫히지 않으면 여기서 끝나지 않는다
    subprocess.run([str(py if py.is_file() else sys.executable), str(START)], cwd=ROOT,
                   stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                   creationflags=flags)
    ok = cmd_wait_up(60.0) == 0
    log("다시 띄움 — " + ("정상 기동" if ok else "60초 안에 포트가 열리지 않음(startup-error.log 확인)"))


def main() -> int:
    host, port = load_host(), load_port()
    if not is_port_open(host, port):
        if PAUSED.exists():  # 사람이 일부러 껐다
            return 0
        log(f"서버 꺼짐(포트 {port} 닫힘)")
        STATE.unlink(missing_ok=True)
        start()
        return 0
    if healthy(host, port):
        STATE.unlink(missing_ok=True)
        return 0
    if not STATE.exists():  # 한 번은 바쁜 것일 수 있다 — 다음 확인까지 기다린다
        STATE.write_text(str(time.time()), encoding="utf-8")
        log("/health 응답 없음(1회) — 다음 확인 때도 같으면 다시 띄움")
        return 0
    log("/health 두 번 연속 응답 없음 — 서버를 끄고 다시 띄움")
    STATE.unlink(missing_ok=True)
    cmd_kill()
    cmd_wait_free()
    start()
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except Exception as exc:  # 감시가 죽어도 기록은 남긴다
        log(f"감시 오류: {type(exc).__name__}: {exc}")
        raise SystemExit(1)
