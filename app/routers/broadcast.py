"""OBS + Snaz 켜기."""

from __future__ import annotations

from pathlib import Path

from fastapi import APIRouter
from fastapi.concurrency import run_in_threadpool
from pydantic import BaseModel

from app.engines.broadcast_runner import LaunchStatus, run_program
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


def _run_all() -> BroadcastResult:
    programs: list[ProgramStatus] = []
    for key, label, fallback in BROADCAST_PROGRAMS:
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
async def run_broadcast() -> BroadcastResult:
    return await run_in_threadpool(_run_all)
