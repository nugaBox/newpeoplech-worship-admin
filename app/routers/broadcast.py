"""OBS + Snaz 켜기.

OBS는 이번 주일(오늘이 주일이면 오늘) 장면 모음이 설교 영상 주차 폴더/OBS에 있으면 그것으로 켠다
(app/engines/obs_scenes.py). 자막은 오후 1시 전이면 오전(낮예배), 뒤면 오후(찬양예배). 없으면 예전처럼 그냥 켠다.
"""

from __future__ import annotations

from pathlib import Path

from fastapi import APIRouter
from fastapi.concurrency import run_in_threadpool
from pydantic import BaseModel

from datetime import date

from fastapi import HTTPException, Query

from app.config import settings
from app.engines import obs_scenes as OS
from app.engines.broadcast_runner import LaunchStatus, is_process_running, launch_detached, run_program
from app.path_settings import PATH_DEFINITIONS, get_resolved_path, is_path_set

router = APIRouter(prefix="/api/run", tags=["run"])

# 실행 순서: OBS → Snaz
BROADCAST_PROGRAMS: list[tuple[str, str, str]] = [
    ("obs_exe", "OBS", "obs64.exe"),
    ("snaz_exe", "Snaz", "Snaz.exe"),
]


class ProgramStatus(BaseModel):
    key: str
    label: str
    status: LaunchStatus
    message: str


class BroadcastResult(BaseModel):
    success: bool
    message: str
    programs: list[ProgramStatus]


def _exe_path(key: str) -> Path | None:
    return get_resolved_path(key) if is_path_set(key) else None


def _run_obs_week(slot: str | None, sunday: date | None, strict: bool) -> ProgramStatus | None:
    """그 주 장면 모음으로 OBS를 켠다. 장면 모음이 없으면 strict가 아니면 None(예전 방식으로 켠다)."""
    try:
        exe = _exe_path("obs_exe")
        if exe is None or not exe.is_file():
            return None if not strict else ProgramStatus(key="obs_exe", label="OBS", status="failed",
                                                         message=f"OBS 실행 파일을 찾을 수 없습니다: {exe}")
        res = OS.launch_week(exe, Path(settings.sermon_video_root), sunday or OS.this_sunday(), slot or OS.default_slot(),
                             settings.obs_profile, settings.obs_start_scene, settings.obs_keep_weeks,
                             is_process_running(exe.name), launch_detached)
        return ProgramStatus(key="obs_exe", label="OBS", status=res.status, message=res.message)  # type: ignore[arg-type]
    except OS.ObsScenesError as exc:
        if strict:
            return ProgramStatus(key="obs_exe", label="OBS", status="failed", message=str(exc))
        return None
    except Exception as exc:  # noqa: BLE001 — 실행 실패가 서버로 번지지 않게 격리
        return ProgramStatus(key="obs_exe", label="OBS", status="failed", message=f"OBS 실행 실패: {exc}")


def _run_all(slot: str | None = None) -> BroadcastResult:
    programs: list[ProgramStatus] = []
    for key, label, fallback in BROADCAST_PROGRAMS:
        if key == "obs_exe":
            week = _run_obs_week(slot, None, strict=False)
            if week is not None:
                programs.append(week)
                continue
        try:
            exe_path = _exe_path(key)
        except Exception:  # noqa: BLE001 — 설정 DB 오류도 해당 프로그램만 실패 처리
            exe_path = None
        status, message = run_program(
            label=label,
            exe_path=exe_path,
            fallback_exe_name=fallback,
            setting_label=PATH_DEFINITIONS[key]["label"],
        )
        programs.append(ProgramStatus(key=key, label=label, status=status, message=message))

    failed = any(p.status == "failed" for p in programs)
    summary = " / ".join(p.message for p in programs)
    return BroadcastResult(success=not failed, message=summary, programs=programs)


@router.post("/broadcast", response_model=BroadcastResult)
async def run_broadcast(slot: str | None = None) -> BroadcastResult:
    """OBS(이번 주일 장면 모음)+Snaz 켜기. slot=am(주일낮예배 자막)|pm(주일찬양예배 자막), 없으면 시각으로."""
    if slot is not None and slot not in OS.SLOTS:
        raise HTTPException(status_code=422, detail=f"slot은 am(낮예배)·pm(찬양예배) 중 하나여야 합니다: {slot}")
    return await run_in_threadpool(_run_all, slot)


@router.post("/obs", response_model=ProgramStatus)
async def run_obs_week(slot: str | None = None, date_: str | None = Query(None, alias="date")) -> ProgramStatus:
    """그 주 장면 모음으로 OBS 켜기. slot=am(오전)|pm(오후), 없으면 시각으로. date=YYYY-MM-DD 주일, 없으면 이번 주일.
    OBS가 켜져 있으면 자막 글자만 바꾼다."""
    sunday = None
    if date_:
        try:
            sunday = date.fromisoformat(date_)
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=f"date는 YYYY-MM-DD 형식이어야 합니다: {date_}") from exc
    res = await run_in_threadpool(_run_obs_week, slot, sunday, True)
    assert res is not None
    return res
