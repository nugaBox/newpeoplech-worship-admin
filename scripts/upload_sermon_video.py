r"""교회 홈페이지 '설교 영상'(VIDEO_SERMON) 게시판에 그 주 낮 예배 글을 올린다(승인대기로 저장됨).

    .venv\Scripts\python.exe -X utf8 scripts\upload_sermon_video.py --date 2026-12-06 [--dry-run] [--no-image] [--force]

- 값: 주보 목차(그 주일)의 R_A_설교제목·R_A_본문·R_A_강해표시, 절기예배면 분류 2(절기 예배), 아니면 1(주일낮예배)
- 설교자 '장 실 목사', 설교일 = 주일, 작성자는 키 기본값(관리자)
- 첨부: <SERMON_VIDEO_ROOT>\YYYY\YYYYMMDD\YYYYMMDD-주일낮예배 설교-Title.jpg, 본문삽입 N (목록 썸네일이 된다)
- 키: Windows 사용자 환경변수 SIIRU_API_KEY (출력하지 않는다). API 명세: web-app-newpeoplech\docs\api\bb-board-reg.md
- 같은 제목·설교일·분류의 글이 있으면 올리지 않는다(--force면 올림).
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
import uuid
import urllib.error
import urllib.parse
import urllib.request
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "scripts"))

from app.config import settings  # noqa: E402
from app.engines import sermon_title as ST  # noqa: E402
from app.engines import worship_ppt as W  # noqa: E402
from app.engines.obs_text import SERIES_RE  # noqa: E402
from app.engines.scripture import find_text_reference  # noqa: E402
from build_worship_ppt import korean_date, outline_fields  # noqa: E402

API = os.environ.get("SIIRU_API_BASE", "https://www.newpeoplech.com")
PREACHER = "장 실 목사"
CONTENT = ("• 주요 챕터\n00:00 성경봉독\n\n• 기타 정보\n"
           "광주새백성교회 홈페이지 : https://www.newpeoplech.com\n"
           "영상 저작권 : © Gwangju New People Church.\n"
           "음원 저작권 : © Godpeople NCB.")


def _key() -> str:
    """Windows는 레지스트리(사용자 환경변수)를 먼저 읽는다 — 키를 바꾼 뒤 서버를 다시 켜지 않아도 새 키가 쓰인다."""
    import hashlib

    key, src = "", ""
    if sys.platform == "win32":
        import winreg
        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, "Environment") as k:
                key = str(winreg.QueryValueEx(k, "SIIRU_API_KEY")[0]).strip()
                src = "사용자 환경변수(레지스트리)"
        except OSError:
            key = ""
    if not key:
        key, src = os.environ.get("SIIRU_API_KEY", "").strip(), "프로세스 환경변수"
    if not key:
        raise SystemExit("[중단] 환경변수 SIIRU_API_KEY가 없습니다.")
    # 원문 대신 SHA-256 앞 8자리만 보여 준다(홈페이지 SY_API_KEY.KEY_HASH 앞부분과 비교용)
    print(f"키: {src} SIIRU_API_KEY, sha256 {hashlib.sha256(key.encode()).hexdigest()[:8]}…")
    return key


def _call(url: str, key: str, data: bytes | None = None, ctype: str | None = None) -> tuple[int, dict]:
    req = urllib.request.Request(url, data=data, method="POST" if data is not None else "GET")
    req.add_header("X-SIIRU-API-KEY", key)
    if ctype:
        req.add_header("Content-Type", ctype)
    try:
        with urllib.request.urlopen(req, timeout=120) as r:
            return r.status, json.loads(r.read().decode("utf-8") or "{}")
    except urllib.error.HTTPError as e:
        body = e.read().decode("utf-8", "replace")
        try:
            return e.code, json.loads(body)
        except ValueError:
            return e.code, {"message": body[:300]}


def _multipart(fields: list[tuple[str, str]], files: list[tuple[str, Path]]) -> tuple[bytes, str]:
    b = uuid.uuid4().hex
    out: list[bytes] = []
    for name, val in fields:
        out += [f"--{b}\r\nContent-Disposition: form-data; name=\"{name}\"\r\n\r\n".encode(), val.encode("utf-8"), b"\r\n"]
    for name, path in files:
        # curl -F와 같게 파일 이름을 UTF-8 그대로 보낸다(서버가 fileOldNm으로 저장)
        out += [f"--{b}\r\nContent-Disposition: form-data; name=\"{name}\"; filename=\"{path.name}\"\r\n"
                "Content-Type: image/jpeg\r\n\r\n".encode("utf-8"), path.read_bytes(), b"\r\n"]
    out.append(f"--{b}--\r\n".encode())
    return b"".join(out), f"multipart/form-data; boundary={b}"


def post_title(raw: str) -> str:
    """게시글 제목. 주보 제목의 '^'(PPT 줄바꿈 표시)는 한 칸 띄어쓰기로, 겹친 공백은 하나로."""
    return re.sub(r"\s+", " ", (raw or "").replace("^", " ")).strip()


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--date", required=True, help="주일 YYYY-MM-DD")
    ap.add_argument("--dry-run", action="store_true", help="보낼 값만 보여 주고 올리지 않음")
    ap.add_argument("--no-image", action="store_true", help="타이틀 JPG 없이 올림")
    ap.add_argument("--force", action="store_true", help="같은 글이 있어도 올림")
    a = ap.parse_args()
    sunday = date.fromisoformat(a.date)

    f = outline_fields(korean_date(sunday))
    title = post_title(f.get("R_A_설교제목") or "")
    if not title:
        raise SystemExit("[중단] 목차에 R_A_설교제목이 없습니다.")
    ref = ST.reference_text(f.get("R_A_본문") or "")
    kind = W.resolve_services(f, sunday)["day"].kind
    ctgry = "2" if kind == "feast_day" else "1"
    theme = ""
    sm, bm = SERIES_RE.search(f.get("R_A_강해표시") or ""), find_text_reference(f.get("R_A_본문") or "")
    if sm and bm:
        theme = f"{bm.book} 강해"
    img = ST.output_path(Path(settings.sermon_video_root), sunday)
    if not a.no_image and not img.is_file():
        raise SystemExit(f"[중단] 타이틀 JPG가 없습니다: {img}  (scripts\\make_sermon_title.py로 먼저 만들거나 --no-image)")

    params = [("boardId", "VIDEO_SERMON"), ("ctgrySn", ctgry), ("boardSj", title),
              ("etc2", ref), ("etc3", PREACHER), ("etc4", f"{sunday:%Y-%m-%d}"), ("boardCn", CONTENT)]
    if theme:
        params.insert(3, ("etc1", theme))
    files = [] if a.no_image else [("files", img)]
    if files:
        params.append(("insrtAt", "N"))  # 본문삽입 끔 — 첨부·목록 썸네일로만 쓴다
    if a.force:
        params.append(("force", "Y"))
    print("올릴 값:")
    for k, v in params:
        print(f"  {k} = {v if k != 'boardCn' else v.splitlines()[0] + ' …'}")
    print(f"  첨부 = {img if files else '(없음)'}")
    if a.dry_run:
        return

    key = _key()
    q = urllib.parse.urlencode({"boardId": "VIDEO_SERMON", "boardSj": title, "etc4": f"{sunday:%Y-%m-%d}", "ctgrySn": ctgry})
    st, js = _call(f"{API}/api/bb/boardExists.do?{q}", key)
    if st != 200:
        raise SystemExit(f"[중단] boardExists {st}: {js}")
    if (js.get("data") or {}).get("exists") and not a.force:
        print(f"이미 있습니다: {json.dumps(js.get('data'), ensure_ascii=False)[:500]}")
        return
    body, ctype = _multipart(params, files)
    st, js = _call(f"{API}/api/bb/boardReg.do", key, body, ctype)
    if st == 400 and theme and "etc1" in json.dumps(js, ensure_ascii=False):
        print(f"설교 주제 '{theme}'가 목록에 없어 빼고 다시 올립니다.")
        params = [p for p in params if p[0] != "etc1"]
        body, ctype = _multipart(params, files)
        st, js = _call(f"{API}/api/bb/boardReg.do", key, body, ctype)
    if st != 200 or js.get("error") != "N":
        raise SystemExit(f"[실패] boardReg {st}: {json.dumps(js, ensure_ascii=False)[:800]}")
    d = js.get("data") or {}
    print(f"등록 완료(승인 {d.get('confmAt')}): {d.get('publicUrl')}")


if __name__ == "__main__":
    main()
