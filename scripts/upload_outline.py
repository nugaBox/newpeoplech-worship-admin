"""주보 메일머지 xlsx를 예배 목차로 올린다 (worship-outline-upload 스킬이 호출).

이 PC의 서버(127.0.0.1)에 직접 붙는다. 로컬 요청은 auto_login_local로 로그인 없이 통과한다.

    python scripts/upload_outline.py                 # 이번 주일(오늘이 주일이면 오늘)
    python scripts/upload_outline.py --date 2026-11-29
    python scripts/upload_outline.py --dry-run       # 저장하지 않고 검사만

흐름: 서버 확인(꺼져 있으면 start_hidden.vbs로 띄움) → /api/outlines/prefill/xlsx →
xlsx의 F_날짜가 요청 날짜와 같은지 확인 → /api/outlines/validate → 같은 날짜 목차가 있으면
덮어쓰고, 없으면 새로 저장.
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
import time
import urllib.error
import urllib.request
from datetime import date, timedelta
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
BASE = "http://127.0.0.1:8000"


def _request(method: str, path: str, body: dict[str, Any] | None = None) -> Any:
    data = json.dumps(body, ensure_ascii=False).encode("utf-8") if body is not None else None
    req = urllib.request.Request(BASE + path, data=data, method=method,
                                 headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=60) as resp:
            return json.load(resp)
    except urllib.error.HTTPError as exc:
        try:
            detail = json.load(exc).get("detail", "")
        except Exception:
            detail = ""
        raise SystemExit(f"[실패] {method} {path} → HTTP {exc.code}: {detail}") from exc


def _server_up() -> bool:
    try:
        with urllib.request.urlopen(BASE + "/health", timeout=3) as resp:
            return resp.status == 200
    except Exception:
        return False


def ensure_server() -> None:
    if _server_up():
        return
    print("서버가 꺼져 있어 띄웁니다...")
    subprocess.run(["wscript.exe", str(ROOT / "scripts" / "start_hidden.vbs")], check=False)
    for _ in range(30):
        time.sleep(2)
        if _server_up():
            print("서버 시작 완료")
            return
    raise SystemExit(f"[실패] 60초 안에 서버가 뜨지 않았습니다. 로그: {ROOT / 'app/data/logs/startup-error.log'}")


def korean_date(d: date) -> str:
    return f"{d.year}년 {d.month}월 {d.day}일"


def this_sunday(today: date) -> date:
    return today + timedelta(days=(6 - today.weekday()) % 7)


def main() -> None:
    ap = argparse.ArgumentParser(description="주보 메일머지 xlsx → 예배 목차 저장")
    ap.add_argument("--date", help="주일 날짜 YYYY-MM-DD (기본: 이번 주일)")
    ap.add_argument("--dry-run", action="store_true", help="검사만 하고 저장하지 않음")
    args = ap.parse_args()

    sunday = date.fromisoformat(args.date) if args.date else this_sunday(date.today())
    want = korean_date(sunday)

    ensure_server()
    pre = _request("GET", "/api/outlines/prefill/xlsx")
    fields: dict[str, str] = pre["fields"]
    print(f"xlsx: {pre['file']} (수정 {pre['file_modified']})")
    for w in pre.get("warnings", []):
        print(f"  경고: {w}")
    if pre.get("missing_columns"):
        print(f"  빠진 열: {', '.join(pre['missing_columns'])}")

    got = fields.get("F_날짜", "")
    if got != want:
        raise SystemExit(f"[중단] xlsx 날짜가 '{got}'입니다. 요청한 '{want}'와 다릅니다. "
                         "jubo-intake로 이번 주 xlsx를 먼저 만들었는지 확인하세요.")
    print(f"대상: {want} · {fields.get('F_호수', '?')}호")

    val = _request("POST", "/api/outlines/validate", {"fields": fields})
    for issue in val.get("issues", []):
        print(f"  검증 {issue.get('level')}: [{issue.get('field')}] {issue.get('message')}")
    if not val.get("ok", False):
        raise SystemExit("[중단] 검증 오류가 있어 저장하지 않았습니다.")

    if args.dry_run:
        print("dry-run: 저장하지 않았습니다.")
        return

    existing = [o for o in _request("GET", "/api/outlines")["outlines"] if o.get("date") == want]
    body: dict[str, Any] = {"title": want, "date": want, "fields": fields}
    if existing:
        body["id"] = existing[0]["id"]
    saved = _request("POST", "/api/outlines", body)
    verb = "덮어썼습니다" if existing else "새로 저장했습니다"
    print(f"목차를 {verb}: id={saved['id']} · {saved['title']}")
    for w in saved.get("warnings", []):
        print(f"  저장 경고: {w}")
    print(f"확인: {BASE}/outline")


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")  # type: ignore[attr-defined]
    sys.stderr.reconfigure(encoding="utf-8")  # type: ignore[attr-defined]
    main()
