"""설교 원고 API 시험 — 실제 D:\\설교 영상 대신 %TEMP%\\sermon_test 를 주 폴더 루트로 쓴다.

    .venv\\Scripts\\python.exe -X utf8 scripts\\test_sermon_files.py [--date 2026-11-29] [--keep]

1) 검색: 낮·찬양 1위 후보 출력
2) 빈 폴더에서 prepare(hwp→hwpx 한글 변환) → zip·mimetype·텍스트 확인
3) 다시 prepare → existing=true
4) GET file / PUT file → 백업은 <작업본>_백업.hwpx 하나만(처음 올리기 전 상태 그대로), _원본 없음
5) 경로 탈출(..\\) 거부
한글(COM)·원고 폴더(NAS)가 필요하다. 실제 폴더는 건드리지 않는다.
이름·호환 규칙만 볼 때는 한글 없이 도는 scripts/test_sermon_naming.py.
"""

from __future__ import annotations

import argparse
import hashlib
import io
import os
import shutil
import sys
import tempfile
import time
import zipfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import json  # noqa: E402
import threading  # noqa: E402
import urllib.error  # noqa: E402
import urllib.parse  # noqa: E402
import urllib.request  # noqa: E402

import uvicorn  # noqa: E402
from fastapi import FastAPI  # noqa: E402

from app.config import settings  # noqa: E402
from app.engines import sermon_files as SF  # noqa: E402
from app.routers import sermon_automation  # noqa: E402


class Resp:
    def __init__(self, status: int, content: bytes, headers: dict[str, str]) -> None:
        self.status_code, self.content, self.headers = status, content, headers
        self.text = content.decode("utf-8", errors="replace")

    def json(self) -> dict:
        return json.loads(self.content)


class Client:
    """시험용 미니 서버(라우터만, 인증 미들웨어 없음)에 urllib로 요청한다."""

    def __init__(self, app: FastAPI, port: int = 8765) -> None:
        self.base = f"http://127.0.0.1:{port}"
        self.server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=port, log_level="warning"))
        threading.Thread(target=self.server.run, daemon=True).start()
        while not self.server.started:
            time.sleep(0.1)

    def close(self) -> None:
        self.server.should_exit = True

    def _req(self, method: str, path: str, params: dict | None = None, json_body: dict | None = None,
             content: bytes | None = None) -> Resp:
        url = self.base + path + ("?" + urllib.parse.urlencode(params) if params else "")
        data, headers = content, {"Content-Type": "application/octet-stream"}
        if json_body is not None:
            data, headers = json.dumps(json_body).encode(), {"Content-Type": "application/json"}
        req = urllib.request.Request(url, data=data, method=method, headers=headers)
        try:
            with urllib.request.urlopen(req, timeout=600) as r:
                return Resp(r.status, r.read(), {k.lower(): v for k, v in r.headers.items()})
        except urllib.error.HTTPError as e:
            return Resp(e.code, e.read(), {k.lower(): v for k, v in e.headers.items()})

    def get(self, path: str, params: dict | None = None) -> Resp:
        return self._req("GET", path, params)

    def post(self, path: str, json: dict) -> Resp:  # noqa: A002
        return self._req("POST", path, json_body=json)

    def put(self, path: str, params: dict, content: bytes) -> Resp:
        return self._req("PUT", path, params, content=content)


def sha(p: Path) -> str:
    return hashlib.sha256(p.read_bytes()).hexdigest()[:12]


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--date", default="2026-11-29")
    ap.add_argument("--keep", action="store_true", help="시험 폴더를 지우지 않는다")
    args = ap.parse_args()

    test_root = Path(tempfile.gettempdir()) / "sermon_test"
    real_root = settings.sermon_video_root
    if test_root.exists():
        shutil.rmtree(test_root)
    settings.sermon_video_root = str(test_root)
    app = FastAPI()
    app.include_router(sermon_automation.router)
    client = Client(app)
    ok = True

    def check(cond: bool, msg: str) -> None:
        nonlocal ok
        print(("  OK  " if cond else "  실패 ") + msg)
        ok = ok and cond

    try:
        print(f"[시험 주 폴더 루트] {test_root}  (실제 {real_root}는 건드리지 않음)")
        r = client.get("/api/automation/sermons/search", params={"date": args.date})
        check(r.status_code == 200, f"search {r.status_code}")
        found = r.json()
        picks: dict[str, str] = {}
        for svc in ("day", "praise"):
            s = found[svc]
            top = s["candidates"][0] if s["candidates"] else None
            print(f"  {svc}: '{s['title']}' → {top and top['path']} (점수 {top and top['score']}), prepared={s['prepared']}")
            if top:
                picks[svc] = top["path"]

        print("[prepare 1회차: 빈 폴더, hwp→hwpx 변환]")
        t0 = time.monotonic()
        r = client.post("/api/automation/sermons/prepare", json={"date": args.date, "picks": picks})
        print(f"  {r.status_code}, {time.monotonic() - t0:.1f}초")
        check(r.status_code == 200, "prepare 200")
        body = r.json()
        check(not body["errors"], f"errors 없음 {body['errors']}")
        for svc in ("day", "praise"):
            p = body.get(svc)
            if not p:
                check(False, f"{svc} 결과 없음")
                continue
            work = Path(p["file"])
            check(not p["existing"], f"{svc} existing=false")
            check(p["original_file"] is None, f"{svc} original_file=null")
            check(work.is_file() and work.name == SF.work_filename(svc, p["title"]), f"{svc} 파일 생성 {work.name}")
            check(not list(work.parent.glob("*_원본.hwpx")), f"{svc} _원본 없음")
            with zipfile.ZipFile(work) as z:
                check(z.read("mimetype") == SF.HWPX_MIMETYPE, f"{svc} mimetype")
            print(f"  {svc} 변환 {p['converted_seconds']}초, 글자 {len(p['text'])}, 앞부분: {p['text'][:120]!r}")
            check(len(p["text"]) > 500, f"{svc} 텍스트 길이")

        print("[prepare 2회차: 이미 있음]")
        before = {svc: sha(Path(body[svc]["file"])) for svc in ("day", "praise") if body.get(svc)}
        r = client.post("/api/automation/sermons/prepare", json={"date": args.date, "picks": picks})
        b2 = r.json()
        for svc in before:
            check(b2[svc]["existing"] is True, f"{svc} existing=true")
            check(sha(Path(b2[svc]["file"])) == before[svc], f"{svc} 작업본 그대로")
        r = client.post("/api/automation/sermons/prepare", json={"date": args.date, "picks": {}})
        check(r.status_code == 200 and r.json()["day"]["existing"], "picks 없이도 기존 작업본 반환")

        print("[GET/PUT file]")
        r = client.get("/api/automation/sermons/file", params={"date": args.date, "service": "praise"})
        check(r.status_code == 200 and r.content[:2] == b"PK", f"GET {r.status_code}, {len(r.content)}바이트")
        print(f"  Content-Disposition: {r.headers.get('content-disposition')}")
        work = Path(b2["praise"]["file"])
        orig_hash = sha(work)
        for i in (1, 2):
            r2 = client.put("/api/automation/sermons/file", params={"date": args.date, "service": "praise"},
                            content=r.content)
            check(r2.status_code == 200, f"PUT {i}회 {r2.status_code} 백업 → {r2.json().get('backup')}")
            time.sleep(1.1)
        names = sorted(p.name for p in work.parent.iterdir())
        print(f"  폴더: {names}")
        check(not any(n.endswith(("_형광펜전백업.hwpx", "_원본.hwpx")) or "_백업-" in n for n in names),
              "_백업 외 백업 없음")
        check(r2.json().get("backup") == str(SF.backup_of(work)), "backup = _백업 경로")
        check(sha(SF.backup_of(work)) == orig_hash, "_백업 = 처음 올리기 전 작업본")
        r3 = client.put("/api/automation/sermons/file", params={"date": args.date, "service": "praise"},
                        content=b"not a zip")
        check(r3.status_code == 400, f"zip 아닌 파일 거부 {r3.status_code} {r3.json()}")
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w") as z:
            z.writestr("mimetype", "application/zip")
        r3 = client.put("/api/automation/sermons/file", params={"date": args.date, "service": "praise"},
                        content=buf.getvalue())
        check(r3.status_code == 400, f"mimetype 다른 zip 거부 {r3.json()}")

        print("[경로 탈출]")
        shutil.rmtree(work.parent)
        for bad in (r"..\..\Windows\win.ini", r"C:\Windows\win.ini", r"\\churchCloud\ARCHIVE\x.hwp",
                    r"이규현목사-이기는성도\..\..\x.hwp"):
            r4 = client.post("/api/automation/sermons/prepare", json={"date": args.date, "picks": {"day": bad}})
            err = r4.json().get("errors", {}).get("day", r4.text)
            check(r4.status_code == 200 and "day" in r4.json()["errors"], f"거부: {bad} → {err}")
        check(not (work.parent / SF.work_filename("day", b2['day']['title'])).exists(), "탈출 시도로 파일이 생기지 않음")
    finally:
        client.close()
        settings.sermon_video_root = real_root
        if not args.keep and test_root.exists():
            shutil.rmtree(test_root, ignore_errors=True)
    print("결과:", "모두 통과" if ok else "실패 있음")
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
