"""주차별 OBS 장면 모음 — 그 주 목차 값으로 미리 만들어 두고, OBS 켜기 때 그것으로 연다.

만들기(예배 PPT를 만들 때 함께, 또는 `build_week`):
    <SERMON_VIDEO_ROOT>/YYYY/YYYYMMDD/OBS/
        오전/*.txt   낮 자리(주일낮·절기) 자막 — obs_text.build_values
        오후/*.txt   찬양 자리(주일찬양·헌신) 자막
        현재/*.txt   OBS가 읽는 글자(켤 때 오전 또는 오후를 복사)
        예배_스트리밍_YYYYMMDD.json   장면 모음(이름 '예배 스트리밍 YYYYMMDD')
    본보기 장면 모음(OBS_SCENE_TEMPLATE)을 복사해 '현재' 글자 파일 경로를 이 주 폴더로 바꾸고,
    section_config/obs_week_scenes.json의 inline 소스 글자를 이 주 값으로 바꾼다.

켜기(`launch_week`):
    현재 ← 오전|오후, 장면 모음 JSON을 OBS 설정 폴더(basic/scenes)에 넣고
    `obs64 --profile … --collection '예배 스트리밍 YYYYMMDD' --scene 예배준비`로 켠다.
    OBS가 이미 켜져 있으면 장면 모음은 못 바꾸므로 글자만 바꾸고 알린다.

OBS 설정 폴더에 넣은 주차별 장면 모음은 OBS_KEEP_WEEKS개만 남긴다(주차 폴더 원본은 지우지 않는다).
"""

from __future__ import annotations

import json
import os
import re
import shutil
from dataclasses import dataclass, field
from datetime import date, datetime
from pathlib import Path
from typing import Any

from app.engines import obs_text as OT

CONFIG = Path(__file__).resolve().parent.parent / "section_config" / "obs_week_scenes.json"
SLOTS = {"am": "오전", "pm": "오후"}
SERVICE_SLOT = {"day": "오전", "praise": "오후"}
WEEK_FILE_RE = re.compile(r"^예배_스트리밍_(\d{8})\.json$")


class ObsScenesError(RuntimeError):
    pass


@dataclass
class WeekBuild:
    folder: str
    collection: str
    collection_name: str
    warnings: list[str] = field(default_factory=list)


@dataclass
class LaunchResult:
    status: str  # started | already_running | failed
    message: str
    collection_name: str | None = None
    slot: str | None = None


def load_config() -> dict[str, Any]:
    return json.loads(CONFIG.read_text(encoding="utf-8"))


def obs_scenes_dir() -> Path:
    return Path(os.environ.get("APPDATA", "")) / "obs-studio" / "basic" / "scenes"


def week_dir(video_root: Path, sunday: date) -> Path:
    return video_root / f"{sunday:%Y}" / f"{sunday:%Y%m%d}" / load_config()["folder"]


def names(sunday: date) -> tuple[str, str]:
    cfg = load_config()
    ymd = f"{sunday:%Y%m%d}"
    return cfg["collection_name"].format(yyyymmdd=ymd), cfg["collection_file"].format(yyyymmdd=ymd)


def _write_text(path: Path, value: str) -> None:
    data = value.encode("utf-8")
    if path.exists() and path.read_bytes() == data:
        return
    tmp = path.with_suffix(".tmp")
    tmp.write_bytes(data)
    tmp.replace(path)


def _norm_path(p: str) -> str:
    return p.replace("\\", "/").rstrip("/").lower()


def build_week(template: Path, video_root: Path, text_root: Path | None, sunday: date,
               fields: dict[str, str], start_scene: str = "") -> WeekBuild:
    """그 주 OBS 폴더(글자 + 장면 모음)를 만든다. 이미 있으면 다시 쓴다(현재/는 오전으로 맞춘다)."""
    if not template.is_file():
        raise ObsScenesError(f"본보기 OBS 장면 모음이 없습니다(OBS_SCENE_TEMPLATE): {template}")
    cfg = load_config()
    folder = week_dir(video_root, sunday)
    name, file_name = names(sunday)
    res = WeekBuild(folder=str(folder), collection=str(folder / file_name), collection_name=name)

    values: dict[str, dict[str, str]] = {}
    for svc, slot in SERVICE_SLOT.items():
        vals, warns = OT.build_values(svc, fields)
        values[svc] = vals
        res.warnings += [f"OBS {slot}: {w}" for w in warns]
        (folder / slot).mkdir(parents=True, exist_ok=True)
        for key in OT.FILES:
            _write_text(folder / slot / f"{key}.txt", vals[key])
    _copy_slot(folder, "오전")

    data = json.loads(template.read_text(encoding="utf-8"))
    data["name"] = name
    if start_scene:
        scenes = {s.get("name") for s in data.get("sources", []) if s.get("id") == "scene"}
        if start_scene in scenes:
            data["current_scene"] = data["current_program_scene"] = start_scene
        else:
            res.warnings.append(f"본보기 장면 모음에 처음 장면 '{start_scene}'이 없습니다.")
    # '현재' 글자 파일을 읽는 소스 → 이 주 폴더
    old_cur = _norm_path(str(text_root / "현재")) if text_root else None
    retarget = 0
    for src in data.get("sources", []):
        st = src.get("settings") or {}
        f = st.get("file")
        if isinstance(f, str) and st.get("read_from_file"):
            parent = _norm_path(str(Path(f).parent))
            if (old_cur and parent == old_cur) or parent.endswith("/현재"):
                st["file"] = (folder / "현재" / Path(f).name).as_posix()
                retarget += 1
    if not retarget:
        res.warnings.append("본보기 장면 모음에 '현재' 글자 파일을 읽는 텍스트 소스가 없습니다. 글자는 inline 소스만 바뀝니다.")
    # inline 글자
    by_name = {s.get("name"): s for s in data.get("sources", [])}
    for src_name, (svc, key) in cfg["inline"].items():
        src = by_name.get(src_name)
        if src is None:
            res.warnings.append(f"본보기 장면 모음에 '{src_name}' 소스가 없어 건너뛰었습니다.")
            continue
        st = src.setdefault("settings", {})
        if st.get("read_from_file"):
            continue
        st["text"] = values[svc][key]

    out = Path(res.collection)
    tmp = out.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=4), encoding="utf-8")
    tmp.replace(out)
    return res


def _copy_slot(folder: Path, slot_name: str) -> None:
    src = folder / slot_name
    if not src.is_dir():
        raise ObsScenesError(f"OBS 글자 폴더가 없습니다: {src}")
    cur = folder / "현재"
    cur.mkdir(parents=True, exist_ok=True)
    for f in src.glob("*.txt"):
        _write_text(cur / f.name, f.read_text(encoding="utf-8"))


def install(collection: Path, sunday: date, keep: int) -> Path:
    """장면 모음 JSON을 OBS 설정 폴더에 넣는다(OBS가 꺼져 있을 때만 부른다). 오래된 주차 것은 지운다."""
    scenes = obs_scenes_dir()
    if not scenes.is_dir():
        raise ObsScenesError(f"OBS 장면 모음 폴더가 없습니다: {scenes}")
    _, file_name = names(sunday)
    dst = scenes / file_name
    shutil.copy2(collection, dst)
    weekly = sorted((p for p in scenes.iterdir() if WEEK_FILE_RE.match(p.name)), key=lambda p: p.name)
    for old in weekly[:-keep] if keep > 0 else []:
        if old.name != file_name:
            old.unlink(missing_ok=True)
            Path(str(old) + ".bak").unlink(missing_ok=True)
    return dst


def set_last_collection(name: str, file_name: str) -> None:
    """OBS 33은 마지막 장면 모음(user.ini [Basic])을 --collection보다 먼저 쓴다 — 켜기 전에 그 주 것으로 적는다.
    OBS가 꺼져 있을 때만 부른다(켜져 있으면 끌 때 덮어쓴다)."""
    base = obs_scenes_dir().parent.parent
    for ini, file_value in ((base / "user.ini", file_name), (base / "global.ini", file_name.removesuffix(".json"))):
        if not ini.is_file():
            continue
        raw = ini.read_bytes()
        bom = raw.startswith(b"\xef\xbb\xbf")
        lines = raw.decode("utf-8-sig").splitlines()
        out, section, seen = [], "", set()
        for line in lines:
            s = line.strip()
            if s.startswith("[") and s.endswith("]"):
                if section == "[Basic]":
                    out += [f"{k}={v}" for k, v in (("SceneCollection", name), ("SceneCollectionFile", file_value))
                            if k not in seen]
                section = s
            elif section == "[Basic]" and s.split("=", 1)[0] in ("SceneCollection", "SceneCollectionFile"):
                key = s.split("=", 1)[0]
                seen.add(key)
                line = f"{key}={name if key == 'SceneCollection' else file_value}"
            out.append(line)
        if section == "[Basic]":  # [Basic]이 마지막 구역이면
            out += [f"{k}={v}" for k, v in (("SceneCollection", name), ("SceneCollectionFile", file_value)) if k not in seen]
        text = "\r\n".join(out) + "\r\n"
        ini.write_bytes((b"\xef\xbb\xbf" if bom else b"") + text.encode("utf-8"))


def default_slot(now: datetime | None = None) -> str:
    """오후 1시 전이면 오전(낮예배), 그 뒤면 오후(찬양예배)."""
    return "am" if (now or datetime.now()).hour < 13 else "pm"


def this_sunday(today: date | None = None) -> date:
    from datetime import timedelta

    t = today or date.today()
    return t + timedelta(days=(6 - t.weekday()) % 7)


def launch_week(obs_exe: Path, video_root: Path, sunday: date, slot: str, profile: str, start_scene: str,
                keep: int, running: bool, launch) -> LaunchResult:  # type: ignore[no-untyped-def]
    """그 주 장면 모음으로 OBS를 켠다. launch(exe, args)는 분리 실행 함수(broadcast_runner.launch_detached)."""
    if slot not in SLOTS:
        raise ObsScenesError(f"slot은 am(오전)·pm(오후) 중 하나여야 합니다: {slot}")
    folder = week_dir(video_root, sunday)
    name, file_name = names(sunday)
    collection = folder / file_name
    if not collection.is_file():
        raise ObsScenesError(f"{sunday:%Y-%m-%d} OBS 장면 모음이 아직 없습니다: {collection} — 예배 PPT를 만들면 함께 생깁니다.")
    _copy_slot(folder, SLOTS[slot])
    if running:
        return LaunchResult("already_running", f"OBS가 이미 켜져 있어 자막 글자만 {SLOTS[slot]} 것으로 바꿨습니다. "
                            f"장면 모음이 '{name}'이 아니면 OBS 메뉴 [장면 모음]에서 고르세요(목록에 없으면 OBS를 껐다 켜기).",
                            name, slot)
    install(collection, sunday, keep)
    set_last_collection(name, file_name)
    args = ["--profile", profile, "--collection", name]
    if start_scene:
        args += ["--scene", start_scene]
    launch(obs_exe, args)
    return LaunchResult("started", f"OBS를 '{name}'({SLOTS[slot]} 자막)으로 켰습니다.", name, slot)
