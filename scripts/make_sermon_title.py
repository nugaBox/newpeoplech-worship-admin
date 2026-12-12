r"""설교 영상 타이틀 JPG만 따로 만든다(Photoshop 필요).

    .venv\Scripts\python.exe -X utf8 scripts\make_sermon_title.py --date 2026-12-13 [--force]

주보 목차(그 주일)에서 R_A_설교제목·R_A_본문·R_A_예배명을 읽어
<SERMON_VIDEO_ROOT>\YYYY\YYYYMMDD\YYYYMMDD-주일낮예배 설교-Title.jpg 를 만든다.
--force: 같은 이름의 JPG가 사람이 만든 것이어도 덮어쓴다.
"""

from __future__ import annotations

import argparse
import sys
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "scripts"))

from app.config import settings  # noqa: E402
from app.engines import sermon_title as ST  # noqa: E402
from app.engines import worship_ppt as W  # noqa: E402
from build_worship_ppt import korean_date, outline_fields  # noqa: E402


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--date", required=True, help="주일 YYYY-MM-DD")
    ap.add_argument("--force", action="store_true")
    a = ap.parse_args()
    sunday = date.fromisoformat(a.date)
    fields = outline_fields(korean_date(sunday))
    plans = W.resolve_services(fields, sunday)  # 절기예배인지 알아내려고
    kind = plans["day"].kind if "day" in plans else "sunday_day"
    psd = ST.find_template(settings.sermon_title_psd, sunday.year)
    out = ST.output_path(Path(settings.sermon_video_root), sunday)
    res = ST.make_title_image(psd, out, kind, fields, settings.sermon_title_line_chars, force=a.force)
    print(res)


if __name__ == "__main__":
    main()
