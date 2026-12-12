"""콘솔·작업표시줄 없이 start.py 실행 (Windows). pythonw 사용."""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
LOG_DIR = ROOT / "app" / "data" / "logs"
ERROR_LOG = LOG_DIR / "startup-error.log"
VENV_PYW = ROOT / ".venv" / "Scripts" / "pythonw.exe"
VENV_PY = ROOT / ".venv" / "Scripts" / "python.exe"

if VENV_PYW.is_file():
    PYTHON = VENV_PYW
elif VENV_PY.is_file():
    PYTHON = VENV_PY
else:
    PYTHON = Path(sys.executable)

START = ROOT / "start.py"


def _win_creationflags() -> int:
    if os.name != "nt":
        return 0
    flags = subprocess.DETACHED_PROCESS  # type: ignore[attr-defined]
    flags |= subprocess.CREATE_NEW_PROCESS_GROUP  # type: ignore[attr-defined]
    if PYTHON.name.lower() == "python.exe":
        flags |= subprocess.CREATE_NO_WINDOW  # type: ignore[attr-defined]
    return flags


def main() -> int:
    if not START.is_file():
        print(f"[오류] start.py 를 찾을 수 없습니다: {START}", file=sys.stderr)
        return 1

    LOG_DIR.mkdir(parents=True, exist_ok=True)
    # 어떤 방법으로 켜든(배치·트레이·감시) 켰으면 '일부러 중지함' 표시는 지운다 — 감시가 다시 지켜 준다
    (ROOT / "app" / "data" / "server.paused").unlink(missing_ok=True)

    env = os.environ.copy()
    env["PYTHONPATH"] = str(ROOT)
    env["WORSHIP_HIDDEN_START"] = "1"

    with open(ERROR_LOG, "a", encoding="utf-8") as err_log:
        err_log.write(f"\n--- start {START} via {PYTHON.name} ---\n")

        proc = subprocess.Popen(
            [str(PYTHON), str(START)],
            cwd=str(ROOT),
            env=env,
            stdout=err_log,
            stderr=subprocess.STDOUT,
            close_fds=False,
            creationflags=_win_creationflags(),
        )

    print(f"서버 프로세스 PID: {proc.pid} ({PYTHON.name})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
