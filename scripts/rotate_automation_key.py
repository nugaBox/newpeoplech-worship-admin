"""자동화 API 키(`/api/automation/*`, 헤더 X-Worship-Api-Key)를 새로 발급한다.

    python scripts/rotate_automation_key.py             # 새 키를 .env와 키 파일에 쓰고 서버를 다시 띄운다
    python scripts/rotate_automation_key.py --no-restart

- 키는 임의 문자열이다(발급 사이트 없음). 서버는 `.env`의 AUTOMATION_API_KEY와 비교만 한다.
- 키 파일 위치는 `.env`의 AUTOMATION_KEY_FILES(;로 구분)에 둔다. 맥의 jubo-finalize가 읽는 NAS 폴더
  `…\\03 주보\\_Claude outputs\\.secrets\\worship_api_key`가 들어 있어야 한다.
- 키는 화면에 출력하지 않는다. 바꾼 뒤 맥 쪽 스킬은 같은 파일을 읽으므로 따로 할 일이 없다.
- 서버를 다시 띄우면 진행 중인 PPT 작업이 끊기니 예배·작업 중에는 --no-restart로 하고 나중에 재시작한다.
"""

from __future__ import annotations

import argparse
import os
import re
import secrets
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
KEY_LINE = re.compile(r"^AUTOMATION_API_KEY=.*$", re.M)
FILES_LINE = re.compile(r"^AUTOMATION_KEY_FILES=(.*)$", re.M)


def read_env(path: Path) -> str:
    with open(path, encoding="utf-8", newline="") as f:  # 줄바꿈(CRLF)을 그대로 보존
        return f.read()


def write_env(path: Path, text: str) -> None:
    with open(path, "w", encoding="utf-8", newline="") as f:
        f.write(text)


def key_files(env_text: str, extra: list[str]) -> list[Path]:
    m = FILES_LINE.search(env_text)
    names = [s.strip() for s in (m.group(1).split(";") if m else []) if s.strip()] + extra
    return [Path(n) for n in dict.fromkeys(names)]


def server_up(port: int = 8000) -> bool:
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/health", timeout=3) as r:
            return r.status == 200
    except Exception:
        return False


def restart_server() -> None:
    out = subprocess.run(["netstat", "-ano"], capture_output=True, text=True, encoding="cp949", errors="replace").stdout
    pids = {l.split()[-1] for l in out.splitlines() if "LISTENING" in l and ":8000 " in l}
    for pid in pids:
        subprocess.run(["taskkill", "/F", "/T", "/PID", pid], capture_output=True)
    time.sleep(3)
    subprocess.run(["wscript.exe", str(ROOT / "scripts" / "start_hidden.vbs")], check=False)
    for _ in range(30):
        time.sleep(2)
        if server_up():
            return
    raise SystemExit("[주의] 서버가 60초 안에 다시 뜨지 않았습니다. 로그: app/data/logs/startup-error.log")


def main() -> None:
    ap = argparse.ArgumentParser(description="자동화 API 키 새로 발급")
    ap.add_argument("--no-restart", action="store_true", help="서버를 다시 띄우지 않는다(.env는 재시작해야 적용됨)")
    ap.add_argument("--env", default=str(ROOT / ".env"), help=".env 위치(시험용)")
    ap.add_argument("--file", action="append", default=[], help="키를 쓸 파일 추가(시험용, 여러 번 가능)")
    args = ap.parse_args()

    env_path = Path(args.env)
    text = read_env(env_path)
    files = key_files(text, args.file)
    if not files:
        raise SystemExit("[중단] 키를 쓸 파일이 없습니다. .env에 AUTOMATION_KEY_FILES=경로1;경로2 를 넣으세요.")
    for f in files:  # 쓰기 전에 폴더가 있는지부터 — 일부만 바뀌는 일을 막는다
        if not f.parent.is_dir():
            raise SystemExit(f"[중단] 키 파일 폴더가 없습니다(아무것도 바꾸지 않았습니다): {f.parent}")

    new = secrets.token_urlsafe(32)
    for f in files:
        with open(f, "w", encoding="utf-8", newline="\n") as fh:  # 기존 키 파일처럼 줄바꿈은 LF
            fh.write(new + "\n")
        print(f"쓰기 완료: {f}")
    line = f"AUTOMATION_API_KEY={new}"
    if KEY_LINE.search(text):
        text = KEY_LINE.sub(lambda _: line, text, count=1)
    else:
        text = text.rstrip("\r\n") + f"\r\n\r\n# 외부 자동화 API 키\r\n{line}\r\n"
    write_env(env_path, text)
    print(f".env 갱신 완료: {env_path}")

    if args.no_restart:
        print("서버는 그대로입니다. 재시작해야 새 키가 적용되고, 그 전까지는 옛 키만 통합니다.")
    else:
        print("서버를 다시 띄웁니다...")
        restart_server()
        print("서버 재시작 완료 — 새 키가 적용됐습니다.")
    print("맥의 jubo-finalize는 같은 NAS 파일을 읽으므로 따로 할 일이 없습니다.")


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")  # type: ignore[attr-defined]
    sys.stderr.reconfigure(encoding="utf-8")  # type: ignore[attr-defined]
    main()
