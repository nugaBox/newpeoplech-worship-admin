"""예배 PPT 초안 만들기 — 낮 자리(주일낮예배/절기예배)와 찬양 자리(주일찬양예배/헌신예배).

    python scripts/build_worship_ppt.py --date 2026-11-29 --outline-day "소제목1|소제목2" --outline-praise "…"
    python scripts/build_worship_ppt.py --services praise --refs-praise "고린도후서 12장 9절;예레미야 1장 6~7절"
    python scripts/build_worship_ppt.py ... --skip-ads        # 찬양 자리 광고는 지난주 그대로
    python scripts/build_worship_ppt.py ... --keep-draft      # 검증까지만, 작업 덱·복사본은 바꾸지 않음
    python scripts/build_worship_ppt.py ... --preview         # 서비스마다 슬라이드 이미지 모음(grid.png)
    python scripts/build_worship_ppt.py ... --base-day X.pptx # 시험용 원본(작업 덱 대신)

흐름(서비스마다, 낮 먼저): 서버에서 그 날짜 목차(필드)를 읽는다 → 덱 종류를 고른다(R_A_예배명·R_B_예배명) →
안전 검사(슬라이드 쇼 중이면 전체 중단, 대상 덱이 열려 있으면 그 서비스 중단) → 원본을 읽기 전용으로 열어 바꾼 뒤
output 폴더에 초안 저장 → zip으로 검증 → 통과하면 저장·복사본.
- 주일낮/주일찬양: ■ PPT 작업 덱을 덮어쓰고 `예배 PPT/<이름>-YYYYMMDD.pptx` 복사본(지난주 복사본이 없으면 먼저 만든다).
- 절기/헌신: 그 덱 파일을 제자리에서 덮어쓰고 같은 폴더에 `<연도 뺀 이름>-YYYYMMDD.pptx` 복사본.
마지막 줄에 `RESULT_JSON: {...}`(서비스별 kind, deck, copy, preview, warnings, ok)를 출력한다.
"""

from __future__ import annotations

import argparse
import json
import logging
import shutil
import sys
from datetime import date
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "scripts"))

from upload_outline import _request, ensure_server, korean_date, this_sunday  # noqa: E402

from app.config import settings  # noqa: E402
from app.engines import worship_ppt as W  # noqa: E402
from app.engines.ppt_com import is_powerpoint_running  # noqa: E402
from app.path_settings import get_resolved_path  # noqa: E402

SERVICES = ("day", "praise")
LABEL = {"day": "낮 자리", "praise": "찬양 자리"}


class Abort(RuntimeError):
    """이 서비스만 중단."""


def slideshow_running() -> bool:
    if not is_powerpoint_running():
        return False
    try:
        import win32com.client as win32
        return win32.GetActiveObject("PowerPoint.Application").SlideShowWindows.Count > 0
    except Exception:
        return False


def outline_fields(want: str) -> dict[str, str]:
    ensure_server()
    for o in _request("GET", "/api/outlines")["outlines"]:
        if o.get("date") == want:
            return o["fields"]
    raise SystemExit(f"[중단] '{want}' 목차가 없습니다. 먼저 목차를 올리세요(worship-outline-upload).")


def export_preview(deck: Path, out_dir: Path) -> Path:
    import pythoncom
    from PIL import Image, ImageDraw

    from app.engines.ppt_com import acquire_powerpoint, release_powerpoint

    out_dir.mkdir(parents=True, exist_ok=True)
    for old in out_dir.glob("s*.png"):
        old.unlink()
    pythoncom.CoInitialize()
    session = pres = None
    try:
        session = acquire_powerpoint()
        pres = session.app.Presentations.Open(str(deck), True, False, False)
        count = pres.Slides.Count
        for i in range(1, count + 1):
            pres.Slides(i).Export(str(out_dir / f"s{i:03d}.png"), "PNG", 640, 360)
    finally:
        release_powerpoint(session, pres)
        pythoncom.CoUninitialize()
    w, h, cols = 320, 180, 8
    files = sorted(out_dir.glob("s*.png"))
    hidden = {i + 1 for i, s in enumerate(W.read_deck(deck)[0]) if s.hidden}
    sheet = Image.new("RGB", (w * cols, h * ((len(files) + cols - 1) // cols)), "white")
    draw = ImageDraw.Draw(sheet)
    for k, f in enumerate(files):
        x, y = (k % cols) * w, (k // cols) * h
        sheet.paste(Image.open(f).convert("RGB").resize((w, h)), (x, y))
        n = int(f.stem[1:])
        draw.rectangle([x, y, x + 34, y + 14], fill="red" if n in hidden else "black")
        draw.text((x + 3, y + 1), f"{n}{'H' if n in hidden else ''}", fill="yellow")
    grid = out_dir / "grid.png"
    sheet.save(grid)
    return grid


def _split(value: str | None, sep: str) -> list[str] | None:
    if value is None:
        return None
    return [s.strip() for s in value.split(sep) if s.strip()]


def run_service(svc: str, plan: W.ServicePlan, args: argparse.Namespace, fields: dict[str, str],
                sunday: date, day_output: Path | None, r: dict[str, Any]) -> Path:
    base_arg = getattr(args, f"base_{svc}")
    base = Path(base_arg) if base_arg else plan.base
    if not base.exists():
        raise Abort(f"원본 덱이 없습니다: {base}")
    if not args.keep_draft:
        if not plan.copy.parent.is_dir():
            raise Abort(f"복사본 폴더가 없습니다: {plan.copy.parent}")
        if (plan.deck.parent / f"~${plan.deck.name}").exists():
            raise Abort(f"{plan.deck.name}이 PowerPoint에 열려 있습니다. 닫고 다시 실행하세요.")

    inp = W.DeckInputs(
        fields=fields,
        outline=_split(getattr(args, f"outline_{svc}"), "|"),
        references=_split(getattr(args, f"refs_{svc}"), ";"),
        hymn_dir=settings.hymn_ppt_dir, responsive_dir=settings.responsive_ppt_dir,
        bible_csv=get_resolved_path("bible_nkrv_csv"), skip_ads=args.skip_ads)
    if svc == "praise":
        if day_output is not None:  # 같은 실행에서 만든 낮 덱 — 이번 주 것이 확실하다
            inp.ads_deck, inp.ads_check_date = day_output, False
        else:
            inp.ads_deck = W.worship_ppt_dir() / W.load_config("sunday_day")["deck_name"].format(year=sunday.year)
    print(f"[{LABEL[svc]}] {plan.kind} · 원본 {base}")
    for w in plan.warnings:  # 덱 선택 안내(절기·헌신 덱, 못 찾아 주일 덱으로 등) — r["warnings"]에는 이미 있다
        print(f"  안내: {w}")

    draft = settings.ensure_output_dir() / f"{plan.name}-{sunday:%Y%m%d}-초안.pptx"
    draft.unlink(missing_ok=True)
    res = W.DeckResult()
    try:
        W.build_deck(plan.kind, base, draft, inp, res)
    finally:  # 중간에 실패해도 그때까지의 경고는 결과와 콘솔에 남긴다
        r["warnings"] += res.warnings
        for w in res.warnings:
            print(f"  경고: {w}")
    errs = W.verify_deck(draft, res)
    if errs:
        r["errors"] = errs
        r["draft"] = str(draft)
        raise Abort("검증 실패 — 덱은 바꾸지 않았습니다: " + " / ".join(errs))
    slides, sections = W.read_deck(draft)
    print(f"  검증 통과: {len(slides)}장")
    for name, idx in sections.items():
        if idx:
            print(f"    [{name}] {idx[0]}~{idx[-1]}")

    final = draft
    if args.keep_draft:
        r["draft"] = str(draft)
    else:
        if not plan.in_place and plan.deck.exists():
            old = W.deck_date(plan.deck)
            if old and old != (sunday.year, sunday.month, sunday.day):
                cfg = W.load_config(plan.kind)
                prev = plan.copy.parent / cfg["archive_name"].format(yyyymmdd=f"{old[0]:04d}{old[1]:02d}{old[2]:02d}")
                if not prev.exists():
                    shutil.copy2(plan.deck, prev)
                    print(f"  지난 덱 복사본: {prev}")
        shutil.copy2(draft, plan.deck)
        shutil.copy2(draft, plan.copy)
        draft.unlink()
        final = plan.deck
        r["deck"], r["copy"] = str(plan.deck), str(plan.copy)
        print(f"  저장: {plan.deck}")
        print(f"  복사본: {plan.copy}")
    if args.preview:
        r["preview"] = str(export_preview(final, settings.ensure_output_dir() / f"{svc}-preview-{sunday:%Y%m%d}"))
        print(f"  미리보기: {r['preview']}")
    return final


class _QuietQuitWait(logging.Filter):
    """ppt_com의 'PowerPoint 프로세스 종료 대기 시간 초과'는 이 스크립트에서는 숨긴다.
    COM 참조를 쥔 채 종료를 기다려 매번 시간이 넘지만, 스크립트 프로세스가 끝나면 PowerPoint도 닫힌다."""

    def filter(self, record: logging.LogRecord) -> bool:
        return "종료 대기 시간 초과" not in record.getMessage()


def main() -> None:
    logging.getLogger("app.engines.ppt_com").addFilter(_QuietQuitWait())
    ap = argparse.ArgumentParser(description="예배 PPT 초안 만들기(낮·찬양 자리)")
    ap.add_argument("--date", help="주일 날짜 YYYY-MM-DD (기본: 이번 주일)")
    ap.add_argument("--services", default="day,praise", help="day,praise 중 만들 것 (기본: 둘 다, 낮 먼저)")
    for svc in SERVICES:
        ap.add_argument(f"--outline-{svc}", help="설교 소제목, | 로 구분 (없으면 설교목차는 지난번 그대로)")
        ap.add_argument(f"--refs-{svc}", help="참조 구절, ; 로 구분. '구절 :: 보일 글'이면 절 전체 대신 그 글(원고 인용 부분). 없으면 참조 구역은 지난번 그대로")
        ap.add_argument(f"--base-{svc}", help="바꿀 원본 덱 (시험용, 기본: 고른 덱)")
    ap.add_argument("--skip-ads", action="store_true", help="찬양 자리 광고 구역은 그대로 둔다")
    ap.add_argument("--keep-draft", action="store_true", help="검증까지만 하고 덱·복사본은 바꾸지 않음")
    ap.add_argument("--preview", action="store_true", help="서비스마다 슬라이드 이미지 모음 만들기")
    ap.add_argument("--set", action="append", default=[], metavar="필드=값",
                    help="목차 필드 값을 이번 실행에서만 바꾼다(시험용, 예: R_B_예배명=청장년회 헌신예배)")
    args = ap.parse_args()

    services = [s.strip() for s in args.services.split(",") if s.strip()]
    bad = [s for s in services if s not in SERVICES]
    if bad or not services:
        raise SystemExit(f"[중단] --services는 day,praise 중에서 고르세요: {args.services}")
    services = [s for s in SERVICES if s in services]  # 낮 먼저

    sunday = date.fromisoformat(args.date) if args.date else this_sunday(date.today())
    want = korean_date(sunday)
    fields = dict(outline_fields(want))
    for kv in args.set:
        k, _, v = kv.partition("=")
        fields[k.strip()] = v.strip()
    print(f"대상: {want} · {fields.get('F_호수', '?')}호")
    plans = W.resolve_services(fields, sunday)

    results: dict[str, dict[str, Any]] = {}
    day_output: Path | None = None
    stop: str | None = None
    for svc in services:
        plan = plans[svc]
        r: dict[str, Any] = {"kind": plan.kind, "deck": None, "copy": None, "draft": None, "preview": None,
                             "warnings": list(plan.warnings), "ok": False, "error": None}
        results[svc] = r
        if stop is None and slideshow_running():
            stop = "PowerPoint 슬라이드 쇼가 진행 중입니다. 예배가 끝난 뒤 실행하세요."
        if stop:
            r["error"] = stop
            print(f"[{LABEL[svc]}] 중단: {stop}")
            continue
        try:
            final = run_service(svc, plan, args, fields, sunday, day_output, r)
            if svc == "day":
                day_output = final
            r["ok"] = True
        except (Abort, W.WorshipPptError) as exc:
            r["error"] = str(exc)
            print(f"[{LABEL[svc]}] 중단: {exc}")
        except Exception as exc:  # 한 서비스가 실패해도 다음 서비스는 해 본다
            r["error"] = f"{type(exc).__name__}: {exc}"
            print(f"[{LABEL[svc]}] 오류: {r['error']}")

    print("RESULT_JSON: " + json.dumps({"date": sunday.isoformat(), "services": results}, ensure_ascii=False))
    if not all(r["ok"] for r in results.values()):
        raise SystemExit(1)


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")  # type: ignore[attr-defined]
    sys.stderr.reconfigure(encoding="utf-8")  # type: ignore[attr-defined]
    main()
