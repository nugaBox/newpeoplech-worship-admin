"""주일찬양예배 PPT 초안 만들기 (worship-praise-ppt 스킬이 호출).

    python scripts/build_praise_ppt.py --date 2026-11-29 --outline "소제목1|소제목2|..."
    python scripts/build_praise_ppt.py --no-outline          # 설교목차는 지난주 그대로(경고)
    python scripts/build_praise_ppt.py ... --skip-ads        # 낮예배 덱이 아직 이번 주 것이 아닐 때
    python scripts/build_praise_ppt.py ... --keep-draft      # 검증까지만 하고 작업 덱은 바꾸지 않음
    python scripts/build_praise_ppt.py ... --preview         # 슬라이드 이미지 모음(grid.png)도 만든다

흐름: 서버에서 그 날짜 목차(필드)를 읽는다 → 작업 덱(■ PPT/주일찬양예배-YYYY.pptx)을 읽기 전용으로 열어
바꾼 뒤 output 폴더에 저장 → zip으로 검증 → 통과하면 작업 덱을 덮어쓰고 복사본을
■ PPT/예배 PPT/주일찬양예배-YYYYMMDD.pptx로 남긴다. 덮어쓰기 전, 작업 덱에 든 지난주 내용의 복사본이
없으면 먼저 만든다.
"""

from __future__ import annotations

import argparse
import shutil
import sys
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "scripts"))

from upload_outline import _request, ensure_server, korean_date, this_sunday  # noqa: E402

from app.config import settings  # noqa: E402
from app.engines import praise_ppt as P  # noqa: E402
from app.engines.ppt_com import is_powerpoint_running  # noqa: E402
from app.path_settings import get_resolved_path  # noqa: E402


def fail(msg: str) -> None:
    raise SystemExit(f"[중단] {msg}")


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
    fail(f"'{want}' 목차가 없습니다. 먼저 목차를 올리세요(worship-outline-upload).")
    return {}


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
            pres.Slides(i).Export(str(out_dir / f"s{i:02d}.png"), "PNG", 640, 360)
    finally:
        release_powerpoint(session, pres)
        pythoncom.CoUninitialize()
    w, h, cols = 320, 180, 6
    files = sorted(out_dir.glob("s*.png"))
    sheet = Image.new("RGB", (w * cols, h * ((len(files) + cols - 1) // cols)), "white")
    draw = ImageDraw.Draw(sheet)
    for k, f in enumerate(files):
        x, y = (k % cols) * w, (k // cols) * h
        sheet.paste(Image.open(f).convert("RGB").resize((w, h)), (x, y))
        draw.rectangle([x, y, x + 24, y + 14], fill="black")
        draw.text((x + 3, y + 1), f.stem[1:], fill="yellow")
    grid = out_dir / "grid.png"
    sheet.save(grid)
    return grid


def main() -> None:
    ap = argparse.ArgumentParser(description="주일찬양예배 PPT 초안 만들기")
    ap.add_argument("--date", help="주일 날짜 YYYY-MM-DD (기본: 이번 주일)")
    g = ap.add_mutually_exclusive_group(required=True)
    g.add_argument("--outline", help="설교 소제목, | 로 구분")
    g.add_argument("--no-outline", action="store_true", help="설교목차 구역은 그대로 둔다")
    ap.add_argument("--skip-ads", action="store_true", help="광고 구역은 그대로 둔다")
    ap.add_argument("--base", help="바꿀 원본 덱 (기본: 작업 덱)")
    ap.add_argument("--keep-draft", action="store_true", help="검증까지만 하고 작업 덱·복사본은 만들지 않음")
    ap.add_argument("--preview", action="store_true", help="슬라이드 이미지 모음 만들기")
    args = ap.parse_args()

    sunday = date.fromisoformat(args.date) if args.date else this_sunday(date.today())
    want = korean_date(sunday)
    cfg = P.load_config()
    ppt_dir = settings.day_ppt_template_path.parent
    deck = ppt_dir / cfg["deck_name"].format(year=sunday.year)
    prev_year = ppt_dir / cfg["deck_name"].format(year=sunday.year - 1)
    base = Path(args.base) if args.base else (deck if deck.exists() else prev_year)
    day_deck = ppt_dir / cfg["day_deck_name"].format(year=sunday.year)
    archive_dir = ppt_dir / cfg["archive_dir"]
    for p, label in ((base, "원본 덱"), (day_deck, "낮예배 덱"), (archive_dir, "예배 PPT 폴더")):
        if not p.exists():
            fail(f"{label}이 없습니다: {p}")
    if (deck.parent / f"~${deck.name}").exists() and not args.keep_draft:
        fail(f"{deck.name}이 PowerPoint에 열려 있습니다. 닫고 다시 실행하세요.")
    if slideshow_running():
        fail("PowerPoint 슬라이드 쇼가 진행 중입니다. 예배가 끝난 뒤 실행하세요.")

    fields = outline_fields(want)
    outline = [s.strip() for s in args.outline.split("|") if s.strip()] if args.outline else None
    print(f"대상: {want} · {fields.get('F_호수', '?')}호 · 원본 {base.name}")

    draft = settings.ensure_output_dir() / f"주일찬양예배-{sunday:%Y%m%d}-초안.pptx"
    draft.unlink(missing_ok=True)
    inp = P.PraiseInputs(fields=fields, outline=outline, hymn_dir=settings.hymn_ppt_dir, day_deck=day_deck,
                         bible_csv=get_resolved_path("bible_nkrv_csv"), skip_ads=args.skip_ads)
    try:
        res = P.build_praise_ppt(base, draft, inp)
    except P.PraisePptError as exc:
        fail(str(exc))
    errs = P.verify_praise_ppt(draft, res, settings.hymn_ppt_dir)
    for w in res.warnings:
        print(f"  경고: {w}")
    if errs:
        print("검증 실패 — 작업 덱은 바꾸지 않았습니다:")
        for e in errs:
            print(f"  - {e}")
        print(f"초안: {draft}")
        raise SystemExit(1)
    slides, sections = P.read_deck(draft)
    print(f"검증 통과: {len(slides)}장")
    for name, idx in sections.items():
        print(f"  [{name}] {idx[0] if idx else '-'}~{idx[-1] if idx else '-'}")

    final = draft
    if not args.keep_draft:
        old = P.deck_date(deck, cfg) if deck.exists() else None
        if old and old != (sunday.year, sunday.month, sunday.day):
            prev_copy = archive_dir / cfg["archive_name"].format(yyyymmdd=f"{old[0]:04d}{old[1]:02d}{old[2]:02d}")
            if not prev_copy.exists():
                shutil.copy2(deck, prev_copy)
                print(f"지난 덱 복사본: {prev_copy.name}")
        shutil.copy2(draft, deck)
        copy = archive_dir / cfg["archive_name"].format(yyyymmdd=f"{sunday:%Y%m%d}")
        shutil.copy2(draft, copy)
        draft.unlink()
        final = deck
        print(f"저장: {deck}")
        print(f"복사본: {copy}")
    if args.preview:
        print(f"미리보기: {export_preview(final, settings.ensure_output_dir() / f'praise-preview-{sunday:%Y%m%d}')}")


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")  # type: ignore[attr-defined]
    sys.stderr.reconfigure(encoding="utf-8")  # type: ignore[attr-defined]
    main()
