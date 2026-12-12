"""그 주 OBS 장면 모음을 따로 만든다(보통은 예배 PPT를 만들 때 함께 만들어진다).

    .venv\\Scripts\\python.exe -X utf8 scripts\\make_obs_scenes.py --date 2026-12-13
    .venv\\Scripts\\python.exe -X utf8 scripts\\make_obs_scenes.py --date 2026-12-13 --launch am

목차는 예배 관리 프로그램에 올라간 그 주 목차를 쓴다. --launch를 주면 만든 뒤 OBS를 그 장면 모음으로 켠다.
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
from app.engines import obs_scenes as OS  # noqa: E402
from app.engines.broadcast_runner import is_process_running, launch_detached  # noqa: E402
from app.path_settings import get_resolved_path  # noqa: E402
from build_worship_ppt import outline_fields  # noqa: E402
from upload_outline import korean_date  # noqa: E402


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--date", help="주일 YYYY-MM-DD (없으면 이번 주일)")
    ap.add_argument("--launch", choices=["am", "pm"], help="만든 뒤 OBS를 켠다(오전/오후 자막)")
    a = ap.parse_args()
    sunday = date.fromisoformat(a.date) if a.date else OS.this_sunday()
    fields = dict(outline_fields(korean_date(sunday)))
    text_root = Path(settings.obs_text_dir) if (settings.obs_text_dir or "").strip() else None
    got = OS.build_week(Path(settings.obs_scene_template), Path(settings.sermon_video_root), text_root, sunday,
                        fields, settings.obs_start_scene)
    print(f"장면 모음: {got.collection} ('{got.collection_name}')")
    for w in got.warnings:
        print(f"  경고: {w}")
    if a.launch:
        exe = get_resolved_path("obs_exe")
        res = OS.launch_week(Path(exe), Path(settings.sermon_video_root), sunday, a.launch, settings.obs_profile,
                             settings.obs_start_scene, settings.obs_keep_weeks, is_process_running(Path(exe).name),
                             launch_detached)
        print(f"OBS: {res.message}")
    return 0


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")  # type: ignore[attr-defined]
    raise SystemExit(main())
