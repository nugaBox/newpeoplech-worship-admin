"""설교 원고 색인 시험 — 실제 원고 폴더를 훑되 DB는 %TEMP%의 임시 worship.db를 쓴다.

    .venv\\Scripts\\python.exe -X utf8 scripts\\test_sermon_index.py

1) 제목·본문 뽑기 규칙(문자열 표본)
2) 원고 폴더 전체 색인 → 두 번째 훑기는 다시 읽지 않음
3) API: library(제목·본문·폴더), status, refresh, search 후보에 doc_title
한글(COM)은 필요 없다. 원고 폴더와 실제 DB는 바꾸지 않는다.
"""

from __future__ import annotations

import sys
import tempfile
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import json
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import uvicorn  # noqa: E402
from fastapi import FastAPI  # noqa: E402

from app import database  # noqa: E402
from app.engines import sermon_index as SI  # noqa: E402
from app.routers import sermon_automation  # noqa: E402

failures: list[str] = []


def check(cond: bool, label: str) -> None:
    print(("  OK  " if cond else "  FAIL") + " " + label)
    if not cond:
        failures.append(label)


def test_extract() -> None:
    print("1) 제목·본문 뽑기")
    cases = [
        ("제  목 : 믿음의 방패 (8)\n본  문 : 에베소서 6장 16절\n\n고대 로마", "믿음의 방패", "엡", 6, 16, 16),
        ("제목 : 받은 은혜를 기억하며 살자 장  실 목사 \n본문 : 고린도전서 15장 9~10절 (광주새백성교회)",
         "받은 은혜를 기억하며 살자", "고전", 15, 9, 10),
        ("(광주시찰 교역자회 2021년 12월 26일(월))\n제 목 : 하나님이 이처럼 사랑하사      본 문 : 요한복음 3장 16절",
         "하나님이 이처럼 사랑하사", "요", 3, 16, 16),
        ("광주새백성교회 담임목사 장  실 \n(호남노회장)          성경본문 : 사무엘상 15:22-23\n제목 : 순종이 제사보다 낫고",
         "순종이 제사보다 낫고", "삼상", 15, 22, 23),
        ("[김미열 목사의 베드로후서 강해(1)] 성도는 누구인가\n•본문 : 벧전 1장 1~12절", "성도는 누구인가", "벧전", 1, 1, 12),
        ("제목 : 거룩한 교회가 미래다 2024.12.22. 주사랑교회 주일오후예배 설교\n본문 : 사도행전 6장 4~7절  장  실 목사",
         "거룩한 교회가 미래다", "행", 6, 4, 7),
        ("제  목 : “여호와는 나의 목자시니” (The Lord is My Shepherd)\n본  문 :  시편 23편 1~6절", "여호와는 나의 목자시니",
         "시", 23, 1, 6),
    ]
    for head, title, abbr, ch, vs, ve in cases:
        h = SI.extract_header(head, "x.hwp")
        r = h.reference
        got = (h.title, r.abbr if r else None, r.chapter if r else None, r.verse_start if r else None,
               r.verse_end if r else None)
        check(got == (title, abbr, ch, vs, ve), f"{title} → {got}")
    h = SI.extract_header("", "구하고 찾고 두드리라(제684호).hwp")
    check(h.title == "구하고 찾고 두드리라" and h.title_source == "filename", f"파일명 대체: {h.title}")


class Client:
    def __init__(self, app: FastAPI, port: int = 8766) -> None:
        self.base = f"http://127.0.0.1:{port}"
        self.server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=port, log_level="warning"))
        threading.Thread(target=self.server.run, daemon=True).start()
        while not self.server.started:
            time.sleep(0.1)

    def req(self, method: str, path: str, params: dict | None = None) -> tuple[int, dict]:
        url = self.base + path + ("?" + urllib.parse.urlencode(params) if params else "")
        try:
            with urllib.request.urlopen(urllib.request.Request(url, method=method, data=b"" if method == "POST" else None),
                                        timeout=600) as r:
                return r.status, json.loads(r.read())
        except urllib.error.HTTPError as e:
            return e.code, json.loads(e.read() or b"{}")


def main() -> int:
    test_extract()
    with tempfile.TemporaryDirectory(prefix="sermon_index_test_") as tmp:
        database.DB_FILE = Path(tmp) / "worship.db"   # 실제 DB 대신
        print("2) 원고 폴더 색인")
        first = SI.scan()
        print(f"     전체 {first.total}, 새로 {first.added}, 읽기 실패 {first.errors}, {first.seconds}초 ({first.root})")
        check(first.total > 0 and first.added == first.total, "처음 훑기에서 모두 새로 들어감")
        second = SI.scan()
        check(second.added == second.updated == second.removed == 0, f"두 번째는 다시 읽지 않음({second.seconds}초)")
        st = SI.status()
        check(st["with_reference"] > st["total"] * 0.7, f"본문을 찾은 문서 {st['with_reference']}/{st['total']}")

        print("3) API")
        app = FastAPI()
        app.include_router(sermon_automation.router)
        c = Client(app)
        code, body = c.req("GET", "/api/automation/sermons/library", {"q": "두드리라"})
        top = body.get("results", [{}])[0]
        check(code == 200 and top.get("title") == "구하고 찾고 두드리라", f"제목 찾기: {top.get('title')} ({top.get('path')})")
        code, body = c.req("GET", "/api/automation/sermons/library", {"ref": "요한복음 3:16"})
        check(code == 200 and body["results"] and all(r["book"] == "요" and r["chapter"] == 3 for r in body["results"]),
              f"본문 찾기 요 3:16 → {body.get('total')}건, 1위 {body['results'][0]['title'] if body.get('results') else None}")
        code, body = c.req("GET", "/api/automation/sermons/library", {"q": "시 23"})
        check(code == 200 and body.get("reference") == "시편 23장", f"q가 본문 표기면 본문으로: {body.get('reference')}")
        code, body = c.req("GET", "/api/automation/sermons/library", {"q": "은혜", "folder": "장실목사"})
        check(code == 200 and all("장실목사" in r["folder"] for r in body["results"]), f"폴더 거르기 {body.get('total')}건")
        code, body = c.req("GET", "/api/automation/sermons/library", {"ref": "없는책 3:1"})
        check(code == 200 and body.get("note"), f"모르는 권: {body.get('note')}")
        code, _ = c.req("GET", "/api/automation/sermons/library")
        check(code == 400, "q·ref 둘 다 없으면 400")
        code, body = c.req("GET", "/api/automation/sermons/library/status")
        check(code == 200 and body["total"] == first.total, f"status total {body.get('total')}")
        code, body = c.req("POST", "/api/automation/sermons/library/refresh")
        check(code == 200 and body["added"] == 0, f"refresh {body}")

        from app.engines import sermon_files as SF
        root = SF.resolve_source_root().path
        cands = SF.search_candidates("하나님이 이처럼 사랑하사", root, reference="요한복음 3:16")
        check(bool(cands) and cands[0]["doc_title"] == "하나님이 이처럼 사랑하사",
              f"주보 후보 검색에 문서 제목: {cands[0]['name'] if cands else None} / {cands[0]['doc_title'] if cands else None}")
        c.server.should_exit = True
    print("\n" + ("전부 통과" if not failures else f"실패 {len(failures)}건: {failures}"))
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
