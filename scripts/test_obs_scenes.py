"""주차별 OBS 장면 모음 시험 — %TEMP%에서만 만든다(실제 OBS 설정·설교 영상 폴더는 건드리지 않음).

    .venv\\Scripts\\python.exe -X utf8 scripts\\test_obs_scenes.py

1) 실제 본보기 장면 모음으로 그 주 폴더(오전·오후·현재 글자 + 장면 모음 JSON)를 만든다.
   '현재' 글자 소스가 모두 그 주 폴더를 가리키고, inline 소스 글자가 목차 값인지 본다.
2) 켜기: OBS가 꺼져 있으면 장면 모음을 OBS 폴더에 넣고 user.ini·global.ini의 마지막 장면 모음을 바꾸고
   --collection으로 켠다. 켜져 있으면 글자만 바꾼다. 오래된 주차 장면 모음은 keep개만 남긴다.
"""

from __future__ import annotations

import json
import os
import shutil
import sys
import tempfile
from datetime import date
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.config import settings  # noqa: E402
from app.engines import obs_scenes as OS  # noqa: E402

FAILS = 0
FIELDS = {
    "R_A_설교제목": "오직 예수님이면 충분합니다", "R_A_본문": "창세기 5장 1~14절", "R_A_설교자": "장실 목사",
    "R_A_강해표시": "", "R_A_기도자": "장성민 안수집사",
    "R_B_예배명": "찬양과 경배", "R_B_설교제목": "우리가 낙심하지^말아야 하는 이유", "R_B_본문": "고린도후서 4장 16~18절",
    "R_B_인도자": "장실 목사", "R_B_기도자": "이라임 권사",
}


def check(ok: bool, msg: str) -> None:
    global FAILS
    print(("  OK  " if ok else "  실패 ") + msg)
    FAILS += not ok


def main() -> None:
    template = Path(settings.obs_scene_template)
    if not template.is_file():
        print(f"본보기 장면 모음이 없어 건너뜁니다: {template}")
        raise SystemExit(0)
    sunday = date(2026, 12, 13)
    tmp = Path(tempfile.mkdtemp())
    try:
        video = tmp / "설교 영상"
        print("1) 만들기")
        got = OS.build_week(template, video, Path(settings.obs_text_dir), sunday, FIELDS, "예배준비")
        folder = Path(got.folder)
        check(folder == video / "2026" / "20261213" / "OBS", f"폴더 {folder}")
        read = lambda slot, k: (folder / slot / f"{k}.txt").read_text(encoding="utf-8")  # noqa: E731
        check(read("현재", "설교제목") == "오직 예수님이면 충분합니다", "현재 = 오전")
        check(read("오후", "설교제목") == "우리가 낙심하지 말아야 하는 이유", "오후 제목의 ^는 띄어쓰기로")
        check(read("오후", "예배명") == "주일찬양예배", "'찬양과 경배'는 주일찬양예배로")
        data = json.loads(Path(got.collection).read_text(encoding="utf-8"))
        check(data["name"] == "예배 스트리밍 20261213" and data["current_scene"] == "예배준비", "이름·처음 장면")
        files = [s["settings"]["file"] for s in data["sources"]
                 if s.get("settings", {}).get("read_from_file") and "현재" in s["settings"].get("file", "")]
        check(bool(files) and all(f.startswith(folder.as_posix()) and os.path.exists(f) for f in files),
              f"'현재' 글자 소스 {len(files)}개가 그 주 폴더를 읽음")
        by = {s["name"]: s for s in data["sources"]}
        check(by["자막-제목-설교제목-주일오후예배"]["settings"]["text"] == "우리가 낙심하지 말아야 하는 이유", "inline 오후 제목")
        check(by["자막-부제목-설교본문"]["settings"]["text"].endswith("창세기 5장 1~14절"), "inline 낮 본문")

        print("2) 켜기")
        appdata = tmp / "appdata"
        scenes = appdata / "obs-studio" / "basic" / "scenes"
        scenes.mkdir(parents=True)
        (appdata / "obs-studio" / "user.ini").write_bytes(
            b"\xef\xbb\xbf[General]\r\nA=1\r\n\r\n[Basic]\r\nProfile=p\r\nSceneCollection=old\r\nSceneCollectionFile=old.json\r\n")
        (appdata / "obs-studio" / "global.ini").write_bytes(b"[Basic]\r\nSceneCollection=old\r\n")
        for ymd in ("20261101", "20261108", "20261115"):
            (scenes / f"예배_스트리밍_{ymd}.json").write_text("{}", encoding="utf-8")
        (scenes / "예배_스트리밍_2027.json").write_text("{}", encoding="utf-8")
        calls: list[list[str]] = []
        with mock.patch.dict(os.environ, {"APPDATA": str(appdata)}):
            res = OS.launch_week(Path("obs64.exe"), video, sunday, "pm", "주일낮예배 스트리밍", "예배준비", 2,
                                 False, lambda exe, args: calls.append(args))
        check(res.status == "started" and calls and calls[0][3] == "예배 스트리밍 20261213", f"켬: {calls}")
        check(read("현재", "설교제목") == "우리가 낙심하지 말아야 하는 이유", "현재 = 오후")
        left = sorted(p.name for p in scenes.iterdir())
        check(left == ["예배_스트리밍_20261115.json", "예배_스트리밍_20261213.json", "예배_스트리밍_2027.json"],
              f"남은 장면 모음 {left}")
        user = (appdata / "obs-studio" / "user.ini").read_bytes()
        check(user.startswith(b"\xef\xbb\xbf") and "SceneCollection=예배 스트리밍 20261213".encode() in user
              and "SceneCollectionFile=예배_스트리밍_20261213.json".encode() in user, "user.ini 마지막 장면 모음")
        glob_ini = (appdata / "obs-studio" / "global.ini").read_text(encoding="utf-8")
        check("SceneCollectionFile=예배_스트리밍_20261213" in glob_ini, "global.ini(없던 키는 추가)")
        with mock.patch.dict(os.environ, {"APPDATA": str(appdata)}):
            res = OS.launch_week(Path("obs64.exe"), video, sunday, "am", "p", "예배준비", 2, True,
                                 lambda exe, args: calls.append(args))
        check(res.status == "already_running" and len(calls) == 1 and read("현재", "설교제목").startswith("오직"),
              "켜져 있으면 글자만")
        try:
            OS.launch_week(Path("obs64.exe"), video, date(2026, 12, 20), "am", "p", "", 2, False, lambda *_: None)
            check(False, "없는 주는 오류여야 한다")
        except OS.ObsScenesError:
            check(True, "장면 모음 없는 주는 오류(예전 방식으로 켠다)")
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    print("실패 없음" if not FAILS else f"실패 {FAILS}건")
    raise SystemExit(1 if FAILS else 0)


if __name__ == "__main__":
    main()
