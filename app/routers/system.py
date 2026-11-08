"""시스템 API — 로그, 바로가기."""

from __future__ import annotations

import asyncio
import json
import logging
import queue
from typing import Any

from fastapi import APIRouter, HTTPException
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import StreamingResponse
from pydantic import BaseModel

from app.engines.dashboard_window import (
  DashboardWindowError,
  DashboardWindowPlan,
  DashboardWindowResult,
  build_plan,
  open_dashboard_window,
)
from app.logging_setup import get_recent_logs, subscribe_log_queue, unsubscribe_log_queue
from app.shortcut_service import create_bat_shortcut, list_bat_scripts

router = APIRouter(prefix="/api/system", tags=["system"])
logger = logging.getLogger(__name__)


class BatShortcutResponse(BaseModel):
  ok: bool
  path: str
  message: str


@router.get("/logs")
async def recent_logs(limit: int = 200) -> dict[str, Any]:
  safe_limit = max(1, min(limit, 1000))
  return {"items": get_recent_logs(safe_limit)}


@router.get("/logs/stream")
async def stream_logs() -> StreamingResponse:
  async def event_generator():
    log_q = subscribe_log_queue()
    try:
      for entry in get_recent_logs(150):
        yield f"data: {json.dumps(entry, ensure_ascii=False)}\n\n"
      while True:
        try:
          entry = await asyncio.to_thread(log_q.get, True, 25.0)
          yield f"data: {json.dumps(entry, ensure_ascii=False)}\n\n"
        except queue.Empty:
          yield ": keepalive\n\n"
    finally:
      unsubscribe_log_queue(log_q)

  return StreamingResponse(
    event_generator(),
    media_type="text/event-stream",
    headers={
      "Cache-Control": "no-cache",
      "Connection": "keep-alive",
      "X-Accel-Buffering": "no",
    },
  )


@router.get("/bat-scripts")
async def bat_scripts() -> dict[str, list[dict[str, str]]]:
  return {"items": list_bat_scripts()}


@router.post("/shortcuts/bat/{script_id}", response_model=BatShortcutResponse)
async def make_bat_shortcut(script_id: str) -> BatShortcutResponse:
  try:
    path = create_bat_shortcut(script_id)
  except FileNotFoundError as exc:
    raise HTTPException(status_code=404, detail=str(exc)) from exc
  except OSError as exc:
    raise HTTPException(status_code=400, detail=str(exc)) from exc
  except Exception as exc:
    raise HTTPException(status_code=500, detail=f"바로가기 생성 실패: {exc}") from exc
  return BatShortcutResponse(
    ok=True,
    path=path,
    message=f"바탕화면에 바로가기를 만들었습니다.\n{path}",
  )


@router.get("/dashboard-window", response_model=DashboardWindowPlan)
async def dashboard_window_plan() -> DashboardWindowPlan:
  """대시보드 창을 띄울 위치 계산만 (창은 건드리지 않음)."""
  try:
    return await run_in_threadpool(build_plan)
  except DashboardWindowError as exc:
    raise HTTPException(status_code=400, detail=str(exc)) from exc
  except Exception as exc:  # noqa: BLE001
    logger.exception("대시보드 창 위치 계산 실패")
    raise HTTPException(status_code=500, detail=f"대시보드 창 위치 계산 실패: {exc}") from exc


@router.post("/dashboard-window", response_model=DashboardWindowResult)
async def dashboard_window_open() -> DashboardWindowResult:
  """예배 대시보드 창을 열거나, 이미 열려 있으면 정해진 자리로 옮긴다."""
  try:
    return await run_in_threadpool(open_dashboard_window)
  except DashboardWindowError as exc:
    raise HTTPException(status_code=400, detail=str(exc)) from exc
  except Exception as exc:  # noqa: BLE001 — 창 제어 실패가 서버를 멈추지 않게
    logger.exception("대시보드 창 열기 실패")
    raise HTTPException(status_code=500, detail=f"대시보드 창 열기 실패: {exc}") from exc
