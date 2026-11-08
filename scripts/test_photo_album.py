"""교회 사진 관리 검증 — 임시 DB·임시 라이브러리·가짜 게시판 API로만 동작한다.

실제 홈페이지와 worship.db는 건드리지 않는다.
사용: python scripts/test_photo_album.py [--serve]  (--serve: 검증 없이 화면 확인용 서버만 5분 실행)
"""

from __future__ import annotations

import http.cookiejar
import io
import json
import os
import re
import shutil
import sys
import tempfile
import threading
import time
import unicodedata
import urllib.error
import urllib.parse
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

TEMP = Path(tempfile.mkdtemp(prefix="npc-photo-test-"))
LIBRARY = TEMP / "library"
os.environ["PHOTO_LIBRARY_ROOT"] = str(LIBRARY)
os.environ["SIIRU_API_KEY"] = "test-key"

import app.path_settings as path_settings  # noqa: E402

path_settings.DATA_DIR = TEMP / "data"
path_settings.DB_FILE = TEMP / "data" / "worship.db"

import pillow_heif  # noqa: E402
import uvicorn  # noqa: E402
from PIL import Image  # noqa: E402

from app.config import settings  # noqa: E402
from app.engines import album_api  # noqa: E402
from app.main import app  # noqa: E402

album_api._MIN_CALL_INTERVAL_SECONDS = 0

APP_PORT = 18765
API_PORT = 18766
BASE = f"http://127.0.0.1:{APP_PORT}"
failures: list[str] = []


def check(name: str, ok: bool, detail: object = "") -> None:
    print(f"[{'OK' if ok else 'FAIL'}] {name}{f' — {detail}' if detail != '' and not ok else ''}")
    if not ok:
        failures.append(name)


class MockBoard(BaseHTTPRequestHandler):
    posts: dict[tuple[str, str], str] = {}
    received: list[dict] = []
    reject_auth = False
    force_conflict = False

    def log_message(self, *args: object) -> None:
        pass

    def _reply(self, status: int, payload: dict) -> None:
        body = json.dumps(payload, ensure_ascii=False).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _denied(self) -> bool:
        if self.headers.get("X-SIIRU-API-KEY") == "test-key" and not MockBoard.reject_auth:
            return False
        self._reply(401, {"error": "Y", "code": "UNAUTHORIZED", "message": "키 오류"})
        return True

    def do_GET(self) -> None:
        if self._denied():
            return
        q = urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query)
        seq = MockBoard.posts.get((q["boardSj"][0], q["etc1"][0]))
        items = [{"seq": seq}] if seq else []
        self._reply(200, {"error": "N", "data": {"exists": bool(seq), "list": items}})

    def do_POST(self) -> None:
        length = self.headers.get("Content-Length")
        body = self.rfile.read(int(length or 0))
        if self._denied():
            return
        boundary = self.headers["Content-Type"].split("boundary=")[1].encode()
        fields: dict[str, list[str]] = {}
        files: list[tuple[str, bytes]] = []
        for part in body.split(b"--" + boundary)[1:-1]:
            head, _, content = part[2:-2].partition(b"\r\n\r\n")
            head_text = head.decode()
            name = re.search(r' name="([^"]+)"', head_text).group(1)
            filename = re.search(r'filename="([^"]+)"', head_text)
            if filename:
                files.append((filename.group(1), content))
            else:
                fields.setdefault(name, []).append(content.decode())
        title, event_date = fields["boardSj"][0], fields["etc1"][0]
        if MockBoard.force_conflict:
            self._reply(409, {"error": "Y", "code": "DUPLICATE", "message": "중복", "fieldErrors": {"seq": "EXIST9"}})
            return
        seq = f"SEQ{len(MockBoard.received) + 1}"
        MockBoard.received.append({"fields": fields, "files": files, "length": length})
        MockBoard.posts[(title, event_date)] = seq
        self._reply(200, {"error": "N", "data": {"seq": seq, "publicUrl": f"https://example.test/{seq}"}})


def make_library() -> dict[str, str]:
    event = LIBRARY / "2026" / "20261018 생일자 축하"
    event.mkdir(parents=True)
    exif = Image.Exif()
    exif[0x0112] = 6  # 90도 회전
    Image.new("RGB", (4000, 3000), (200, 30, 30)).save(event / "IMG_10.jpg", exif=exif, quality=90)
    Image.new("RGB", (800, 600), (30, 200, 30)).save(event / "IMG_2.jpg")
    Image.new("RGBA", (300, 300), (0, 0, 255, 128)).save(event / "로고.png")
    pillow_heif.from_pillow(Image.new("RGB", (640, 480), (90, 90, 200))).save(event / "아이폰.heic")
    buffer = io.BytesIO()
    pillow_heif.from_pillow(Image.new("RGB", (320, 240), (10, 200, 200))).save(buffer)
    (event / "공유본.jpg").write_bytes(buffer.getvalue())
    (event / "영상.mp4").write_bytes(b"not really")
    (event / "가짜.jpg").write_bytes(b"this is not jpeg data")
    (event / "빈파일.png").write_bytes(b"")
    (event / "메모.txt").write_text("x")
    (event / "desktop.ini").write_text("x")

    nfd = LIBRARY / "2026" / unicodedata.normalize("NFD", "20261025_맥에서 온 행사")
    nfd.mkdir()
    Image.new("RGB", (640, 480), (5, 5, 5)).save(nfd / "a.jpg")

    (LIBRARY / "2026" / "행사명만").mkdir()
    (LIBRARY / "2026" / "20251018 연도틀림").mkdir()
    (LIBRARY / "2026" / "20261345 날짜틀림").mkdir()
    (LIBRARY / "2026" / "@eaDir").mkdir()
    (LIBRARY / "2026" / "20261101 빈행사").mkdir()
    return {"main": "2026/20261018 생일자 축하", "nfd": f"2026/{nfd.name}"}


def request(opener, method: str, path: str, payload: dict | None = None):
    data = json.dumps(payload).encode() if payload is not None else None
    req = urllib.request.Request(BASE + path, data=data, method=method)
    if data:
        req.add_header("Content-Type", "application/json")
    try:
        with opener.open(req) as res:
            return res.status, res.read()
    except urllib.error.HTTPError as exc:
        return exc.code, exc.read()


def wait_job(opener, job_id: str) -> dict:
    for _ in range(300):
        _, body = request(opener, "GET", f"/api/photos/upload/{job_id}")
        job = json.loads(body)
        if job["state"] != "running":
            return job
        time.sleep(0.1)
    raise TimeoutError(job_id)


def upload(opener, event_id: str, title: str, date: str, files: list[str]) -> tuple[int, dict]:
    status, body = request(
        opener,
        "POST",
        "/api/photos/upload",
        {"event_id": event_id, "title": title, "date": date, "files": files},
    )
    data = json.loads(body)
    return (status, wait_job(opener, data["job_id"])) if status == 200 else (status, data)


def run_checks(opener, ids: dict[str, str]) -> None:
    main_id = ids["main"]
    query = urllib.parse.urlencode

    status, _ = request(
        urllib.request.build_opener(),
        "GET",
        "/api/photos/thumb?" + query({"event_id": main_id, "file": "IMG_2.jpg"}),
    )
    check("비로그인 썸네일 차단", status == 401, status)

    status, body = request(opener, "GET", "/photos")
    check("메뉴 페이지", status == 200 and "교회 사진 관리".encode() in body, status)

    status, body = request(opener, "POST", "/api/photos/scan")
    scan = json.loads(body)
    by_title = {e["title"]: e for e in scan["events"]}
    check("스캔: 정상 폴더 3개", status == 200 and len(scan["events"]) == 3, scan)
    check("스캔: 밑줄 구분 + NFD 행사명", "맥에서 온 행사" in by_title, list(by_title))
    check("스캔: 날짜", by_title["생일자 축하"]["date"] == "2026-10-18")
    check("스캔: 최신순", scan["events"][0]["date"] == "2026-11-01")
    check("스캔: 잘못된 폴더 3개 보고", len(scan["problems"]) == 3, scan["problems"])
    check("스캔: @eaDir 숨김", not any("eaDir" in p["folder"] for p in scan["problems"]))
    check("스캔: 라이브러리 경로", scan["root"] == str(LIBRARY))

    status, body = request(opener, "GET", "/api/photos/event?" + query({"event_id": main_id}))
    detail = json.loads(body)
    names = [p["name"] for p in detail["photos"]]
    check("상세: 사진 5장, 자연 정렬", names[:2] == ["IMG_2.jpg", "IMG_10.jpg"] and len(names) == 5, names)
    reasons = {x["name"]: x["reason"] for x in detail["excluded"]}
    check(
        "상세: 영상·가짜·빈파일·비이미지 제외",
        set(reasons) == {"영상.mp4", "가짜.jpg", "빈파일.png", "메모.txt"},
        reasons,
    )
    check("상세: 게시판 확인 성공·미게시", detail["board_checked"] and detail["post"] is None, detail)
    check("상세: 최근 파일 경고", detail["still_arriving"] is True)

    for name in names:
        status, body = request(opener, "GET", "/api/photos/thumb?" + query({"event_id": main_id, "file": name}))
        image = Image.open(io.BytesIO(body)) if status == 200 else None
        check(f"썸네일 {name}", status == 200 and image.format == "JPEG" and max(image.size) <= 360, status)
    _, body = request(opener, "GET", "/api/photos/thumb?" + query({"event_id": main_id, "file": "IMG_10.jpg"}))
    size = Image.open(io.BytesIO(body)).size
    check("썸네일 EXIF 회전 반영(세로)", size[1] > size[0], size)
    check("썸네일 캐시는 라이브러리 밖", any((path_settings.DATA_DIR / "photo_thumbs").glob("*.jpg")))
    before = sorted(str(p) for p in LIBRARY.rglob("*"))

    attacks = [
        {"event_id": "../secret", "file": "a.jpg"},
        {"event_id": "2026/..", "file": "a.jpg"},
        {"event_id": "2026/..\\..\\x", "file": "a.jpg"},
        {"event_id": main_id, "file": "..\\..\\x.jpg"},
        {"event_id": main_id, "file": "../../../worship.db"},
        {"event_id": main_id, "file": "메모.txt"},
    ]
    for attack in attacks:
        status, _ = request(opener, "GET", "/api/photos/thumb?" + query(attack))
        check(f"경로 차단 {attack}", status in {404, 422}, status)

    status, data = upload(opener, main_id, "제목", "2026-10-18", ["메모.txt"])
    check("업로드: 제외 파일 거부", status == 400, data)
    status, data = upload(opener, main_id, "제목", "2026-13-45", ["IMG_2.jpg"])
    check("업로드: 잘못된 날짜 거부", status == 400, data)
    status, data = upload(opener, main_id, "   ", "2026-10-18", ["IMG_2.jpg"])
    check("업로드: 빈 제목 거부", status == 400, data)
    status, data = upload(opener, main_id, "제목", "2026-10-18", [f"{i}.jpg" for i in range(81)])
    check("업로드: 81장 거부", status == 400 and "80장" in data["detail"], data)
    check("검증 실패 시 전송 없음", not MockBoard.received)

    picked = ["IMG_10.jpg", "로고.png", "공유본.jpg", "아이폰.heic"]
    status, job = upload(opener, main_id, "10월 생일자 축하", "2026-10-18", picked)
    check("업로드: 성공", status == 200 and job["state"] == "done", job)
    sent = MockBoard.received[0]
    uploaded = [name for name, _ in sent["files"]]
    check(
        "전송: 선택한 사진만, 폴더 순서, 전부 jpg",
        uploaded == ["IMG_10.jpg", "공유본.jpg", "로고.jpg", "아이폰.jpg"],
        uploaded,
    )
    check(
        "전송: 제목(수정값)·날짜",
        sent["fields"]["boardSj"] == ["10월 생일자 축하"] and sent["fields"]["etc1"] == ["2026-10-18"],
        sent["fields"],
    )
    check("전송: boardId", sent["fields"]["boardId"] == ["PHOTO"])
    check("전송: 분류·force 없음", not {"ctgryNm", "ctgrySn", "force"} & set(sent["fields"]))
    check("전송: insrtAt 전부 Y", sent["fields"]["insrtAt"] == ["Y"] * 4)
    check("전송: 첫 장만 썸네일", sent["fields"]["thumbAt"] == ["Y", "N", "N", "N"])
    check("전송: Content-Length 있음", bool(sent["length"]))
    first = Image.open(io.BytesIO(sent["files"][0][1]))
    check("변환: JPEG, 긴 변 2560, 세로 회전", first.format == "JPEG" and first.size == (1920, 2560), first.size)
    check("변환: EXIF 제거", not first.getexif())
    check("변환: 전부 JPEG 매직", all(data[:3] == b"\xff\xd8\xff" for _, data in sent["files"]))
    check("결과: 링크", job["post"]["public_url"] == "https://example.test/SEQ1", job)
    check("원본 폴더 변경 없음", before == sorted(str(p) for p in LIBRARY.rglob("*")))

    _, body = request(opener, "POST", "/api/photos/scan")
    listing = {e["event_id"]: e for e in json.loads(body)["events"]}
    check("재스캔: 게시됨 표시", listing[main_id]["post"]["seq"] == "SEQ1", listing[main_id])

    _, body = request(opener, "GET", "/api/photos/event?" + query({"event_id": main_id}))
    check("재열기: 이력의 제목으로 게시 확인", json.loads(body)["post"]["seq"] == "SEQ1", body)

    count = len(MockBoard.received)
    status, job = upload(opener, main_id, "10월 생일자 축하", "2026-10-18", ["IMG_2.jpg"])
    check("중복: 사전 확인으로 차단", job["state"] == "duplicate" and len(MockBoard.received) == count, job)

    MockBoard.force_conflict = True
    status, job = upload(opener, ids["nfd"], "맥에서 온 행사", "2026-10-25", ["a.jpg"])
    MockBoard.force_conflict = False
    check("중복: 서버 409 처리, 기존 글 연결", job["state"] == "duplicate" and job["post"]["seq"] == "EXIST9", job)

    MockBoard.posts.pop(("10월 생일자 축하", "2026-10-18"))
    _, body = request(opener, "GET", "/api/photos/event?" + query({"event_id": main_id}))
    check("게시판에서 삭제되면 미게시로 복귀", json.loads(body)["post"] is None, body)

    MockBoard.reject_auth = True
    status, job = upload(opener, main_id, "새 제목", "2026-10-18", ["IMG_2.jpg"])
    check("키 오류: 구체적 메시지", job["state"] == "failed" and "SIIRU_API_KEY" in job["message"], job)
    status, body = request(opener, "GET", "/api/photos/event?" + query({"event_id": main_id}))
    detail = json.loads(body)
    check(
        "키 오류: 화면은 열리고 경고",
        status == 200 and not detail["board_checked"] and "중복 확인 실패" in detail["board_message"],
        detail,
    )
    MockBoard.reject_auth = False

    broken = LIBRARY / "2026" / "20261101 빈행사" / "깨짐.jpg"
    broken.write_bytes(b"\xff\xd8\xff" + b"garbage" * 20)
    status, _ = request(
        opener, "GET", "/api/photos/thumb?" + query({"event_id": "2026/20261101 빈행사", "file": "깨짐.jpg"})
    )
    check("깨진 사진 썸네일 422", status == 422, status)
    status, job = upload(opener, "2026/20261101 빈행사", "빈행사", "2026-11-01", ["깨짐.jpg"])
    check("깨진 사진 업로드: 파일명 알림, 전송 없음", job["state"] == "failed" and "깨짐.jpg" in job["message"], job)

    status, _ = request(opener, "GET", "/api/settings/paths")
    check("설정 화면 경로 API", status == 200)


def main() -> int:
    ids = make_library()
    api_server = ThreadingHTTPServer(("127.0.0.1", API_PORT), MockBoard)
    threading.Thread(target=api_server.serve_forever, daemon=True).start()
    settings.siiru_api_base = f"http://127.0.0.1:{API_PORT}"
    settings.siiru_api_key = "test-key"

    server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=APP_PORT, log_level="warning"))
    threading.Thread(target=server.run, daemon=True).start()
    while not server.started:
        time.sleep(0.05)

    opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()))
    status, body = request(
        opener,
        "POST",
        "/api/auth/setup",
        {"password": "test-password-1", "password_confirm": "test-password-1"},
    )
    if status != 200:
        print("로그인 준비 실패:", status, body[:300])
        return 1
    try:
        if "--serve" in sys.argv:
            print(f"READY {BASE} / test-password-1", flush=True)
            time.sleep(300)
            return 0
        run_checks(opener, ids)
    finally:
        server.should_exit = True
        api_server.shutdown()
        time.sleep(0.3)
        shutil.rmtree(TEMP, ignore_errors=True)
    print(f"\n실패 {len(failures)}건" if failures else "\n전체 통과")
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
