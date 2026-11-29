"""외부 자동화 API — 맥·휴대폰의 Claude(jubo-finalize)가 주보 마무리 뒤 PPT 초안을 요청한다.

인증은 `AuthMiddleware`가 X-Worship-Api-Key 헤더로 한다(이 경로만). PowerPoint 작업은 몇 분 걸리고
COM이 서버를 멈추게 하면 안 되므로, 스크립트를 별도 프로세스로 띄우고 작업 상태를 조회하게 한다 (AGENTS §5).

    POST /api/automation/weekly-draft   → 202 {job_id}
    GET  /api/automation/jobs/{job_id}  → 상태·단계별 로그·결과
    GET  /api/automation/jobs/{job_id}/preview → 슬라이드 이미지 모음(grid.png)
"""

from __future__ import annotations

import logging
import os
import re
import subprocess
import sys
import threading
import uuid
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Literal

from fastapi import APIRouter, HTTPException
from fastapi.responses import FileResponse, JSONResponse
from pydantic import BaseModel, Field

from app.config import settings

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/api/automation", tags=["automation"])

ROOT = Path(__file__).resolve().parent.parent.parent
STEP_TIMEOUT = 15 * 60
MAX_JOBS = 20


class WeeklyDraftRequest(BaseModel):
    date: str | None = Field(None, description="주일 YYYY-MM-DD. 없으면 이번 주일(오늘이 주일이면 오늘)")
    outline: list[str] | None = Field(None, description="설교 소제목. 없으면 설교목차는 지난주 그대로")
    upload_outline: bool = Field(True, description="주보_메일머지필드.xlsx를 목차로 먼저 올린다")
    ads: Literal["auto", "skip", "require"] = Field(
        "auto", description="auto: 낮예배 덱이 이번 주 것이면 광고를 가져오고 아니면 건너뜀")


class StepLog(BaseModel):
    name: str
    command: str
    returncode: int | None = None
    output: str = ""


class Job(BaseModel):
    job_id: str
    status: Literal["queued", "running", "done", "failed"] = "queued"
    request: WeeklyDraftRequest
    sunday: str
    created_at: str
    finished_at: str | None = None
    steps: list[StepLog] = []
    notes: list[str] = []
    deck: str | None = None
    copy_path: str | None = None
    preview: str | None = None
    error: str | None = None


_jobs: dict[str, Job] = {}
_lock = threading.Lock()


def _sunday(text: str | None) -> date:
    if text:
        try:
            return date.fromisoformat(text)
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=f"date는 YYYY-MM-DD 형식이어야 합니다: {text}") from exc
    today = date.today()
    return today + timedelta(days=(6 - today.weekday()) % 7)


def _run(job: Job, name: str, args: list[str]) -> bool:
    step = StepLog(name=name, command=" ".join(args))
    job.steps.append(step)
    env = dict(os.environ, PYTHONIOENCODING="utf-8", PYTHONPATH=str(ROOT))
    flags = subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0  # type: ignore[attr-defined]
    try:
        proc = subprocess.run([sys.executable, *args], cwd=ROOT, env=env, capture_output=True,
                              text=True, encoding="utf-8", errors="replace", timeout=STEP_TIMEOUT,
                              creationflags=flags)
        step.returncode = proc.returncode
        step.output = (proc.stdout + proc.stderr).strip()
    except subprocess.TimeoutExpired:
        step.returncode = -1
        step.output = f"{STEP_TIMEOUT // 60}분 안에 끝나지 않아 중단했습니다."
    return step.returncode == 0


def _ads_flag(job: Job, sunday: date) -> list[str]:
    mode = job.request.ads
    if mode == "skip":
        job.notes.append("광고는 지난주 그대로 두었습니다(요청).")
        return ["--skip-ads"]
    if mode == "require":
        return []
    from app.engines import praise_ppt as P

    cfg = P.load_config()
    day = settings.day_ppt_template_path.parent / cfg["day_deck_name"].format(year=sunday.year)
    got = P.deck_date(day, cfg) if day.exists() else None
    if got == (sunday.year, sunday.month, sunday.day):
        return []
    job.notes.append(f"낮예배 덱이 아직 이번 주 것이 아니라(덱 날짜 {got}) 광고는 지난주 그대로 두었습니다. "
                     "낮예배 PPT를 만든 뒤 찬양예배 PPT를 다시 만들면 광고가 채워집니다.")
    return ["--skip-ads"]


def _work(job: Job) -> None:
    job.status = "running"
    sunday = date.fromisoformat(job.sunday)
    try:
        if job.request.upload_outline and not _run(
                job, "목차 올리기", ["scripts/upload_outline.py", "--date", job.sunday]):
            raise RuntimeError("목차 올리기 실패")
        args = ["scripts/build_praise_ppt.py", "--date", job.sunday, "--preview"]
        if job.request.outline:
            args += ["--outline", "|".join(job.request.outline)]
        else:
            args += ["--no-outline"]
            job.notes.append("설교 소제목이 없어 설교목차는 지난주 그대로 두었습니다.")
        args += _ads_flag(job, sunday)
        if not _run(job, "찬양예배 PPT 초안", args):
            raise RuntimeError("찬양예배 PPT 초안 실패")
        out = job.steps[-1].output
        for key, attr in (("저장", "deck"), ("복사본", "copy_path"), ("미리보기", "preview")):
            m = re.search(rf"^{key}: (.+)$", out, re.M)
            if m:
                setattr(job, attr, m.group(1).strip())
        job.status = "done"
    except Exception as exc:  # 실패해도 서버는 계속 돈다
        job.status = "failed"
        job.error = str(exc)
        logger.warning("자동화 작업 %s 실패: %s", job.job_id, exc)
    finally:
        job.finished_at = datetime.now().isoformat(timespec="seconds")


@router.post("/weekly-draft", status_code=202)
def weekly_draft(body: WeeklyDraftRequest) -> JSONResponse:
    if body.outline is not None:
        body.outline = [s.strip() for s in body.outline if s.strip()]
        if any("|" in s for s in body.outline):
            raise HTTPException(status_code=422, detail="소제목에 '|' 문자는 쓸 수 없습니다.")
    sunday = _sunday(body.date)
    with _lock:
        running = [j for j in _jobs.values() if j.status in ("queued", "running")]
        if running:
            raise HTTPException(status_code=409, detail=f"이미 진행 중인 작업이 있습니다: {running[0].job_id}")
        job = Job(job_id=uuid.uuid4().hex[:10], request=body, sunday=sunday.isoformat(),
                  created_at=datetime.now().isoformat(timespec="seconds"))
        _jobs[job.job_id] = job
        for old in sorted(_jobs.values(), key=lambda j: j.created_at)[:-MAX_JOBS]:
            _jobs.pop(old.job_id, None)
    threading.Thread(target=_work, args=(job,), daemon=True, name=f"automation-{job.job_id}").start()
    return JSONResponse(status_code=202, content={"job_id": job.job_id, "sunday": job.sunday,
                                                  "status_url": f"/api/automation/jobs/{job.job_id}"})


@router.get("/jobs/{job_id}", response_model=Job)
def job_status(job_id: str) -> Job:
    job = _jobs.get(job_id)
    if job is None:
        raise HTTPException(status_code=404, detail="작업을 찾을 수 없습니다(서버가 재시작되면 기록이 사라집니다).")
    return job


@router.get("/jobs/{job_id}/preview")
def job_preview(job_id: str) -> FileResponse:
    job = job_status(job_id)
    if not job.preview or not Path(job.preview).is_file():
        raise HTTPException(status_code=404, detail="미리보기 이미지가 없습니다.")
    return FileResponse(job.preview, media_type="image/png")
