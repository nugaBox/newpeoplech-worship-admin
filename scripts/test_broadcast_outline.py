"""방송용 설교목차 PPT 시험 — 실제 파일은 건드리지 않고 %TEMP%에 복사해서 바꿔 본다.

    .venv\\Scripts\\python.exe -X utf8 scripts\\test_broadcast_outline.py

1) 지금 파일의 소제목을 그대로 다시 넣으면 슬라이드 XML이 같아야 한다(만든 사람이 맞춘 글자 크기 그대로).
2) 소제목 3개·6개로 바꾸면 슬라이드 수가 따라 바뀌고 n번째 슬라이드에서 n번째 줄만 강조된다.
"""

from __future__ import annotations

import re
import shutil
import sys
import tempfile
import zipfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.config import settings  # noqa: E402
from app.engines import broadcast_outline as BO  # noqa: E402

FAILS = 0


def check(ok: bool, msg: str) -> None:
    global FAILS
    print(("  OK  " if ok else "  실패 ") + msg)
    FAILS += not ok


def current_outline(path: Path) -> list[str]:
    with zipfile.ZipFile(path) as z:
        name = BO._slide_order(z)[0][2]
        x = z.read(name).decode("utf-8")
    par = next(p for p in re.findall(r"<a:p>.*?</a:p>", x, re.S) if "<a:t>" in p)
    _, lines, _ = BO._groups(par)
    return [BO.NUM_RE.sub("", "".join(BO._text(r) for r in ln)) for ln in lines]


def norm(x: str) -> str:
    return re.sub(r'p14:creationId [^>]*val="\d+"', "", x).replace(' dirty="0"', "")


def main() -> None:
    folder = Path(settings.broadcast_outline_dir)
    tmp = Path(tempfile.mkdtemp(prefix="bo_test_"))
    for name in (settings.broadcast_outline_day, settings.broadcast_outline_praise):
        src = folder / name
        if not src.exists():
            print(f"[건너뜀] {src} 없음")
            continue
        print(f"[{name}]")
        work = tmp / name
        shutil.copy2(src, work)
        items = current_outline(src)
        res = BO.update_outline_file(work, items, settings.broadcast_outline_max_pt)
        with zipfile.ZipFile(src) as a, zipfile.ZipFile(work) as b:
            same = all(norm(a.read(n).decode()) == norm(b.read(n).decode())
                       for _, _, n in BO._slide_order(a))
        check(same, f"같은 소제목 {len(items)}개 → 슬라이드 그대로 ({res.size_pt:g}pt)")
        for n in (3, 6):
            new = [f"시험 소제목 {k + 1}번" for k in range(n)]
            res = BO.update_outline_file(work, new, settings.broadcast_outline_max_pt)
            check(res.slides == n, f"소제목 {n}개 → {res.slides}장 ({res.size_pt:g}pt) {res.warnings}")
    shutil.rmtree(tmp, ignore_errors=True)
    print("통과" if not FAILS else f"실패 {FAILS}건")
    raise SystemExit(1 if FAILS else 0)


if __name__ == "__main__":
    main()
