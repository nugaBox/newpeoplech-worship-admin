"""주일 작업 덱 경로 시험 — 덱을 옮겨도 weekly-draft가 덱을 찾는지 본다(COM·실제 덱 변경 없음).

    .venv\\Scripts\\python.exe -X utf8 scripts\\test_worship_deck_paths.py

1) 지금 설정(deck_sunday_*.json의 folder)으로 올해 덱을 찾는다.
2) 템플릿: 주일 덱은 예배 PPT/템플릿/<이름>-YYYY-템플릿.pptx(올해 것이 없으면 가장 최근 연도)을 원본으로 한다.
   템플릿이 없으면 새해 첫 주는 지난해 덱을 원본으로, 올해 덱은 같은 폴더에 만든다.
3) %TEMP%의 가짜 05 PPT: 설정 폴더에 없으면 하위 폴더에서 찾고 안내를 남긴다. `_보관` 같은 `_` 폴더는 뺀다.
   같은 이름이 두 곳이면 고르지 않고 오류.
4) 지난주 덱 보관: 기록이 있으면 그 날짜 폴더로(덮어씀), 기록이 없는 주일 덱은 첫 슬라이드 날짜로. 같은 주 다시 실행하면 보관하지 않는다.
"""

from __future__ import annotations

import shutil
import sys
import tempfile
from datetime import date
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.engines import worship_ppt as W  # noqa: E402

FAILS = 0


def check(ok: bool, msg: str) -> None:
    global FAILS
    print(("  OK  " if ok else "  실패 ") + msg)
    FAILS += not ok


def main() -> None:
    year = date.today().year
    print("1) 실제 설정")
    for kind in ("sunday_day", "sunday_praise"):
        deck, note = W.weekly_deck_path(kind, year)
        check(deck.exists() and note is None, f"{kind}: {deck}")

    print("2) 템플릿·새해 첫 주")
    first = date(year + 1, 1, 3)
    plan = W._weekly_plan("day", "sunday_day", first)
    tpl = W.weekly_template("주일낮예배", year + 1)
    check(tpl is not None and plan.base == tpl, f"원본은 템플릿 {plan.base.name}")
    check(plan.deck.name == f"주일낮예배-{year + 1}.pptx", f"저장 {plan.deck}")
    with mock.patch.object(W, "weekly_template", return_value=None):
        plan = W._weekly_plan("day", "sunday_day", first)
        check(plan.base.name == f"주일낮예배-{year}.pptx", f"템플릿 없으면 지난해 덱 {plan.base.name}")
        check(plan.deck.parent == plan.base.parent or "지난 연도" in str(plan.base), f"저장 {plan.deck}")

    print("3) 옮긴 덱")
    tmp = Path(tempfile.mkdtemp())
    try:
        name = f"주일낮예배-{year}.pptx"
        (tmp / "새 폴더" / "깊이").mkdir(parents=True)
        (tmp / "_보관").mkdir()
        (tmp / "_보관" / name).write_bytes(b"x")
        with mock.patch.object(W, "worship_ppt_dir", return_value=tmp):
            deck, note = W.weekly_deck_path("sunday_day", year)
            check(not deck.exists(), "_보관에만 있으면 쓰지 않는다")
            (tmp / "새 폴더" / "깊이" / name).write_bytes(b"x")
            deck, note = W.weekly_deck_path("sunday_day", year)
            check(deck == tmp / "새 폴더" / "깊이" / name and bool(note), "하위 폴더에서 찾고 안내")
            plan = W._weekly_plan("day", "sunday_day", date(year, 6, 7))
            check(plan.base == deck and any("설정 폴더" in w for w in plan.warnings), "계획 경고에 안내가 들어간다")
            (tmp / "새 폴더" / name).write_bytes(b"x")
            try:
                W.weekly_deck_path("sunday_day", year)
                check(False, "두 곳이면 오류여야 한다")
            except W.WorshipPptError:
                check(True, "두 곳이면 고르지 않고 오류")
    finally:
        shutil.rmtree(tmp, ignore_errors=True)

    print("4) 지난주 덱 보관")
    tmp = Path(tempfile.mkdtemp())
    try:
        week = lambda d: tmp / "영상" / f"{d:%Y%m%d}"  # noqa: E731
        deck = tmp / "주일찬양예배-2026.pptx"
        deck.write_bytes(b"final-1213")
        sun1, sun2 = date(2026, 12, 13), date(2026, 12, 20)
        with mock.patch.object(W, "DECK_LOG", tmp / "log.json"), mock.patch.object(W, "week_archive_dir", side_effect=week), \
                mock.patch.object(W, "deck_date", return_value=(2026, 12, 13)):
            plan = W.ServicePlan("praise", "sunday_praise", "주일찬양예배", deck, deck,
                                 week(sun2) / "주일찬양예배-20261220.pptx", False)
            old = week(sun1) / "주일찬양예배-20261213.pptx"
            old.parent.mkdir(parents=True)
            old.write_bytes(b"draft")
            done, _ = W.archive_previous_decks(sun2, {"praise": plan})
            check(done == [str(old)] and old.read_bytes() == b"final-1213", "기록 없는 덱: 첫 슬라이드 날짜 폴더에 덮어씀")
            deck.write_bytes(b"built-1220")
            W.record_built_deck(plan, sun2)
            done, _ = W.archive_previous_decks(sun2, {"praise": plan})
            check(done == [], "같은 주 다시 실행하면 보관하지 않음")
            deck.write_bytes(b"final-1220")
            done, _ = W.archive_previous_decks(date(2026, 12, 27), {"praise": plan})
            arch = week(sun2) / "주일찬양예배-20261220.pptx"
            check(done == [str(arch)] and arch.read_bytes() == b"final-1220", "다음 주 실행: 기록대로 보관")
            done, _ = W.archive_previous_decks(date(2026, 12, 27), {"praise": plan})
            check(done == [], "한 번 보관한 것은 다시 하지 않음")
    finally:
        shutil.rmtree(tmp, ignore_errors=True)

    print("실패 없음" if not FAILS else f"실패 {FAILS}건")
    raise SystemExit(1 if FAILS else 0)


if __name__ == "__main__":
    main()
