"""주일 작업 덱 경로 시험 — 덱을 옮겨도 weekly-draft가 덱을 찾는지 본다(COM·실제 덱 변경 없음).

    .venv\\Scripts\\python.exe -X utf8 scripts\\test_worship_deck_paths.py

1) 지금 설정(deck_sunday_*.json의 folder)으로 올해 덱을 찾는다.
2) 새해 첫 주면 지난해 덱을 원본으로, 올해 덱은 같은 폴더에 만들도록 잡는다.
3) %TEMP%의 가짜 05 PPT: 설정 폴더에 없으면 하위 폴더에서 찾고 안내를 남긴다. `_보관` 같은 `_` 폴더는 뺀다.
   같은 이름이 두 곳이면 고르지 않고 오류.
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

    print("2) 새해 첫 주")
    first = date(year + 1, 1, 3)
    plan = W._weekly_plan("day", "sunday_day", first)
    check(plan.base.name == f"주일낮예배-{year}.pptx", f"원본 {plan.base.name}")
    check(plan.deck.parent == plan.base.parent and plan.deck.name == f"주일낮예배-{year + 1}.pptx",
          f"저장 {plan.deck}")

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

    print("실패 없음" if not FAILS else f"실패 {FAILS}건")
    raise SystemExit(1 if FAILS else 0)


if __name__ == "__main__":
    main()
