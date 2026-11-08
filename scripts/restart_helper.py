"""서버 종료 후 start.py를 다시 실행한다."""

from __future__ import annotations

import os
import socket
import subprocess
import sys
import time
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

sys.path.insert(0, str(ROOT))

from app.runtime_settings import load_runtime_settings  # noqa: E402


def wait_for_port_free(host: str, port: int, timeout: float = 20.0) -> bool:
    deadline = time.time() + timeout
    while time.time() < deadline:
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
            if sock.connect_ex((host, port)) != 0:
                return True
        time.sleep(0.5)
    return False


def _win_creationflags() -> int:
    if os.name != "nt":
        return 0
    flags = subprocess.DETACHED_PROCESS  # type: ignore[attr-defined]
    flags |= subprocess.CREATE_NEW_PROCESS_GROUP  # type: ignore[attr-defined]
    if PYTHON.name.lower() == "python.exe":
        flags |= subprocess.CREATE_NO_WINDOW  # type: ignore[attr-defined]
    return flags


def main() -> None:
    time.sleep(2)
    rt = load_runtime_settings()
    wait_for_port_free(rt.host, rt.port)

    LOG_DIR.mkdir(parents=True, exist_ok=True)
    env = os.environ.copy()
    env["PYTHONPATH"] = str(ROOT)
    env["WORSHIP_HIDDEN_START"] = "1"

    with open(ERROR_LOG, "a", encoding="utf-8") as err_log:
        err_log.write(f"\n--- restart via {PYTHON.name} ---\n")
        subprocess.Popen(
            [str(PYTHON), str(ROOT / "start.py")],
            cwd=ROOT,
            env=env,
            stdout=err_log,
            stderr=subprocess.STDOUT,
            close_fds=False,
            creationflags=_win_creationflags(),
        )


if __name__ == "__main__":
    main()
