"""외부 자동화 API — 맥·휴대폰의 Claude(jubo-finalize)가 주보 마무리 뒤 PPT 초안을 요청한다.

인증은 `AuthMiddleware`가 X-Worship-Api-Key 헤더로 한다(이 경로만). PowerPoint 작업은 몇 분 걸리고
COM이 서버를 멈추게 하면 안 되므로, 스크립트를 별도 프로세스로 띄우고 작업 상태를 조회하게 한다 (AGENTS §5).

    GET  /api/automation/preflight?date=YYYY-MM-DD → 원본 덱·폴더 경로 점검(ok, items)
    POST /api/automation/weekly-draft   → 202 {job_id}
    GET  /api/automation/jobs/{job_id}  → 상태·단계별 로그·결과(서비스별 results)
    GET  /api/automation/jobs/{job_id}/preview?service=day|praise → 슬라이드 이미지 모음(grid.png)

PPT는 `scripts/build_worship_ppt.py`가 낮 자리(주일낮/절기) → 찬양 자리(주일찬양/헌신) 순으로 만들고,
마지막 줄 `RESULT_JSON: {...}`을 읽어 서비스별 결과를 Job.results에 넣는다.
"""

from __future__ import annotations

import json
import logging
import os
import re
import subprocess
import sys
import threading
import uuid
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any, Literal

from fastapi import APIRouter, HTTPException
from fastapi.responses import FileResponse, JSONResponse
from pydantic import BaseModel, ConfigDict, Field

from app.config import settings
from app.routers.outlines import KoreanValidationRoute

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/api/automation", tags=["automation"],
                   route_class=KoreanValidationRoute)  # 422도 한국어로

ROOT = Path(__file__).resolve().parent.parent.parent
STEP_TIMEOUT = 15 * 60
MAX_JOBS = 20

Service = Literal["day", "praise"]


class WeeklyDraftRequest(BaseModel):
    date: str | None = Field(None, description="주일 YYYY-MM-DD. 없으면 이번 주일(오늘이 주일이면 오늘)")
    services: list[Service] = Field(["day", "praise"], description="만들 예배 자리. 낮(day)을 먼저 만든다")
    outline_day: list[str] | None = Field(None, description="낮 자리 설교 소제목. 없으면 설교목차는 지난번 그대로")
    outline_praise: list[str] | None = Field(None, description="찬양 자리 설교 소제목. 없으면 지난번 그대로")
    outline: list[str] | None = Field(None, description="outline_praise의 옛 이름(호환용)")
    references_day: list[str] | None = Field(
        None, description="낮 자리 참조 구절(예: '고린도후서 12장 9절', 원고 인용만 보이려면 '출애굽기 4장 10절 :: …오 주여…'). 없으면 참조 구역은 지난번 그대로")
    references_praise: list[str] | None = Field(None, description="찬양 자리 참조 구절. 없으면 지난번 그대로")
    upload_outline: bool = Field(True, description="주보_메일머지필드.xlsx를 목차로 먼저 올린다")
    ads: Literal["auto", "skip", "require"] = Field(
        "skip", description="skip(기본): 찬양 자리 광고는 그대로 둔다 — 낮예배 광고는 사람이 만들므로, 손본 뒤 "
                            "services=['praise'], ads='require'로 다시 맞춘다. require: 낮예배 덱 광고를 가져온다. "
                            "auto: 낮 덱을 같이 만들거나 낮예배 덱이 이번 주 것이면 가져온다")
    dry_run: bool = Field(False, description="시험 실행: 초안·검증·미리보기까지만 하고 덱·복사본은 바꾸지 않는다")


class StepLog(BaseModel):
    name: str
    command: str
    returncode: int | None = None
    output: str = ""


class ServiceResult(BaseModel):
    kind: str | None = None  # sunday_day | feast_day | sunday_praise | devotion
    model_config = ConfigDict(populate_by_name=True)

    deck: str | None = None
    copy_path: str | None = Field(None, alias="copy")  # 옛 호환 — 이제 이번 주 복사본은 만들지 않아 늘 null
    archived: list[str] = []  # 이번 실행 전에 보관한 지난주 덱(그 주 설교 영상 폴더/<이름>-YYYYMMDD.pptx)
    outline_file: str | None = None
    obs_text: str | None = None
    title_image: str | None = None  # 만든 설교 영상 타이틀 JPG(낮 예배)  # 쓴 OBS 자막 글자 폴더(06 방송\OBS\오전|오후)  # 바꾼 방송용 설교목차 PPT(06 방송\설교목차)
    draft: str | None = None
    preview: str | None = None
    warnings: list[str] = []
    errors: list[str] = []
    ok: bool = False
    error: str | None = None


class Job(BaseModel):
    job_id: str
    status: Literal["queued", "running", "done", "failed"] = "queued"
    request: WeeklyDraftRequest
    sunday: str
    created_at: str
    finished_at: str | None = None
    steps: list[StepLog] = []
    notes: list[str] = []
    results: dict[str, ServiceResult] = {}
    obs_scenes: str | None = None  # 만든 그 주 OBS 장면 모음 JSON(설교 영상 주차 폴더/OBS)
    deck: str | None = None  # 아래 셋은 찬양 자리 결과(옛 호환)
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
    except subprocess.TimeoutExpired as exc:
        step.returncode = -1
        step.output = _timeout_output(exc, STEP_TIMEOUT)
    return step.returncode == 0


def _as_text(value: str | bytes | None) -> str:
    if value is None:
        return ""
    return value.decode("utf-8", "replace") if isinstance(value, bytes) else value


def _timeout_output(exc: subprocess.TimeoutExpired, timeout: int) -> str:
    """시간 초과 때 그때까지 나온 출력 + 안내. (Windows에서는 output이 bytes로 올 수 있다)"""
    got = (_as_text(exc.output) + _as_text(exc.stderr)).strip()
    tail = (f"{timeout // 60}분 안에 끝나지 않아 중단했습니다. PowerPoint가 백그라운드에 남아 있을 수 있으니 "
            "작업 관리자에서 POWERPNT.EXE를 확인하고, 초안·작업 덱이 열려 있으면 닫은 뒤 다시 요청하세요.")
    return f"{got}\n{tail}" if got else tail


def _apply_build_output(job: Job, step: StepLog, ok: bool) -> None:
    """PPT 스크립트 출력의 `RESULT_JSON:` 줄을 job.results로 옮긴다. 결과 요약을 못 읽어도 작업 성패는
    종료 코드로만 정한다(덱은 이미 저장됐을 수 있다) — 못 읽은 사정은 notes에 남긴다. 실패면 RuntimeError."""
    m = re.search(r"^RESULT_JSON: (.+)$", step.output, re.M)
    if m:
        try:
            data: dict[str, Any] = json.loads(m.group(1))
            job.results = {k: ServiceResult(**v) for k, v in (data.get("services") or {}).items()}
            job.obs_scenes = data.get("obs_scenes")
        except Exception as exc:  # JSON이 깨졌거나 결과 모델과 맞지 않음
            job.results = {}
            job.notes.append(f"결과 요약을 읽지 못했습니다: {type(exc).__name__}: {exc}. "
                             "단계 로그(steps)의 출력을 확인하세요.")
    elif ok:
        job.notes.append("결과 요약(RESULT_JSON)이 출력에 없습니다. 스크립트는 정상 종료했으니 "
                         "단계 로그(steps)의 출력으로 저장 여부를 확인하세요.")
    praise = job.results.get("praise")
    if praise:
        job.deck, job.copy_path, job.preview = praise.deck or praise.draft, praise.copy_path, praise.preview
    if not ok:
        failed = [f"{k}: {r.error}" for k, r in job.results.items() if not r.ok]
        if not failed and step.returncode == -1:
            failed = ["시간 초과"]
        raise RuntimeError("예배 PPT 초안 실패" + (f" — {'; '.join(failed)}" if failed else ""))


def _ads_flag(job: Job, sunday: date) -> list[str]:
    mode = job.request.ads
    if mode == "skip":
        job.notes.append("찬양 자리 광고는 지난번 그대로 두었습니다. 낮예배 광고를 손본 뒤 "
                         "services=['praise'], ads='require'로 다시 요청하면 맞춰집니다.")
        return ["--skip-ads"]
    if mode == "require" or "day" in job.request.services:
        return []  # 낮 덱을 같은 실행에서 먼저 만들면 그 덱의 광고를 쓴다
    from app.engines import worship_ppt as W

    try:
        day, _ = W.weekly_deck_path("sunday_day", sunday.year)
    except W.WorshipPptError:
        return ["--skip-ads"]  # 덱 선택 오류는 PPT 단계에서 그대로 보고된다
    got = W.deck_date(day) if day.exists() else None
    if got == (sunday.year, sunday.month, sunday.day):
        return []
    job.notes.append(f"낮예배 덱이 아직 이번 주 것이 아니라(덱 날짜 {got}) 광고는 지난주 그대로 두었습니다. "
                     "낮예배 PPT를 만든 뒤 찬양예배 PPT를 다시 만들면 광고가 채워집니다.")
    return ["--skip-ads"]


def _build_args(job: Job, sunday: date) -> list[str]:
    req = job.request
    args = ["scripts/build_worship_ppt.py", "--date", job.sunday, "--preview", "--services", ",".join(req.services)]
    for svc in req.services:
        outline = req.outline_day if svc == "day" else req.outline_praise
        refs = req.references_day if svc == "day" else req.references_praise
        if outline:
            args += [f"--outline-{svc}", "|".join(outline)]
        else:
            job.notes.append(f"{svc}: 설교 소제목이 없어 설교목차는 지난번 그대로 두었습니다.")
        if refs is not None:
            args += [f"--refs-{svc}", ";".join(refs)]
    if "praise" in req.services:
        args += _ads_flag(job, sunday)
    if req.dry_run:
        args.append("--keep-draft")
        job.notes.append("시험 실행: 덱·복사본은 바꾸지 않았습니다(초안만 app/data/output).")
    return args


def _work(job: Job) -> None:
    job.status = "running"
    sunday = date.fromisoformat(job.sunday)
    try:
        if job.request.upload_outline and not _run(
                job, "목차 올리기", ["scripts/upload_outline.py", "--date", job.sunday]):
            raise RuntimeError("목차 올리기 실패")
        ok = _run(job, "예배 PPT 초안", _build_args(job, sunday))
        _apply_build_output(job, job.steps[-1], ok)
        job.status = "done"
    except Exception as exc:  # 실패해도 서버는 계속 돈다
        job.status = "failed"
        job.error = str(exc)
        logger.warning("자동화 작업 %s 실패: %s", job.job_id, exc)
    finally:
        job.finished_at = datetime.now().isoformat(timespec="seconds")


@router.post("/weekly-draft", status_code=202)
def weekly_draft(body: WeeklyDraftRequest) -> JSONResponse:
    if body.outline_praise is None and body.outline is not None:
        body.outline_praise = body.outline  # 옛 이름
    body.outline = None
    if not body.services:
        raise HTTPException(status_code=422, detail="services에 day 또는 praise를 하나 이상 넣으세요.")
    body.services = [s for s in ("day", "praise") if s in body.services]  # type: ignore[misc]  # 낮 먼저
    for name, sep in (("outline_day", "|"), ("outline_praise", "|"),
                      ("references_day", ";"), ("references_praise", ";")):
        items = getattr(body, name)
        if items is None:
            continue
        items = [s.strip() for s in items if s.strip()]
        if any(sep in s for s in items):
            raise HTTPException(status_code=422, detail=f"{name} 항목에 '{sep}' 문자는 쓸 수 없습니다.")
        setattr(body, name, items)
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


class PreflightItem(BaseModel):
    name: str
    path: str
    ok: bool
    note: str | None = None


class PreflightResult(BaseModel):
    sunday: str
    ok: bool
    items: list[PreflightItem]


def _preflight_items(sunday: date) -> list[PreflightItem]:
    """weekly-draft 전에 쓸 경로가 다 있는지 본다(폴더를 옮기면 매주 여기서 먼저 잡히게)."""
    from app.engines import sermon_title as ST
    from app.engines import worship_ppt as W
    from app.path_settings import PATH_DEFINITIONS, get_resolved_path

    items: list[PreflightItem] = []

    def add(name: str, path: Path | str | None, ok: bool | None = None, note: str | None = None) -> None:
        p = str(path or "")
        items.append(PreflightItem(name=name, path=p, ok=bool(p) and Path(p).exists() if ok is None else ok,
                                   note=note))

    for kind in ("sunday_day", "sunday_praise"):
        label = W.load_config(kind)["name"]
        try:
            deck, moved = W.weekly_deck_path(kind, sunday.year)
            if not deck.exists():  # 새해 첫 주면 지난해 덱이 원본이다
                prev, moved = W.weekly_deck_path(kind, sunday.year - 1)
                if prev.exists():
                    deck, moved = prev, (moved or f"{sunday.year}년 덱이 없어 {prev.name}을 바탕으로 만듭니다.")
            add(f"원본 덱 {label}", deck, note=moved)
        except W.WorshipPptError as exc:
            add(f"원본 덱 {label}", "", ok=False, note=str(exc))
    for kind in ("feast_day", "devotion"):
        cfg = W.load_config(kind)
        add(f"{cfg['name']} 덱 폴더", W.worship_ppt_dir() / cfg["folder"])
    for key in ("bulletin_edit_dir", "hymn_ppt_dir", "responsive_ppt_dir", "bible_nkrv_csv"):
        add(PATH_DEFINITIONS[key]["label"], get_resolved_path(key))
    edit = get_resolved_path("bulletin_edit_dir")
    add("주보 메일머지 xlsx", Path(edit) / "주보_메일머지필드.xlsx" if edit else None)
    add("설교 영상 폴더(SERMON_VIDEO_ROOT)", settings.sermon_video_root)
    add("설교 원고 폴더", settings.sermon_source_dir,
        ok=Path(settings.sermon_source_dir).exists() or Path(settings.sermon_source_fallback_dir or "").exists())
    if (settings.sermon_title_psd or "").strip():
        try:
            add("설교 타이틀 PSD", ST.find_template(settings.sermon_title_psd, sunday.year))
        except ST.SermonTitleError as exc:
            add("설교 타이틀 PSD", settings.sermon_title_psd, ok=False, note=str(exc))
    for name, folder in (("방송 설교목차 폴더", settings.broadcast_outline_dir), ("OBS 자막 폴더", settings.obs_text_dir)):
        if (folder or "").strip():
            add(name, folder)
    return items


@router.get("/preflight", response_model=PreflightResult)
def preflight(date: str | None = None) -> PreflightResult:
    """weekly-draft·설교 원고 단계가 쓸 경로 점검. ok=false 항목이 있으면 path·note를 그대로 보고한다."""
    sunday = _sunday(date)
    items = _preflight_items(sunday)
    return PreflightResult(sunday=sunday.isoformat(), ok=all(i.ok for i in items), items=items)


@router.get("/jobs/{job_id}", response_model=Job)
def job_status(job_id: str) -> Job:
    job = _jobs.get(job_id)
    if job is None:
        raise HTTPException(status_code=404, detail="작업을 찾을 수 없습니다(서버가 재시작되면 기록이 사라집니다).")
    return job


@router.get("/jobs/{job_id}/preview")
def job_preview(job_id: str, service: Service = "praise") -> FileResponse:
    job = job_status(job_id)
    r = job.results.get(service)
    path = r.preview if r else (job.preview if service == "praise" else None)
    if not path or not Path(path).is_file():
        raise HTTPException(status_code=404, detail=f"{service} 미리보기 이미지가 없습니다.")
    return FileResponse(path, media_type="image/png")
