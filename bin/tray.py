"""작업표시줄 알림 영역(트레이) 아이콘 — 예배 관리 서버 상태 보기와 켜기·끄기·재시작.

    .venv\\Scripts\\pythonw.exe bin\\tray.py      (시작프로그램 '예배관리' 바로가기가 이것을 띄운다)

- 프로그램과 한 몸: 트레이를 켜면 서버도 켜고(일부러 중지한 상태가 아니면), 서버를 어떤 방법으로 켜든
  start.py가 트레이를 띄운다(start.ensure_tray). 둘 중 무엇을 켜도 둘 다 뜬다.

- 아이콘: 교회 그림 + 오른쪽 아래 점. 초록=정상, 노랑=켜는 중·응답 늦음, 빨강=꺼짐, 회색=일부러 중지함.
- 마우스를 올리면: 서버 상태·포트·외부 주소 연결·마지막 확인 시각.
- 왼쪽 클릭: 예배 대시보드 창(1번 모니터 좌측 하단 작은 앱 창, bin/dashboard.bat 과 같은 동작)을 연다.
  이미 떠 있으면 정해진 자리로 옮겨 앞으로 가져온다.
- 오른쪽 클릭: 대시보드 창 열기 / 예배 관리 열기(브라우저) / 설정 보기 / 서버 시작·재시작·중지 / 로그 폴더 / 트레이 닫기.
- '서버 중지'는 app/data/server.paused를 만들어 감시 작업(bin/_watchdog.py)이 다시 띄우지 않게 한다.
  시작·재시작하면 지운다.
- 트레이를 닫아도 서버는 그대로 돈다.
"""

from __future__ import annotations

import ctypes
import os
import subprocess
import sys
import threading
import time
import urllib.request
import webbrowser
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import pystray  # noqa: E402
from PIL import Image, ImageDraw  # noqa: E402

from _server import ROOT, cmd_kill, cmd_wait_free, cmd_wait_up, is_port_open, load_host, load_port  # noqa: E402

PAUSED = ROOT / "app" / "data" / "server.paused"
LOG_DIR = ROOT / "app" / "data" / "logs"
ICON_PNG = ROOT / "static" / "images" / "favicon" / "favicon-96x96.png"
START = Path(__file__).resolve().parent / "_start_server.py"
POLL_SECONDS = 10
EXTERNAL_EVERY = 6  # 외부 주소는 6번에 한 번(약 1분)만 본다

COLORS = {"ok": (34, 197, 94), "slow": (234, 179, 8), "starting": (234, 179, 8),
          "down": (239, 68, 68), "paused": (156, 163, 175)}
LABELS = {"ok": "정상", "slow": "응답 늦음", "starting": "켜는 중", "down": "꺼짐", "paused": "중지함(자동 재시작 안 함)"}


def public_url() -> str:
    env = ROOT / ".env"
    if env.is_file():
        for line in env.read_text(encoding="utf-8").splitlines():
            if line.startswith("PUBLIC_URL="):
                return line.split("=", 1)[1].strip().rstrip("/")
    return ""


def http_ok(url: str, timeout: float) -> bool:
    try:
        with urllib.request.urlopen(url, timeout=timeout) as r:
            return r.status == 200
    except Exception:
        return False


def make_icon(state: str) -> Image.Image:
    size = 64
    base = Image.open(ICON_PNG).convert("RGBA").resize((size, size), Image.LANCZOS) if ICON_PNG.is_file() \
        else Image.new("RGBA", (size, size), (17, 17, 17, 255))
    draw = ImageDraw.Draw(base)
    r = 13
    cx, cy = size - r - 1, size - r - 1
    draw.ellipse((cx - r - 3, cy - r - 3, cx + r + 3, cy + r + 3), fill=(255, 255, 255, 255))
    draw.ellipse((cx - r, cy - r, cx + r, cy + r), fill=COLORS[state] + (255,))
    return base


def single_instance() -> bool:
    """같은 트레이가 이미 떠 있으면 False (이름 있는 뮤텍스)."""
    if os.name != "nt":
        return True
    ctypes.windll.kernel32.CreateMutexW(None, False, "Local\\newpeoplech-worship-tray")
    return ctypes.windll.kernel32.GetLastError() != 183  # ERROR_ALREADY_EXISTS


class Tray:
    def __init__(self) -> None:
        self.host, self.port = load_host(), load_port()
        self.public = public_url()
        self.state = "starting"
        self.external: bool | None = None
        self.checked = ""
        self.busy = ""  # 시작·중지 중일 때 안내
        self.lock = threading.Lock()
        self.icons = {s: make_icon(s) for s in COLORS}
        self.icon = pystray.Icon("worship-admin", self.icons["starting"], "예배 관리 서버 — 확인 중", self.menu())

    # ── 상태 ──────────────────────────────────────────
    def local_url(self) -> str:
        return f"http://127.0.0.1:{self.port}"

    def check(self, with_external: bool) -> None:
        if self.busy:
            state = "starting"
        elif not is_port_open(self.host, self.port):
            state = "paused" if PAUSED.exists() else "down"
        else:
            state = "ok" if http_ok(f"{self.local_url()}/health", 10) else "slow"
        if state != "ok":
            self.external = False if self.public else None  # 서버가 꺼졌으면 밖에서도 안 된다 — 바로 바꾼다
        elif with_external and self.public:
            self.external = http_ok(f"{self.public}/health", 15)
        self.state = state
        self.checked = datetime.now().strftime("%H:%M:%S")
        self.refresh()

    def tooltip(self) -> str:
        lines = [f"예배 관리 서버: {self.busy or LABELS[self.state]}", f"포트 {self.port}"]
        if self.public and self.external is not None:
            lines.append("외부 주소: " + ("연결됨" if self.external else "안 됨"))
        lines.append(f"확인 {self.checked}")
        return "\n".join(lines)[:127]  # Windows 알림 영역 글자 한도

    def refresh(self) -> None:
        self.icon.icon = self.icons[self.state]
        self.icon.title = self.tooltip()
        self.icon.update_menu()

    def loop(self) -> None:
        n = 0
        while True:
            try:
                self.check(with_external=(n % EXTERNAL_EVERY == 0))
            except Exception:
                pass
            n += 1
            time.sleep(POLL_SECONDS)

    # ── 동작 ──────────────────────────────────────────
    def _run(self, label: str, job) -> None:  # type: ignore[no-untyped-def]
        if not self.lock.acquire(blocking=False):
            return

        def work() -> None:
            self.busy = label
            self.refresh()
            try:
                job()
            except Exception as exc:
                self.notify(f"{label} 실패: {exc}")
            finally:
                self.busy = ""
                self.lock.release()
                self.check(with_external=True)

        threading.Thread(target=work, daemon=True).start()

    def _start(self) -> bool:
        PAUSED.unlink(missing_ok=True)
        py = ROOT / ".venv" / "Scripts" / "python.exe"
        subprocess.run([str(py if py.is_file() else sys.executable), str(START)], cwd=ROOT,
                       stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                       creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0)  # type: ignore[attr-defined]
        return cmd_wait_up(60.0) == 0

    def _stop(self) -> None:
        cmd_kill()
        cmd_wait_free()

    def start(self, *_: object) -> None:
        def job() -> None:
            if is_port_open(self.host, self.port):
                PAUSED.unlink(missing_ok=True)
                return
            self.notify("서버를 켰습니다." if self._start() else
                        "60초 안에 서버가 켜지지 않았습니다. 로그 폴더의 startup-error.log를 확인하세요.")
        self._run("켜는 중", job)

    def restart(self, *_: object) -> None:
        def job() -> None:
            self._stop()
            self.notify("서버를 다시 켰습니다." if self._start() else
                        "60초 안에 서버가 켜지지 않았습니다. 로그 폴더의 startup-error.log를 확인하세요.")
        self._run("다시 켜는 중", job)

    def stop(self, *_: object) -> None:
        def job() -> None:
            PAUSED.write_text(datetime.now().isoformat(timespec="seconds"), encoding="utf-8")
            self._stop()
            self.notify("서버를 껐습니다. '서버 시작'을 누르기 전까지 자동으로 다시 켜지 않습니다.")
        self._run("끄는 중", job)

    def notify(self, msg: str) -> None:
        try:
            self.icon.notify(msg, "예배 관리 서버")
        except Exception:
            pass

    def open_dashboard(self, *_: object) -> None:
        """대시보드 창 — 서버를 거치지 않고 이 트레이에서 띄운다(서버 재시작 때 창이 같이 꺼지지 않게)."""
        if self.state not in ("ok", "slow"):
            self.notify("서버가 켜져 있지 않아 대시보드를 열 수 없습니다. 오른쪽 클릭 > '서버 시작'을 먼저 누르세요.")
            return

        def work() -> None:
            py = ROOT / ".venv" / "Scripts" / "python.exe"
            env = dict(os.environ, PYTHONIOENCODING="utf-8")
            try:
                r = subprocess.run([str(py if py.is_file() else sys.executable), "-m", "app.engines.dashboard_window"],
                                   cwd=ROOT, env=env, stdin=subprocess.DEVNULL, capture_output=True, timeout=60,
                                   creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0)  # type: ignore[attr-defined]
            except Exception as exc:
                self.notify(f"대시보드 창을 열지 못했습니다: {exc}")
                return
            if r.returncode != 0:
                out = (r.stdout or b"").decode("utf-8", errors="replace").strip().splitlines()
                err = next((line for line in out if "[오류]" in line), out[0] if out else f"코드 {r.returncode}")
                self.notify(f"대시보드 창을 열지 못했습니다: {err}")

        threading.Thread(target=work, daemon=True).start()

    def open_app(self, *_: object) -> None:
        webbrowser.open(self.local_url())

    def open_settings(self, *_: object) -> None:
        webbrowser.open(f"{self.local_url()}/settings")

    def open_logs(self, *_: object) -> None:
        os.startfile(LOG_DIR)  # type: ignore[attr-defined]

    def quit(self, *_: object) -> None:
        self.icon.stop()

    def menu(self) -> pystray.Menu:
        up = lambda _: self.state in ("ok", "slow")  # noqa: E731
        idle = lambda _: not self.busy  # noqa: E731
        return pystray.Menu(
            pystray.MenuItem(lambda _: f"상태: {self.busy or LABELS[self.state]}", None, enabled=False),
            pystray.MenuItem("예배 대시보드 창 열기", self.open_dashboard, default=True),
            pystray.MenuItem("예배 관리 열기 (브라우저)", self.open_app, enabled=up),
            pystray.MenuItem("설정 보기", self.open_settings, enabled=up),
            pystray.Menu.SEPARATOR,
            pystray.MenuItem("서버 시작", self.start, enabled=lambda i: idle(i) and not up(i)),
            pystray.MenuItem("서버 재시작", self.restart, enabled=lambda i: idle(i) and up(i)),
            pystray.MenuItem("서버 중지", self.stop, enabled=lambda i: idle(i) and up(i)),
            pystray.Menu.SEPARATOR,
            pystray.MenuItem("로그 폴더 열기", self.open_logs),
            pystray.MenuItem("트레이 아이콘 닫기 (서버는 계속 실행)", self.quit),
        )

    def run(self) -> None:
        def setup(icon: pystray.Icon) -> None:
            icon.visible = True
            # 트레이만 켜도 프로그램 전체가 켜진다 — 서버가 꺼져 있으면(일부러 중지한 게 아니면) 같이 켠다
            if not PAUSED.exists() and not is_port_open(self.host, self.port):
                self.start()
            threading.Thread(target=self.loop, daemon=True).start()
        self.icon.run(setup=setup)


def main() -> int:
    if not single_instance():
        return 0
    Tray().run()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
