"""주보 자동화 명령줄 도구.

    python -m jubo.cli <명령> ...

명령
  prev      지난주 주보(hwpx/pdf)에서 값 복원 + 이번주 제안값
  validate  필드 JSON 검증
  xlsx      필드 JSON → 주보_메일머지필드.xlsx
  xlsx-read 주보_메일머지필드.xlsx → 필드 JSON
  build     템플릿 + 필드 JSON + 그림 → 완성 hwpx
  check     hwpx 안의 플레이스홀더/본문 확인
  png       주보 PDF → 120dpi PNG 2장
  publish   홈페이지 게시 폼에 넣을 값 출력
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

from . import fields as F
from . import hwpx_merge, pdf_tools, prev_bulletin, xlsx_io


def _load_values(path: str) -> dict[str, str]:
    """필드값을 json / xlsx / hwpx / pdf 어느 쪽에서든 읽는다."""
    p = Path(path)
    ext = p.suffix.lower()
    if ext == ".xlsx":
        return xlsx_io.read(p)
    if ext == ".hwpx":
        return prev_bulletin.from_hwpx(p)
    if ext == ".pdf":
        return F.normalize(prev_bulletin.from_pdf(p))
    return F.load(p)


def _dump(values: dict[str, str]) -> str:
    return json.dumps(values, ensure_ascii=False, indent=2)


def cmd_prev(args) -> int:
    src = Path(args.source)
    if src.suffix.lower() == ".hwpx":
        vals = prev_bulletin.from_hwpx(src)
    else:
        vals = F.normalize(prev_bulletin.from_pdf(src))
    filled = {k: v for k, v in vals.items() if v}
    print(f"# 지난주 값 {len(filled)}개 복원 — {src.name}", file=sys.stderr)
    blanks = [k for k, v in vals.items() if not v and F.BY_NAME[k].required]
    if blanks:
        print(f"# 비어 있는 필수 필드(한글이 누름틀을 지운 경우 포함): "
              f"{', '.join(blanks)}", file=sys.stderr)
    if args.suggest:
        vals = {**vals, **prev_bulletin.next_issue(vals)}
        print("# 이번주 제안값(주차/호수/성경문제호수 +1, 기도자 승계) 반영", file=sys.stderr)
    if args.out:
        F.save(args.out, vals, meta={"from": str(src)})
        print(f"저장: {args.out}", file=sys.stderr)
    else:
        print(_dump(vals))
    return 0


def cmd_validate(args) -> int:
    vals = _load_values(args.fields)
    prev = _load_values(args.prev) if args.prev else None
    issues = F.validate(vals, prev=prev, birthday=args.birthday)
    print(F.report(issues))
    return 1 if F.has_errors(issues) else 0


def cmd_xlsx(args) -> int:
    vals = F.load(args.fields)
    out = xlsx_io.write(args.out, vals)
    print(f"저장: {out}")
    return 0


def cmd_xlsx_read(args) -> int:
    print(_dump(xlsx_io.read(args.xlsx)))
    return 0


def cmd_build(args) -> int:
    vals = _load_values(args.fields)
    issues = F.validate(vals, birthday=args.birthday)
    if F.has_errors(issues) and not args.force:
        print(F.report(issues))
        print("\n오류가 있어 중단했습니다. 그래도 만들려면 --force", file=sys.stderr)
        return 1
    if issues:
        print(F.report(issues), file=sys.stderr)
        print("", file=sys.stderr)
    rep = hwpx_merge.merge(args.template, args.out, vals,
                           image_path=args.image)
    print(rep.summary())
    return 0 if rep.ok else 1


def cmd_check(args) -> int:
    ph = hwpx_merge.placeholders(args.hwpx)
    print(f"플레이스홀더 {len(ph)}개")
    for name in ph:
        mark = "" if name in F.BY_NAME else "  ← 정의에 없는 필드"
        print(f"  {{{{{name}}}}}{mark}")
    known = {f.name for f in F.FIELDS if f.in_template}
    missing = sorted(known - set(ph))
    if missing and ph:
        print(f"\n정의에는 있으나 이 템플릿에 없는 필드: {', '.join(missing)}")
    if args.text:
        print("\n--- 본문 ---")
        print(hwpx_merge.extract_text(args.hwpx))
    return 0


def cmd_png(args) -> int:
    ok, n = pdf_tools.check_pages(args.pdf, args.pages)
    if not ok:
        print(f"! PDF가 {n}쪽입니다 (기대: {args.pages}쪽)", file=sys.stderr)
    made = pdf_tools.to_png(args.pdf, args.out_dir, dpi=args.dpi)
    for p in made:
        print(f"저장: {p}")
    return 0


_DATE_RE = re.compile(r"(\d{4})년\s*(\d{1,2})월\s*(\d{1,2})일")


def cmd_publish(args) -> int:
    vals = _load_values(args.fields)
    m = _DATE_RE.search(vals.get("F_날짜", ""))
    if not m:
        print("F_날짜를 읽을 수 없습니다", file=sys.stderr)
        return 1
    y, mo, d = (int(x) for x in m.groups())
    iso = f"{y:04d}-{mo:02d}-{d:02d}"
    compact = f"{y:04d}{mo:02d}{d:02d}"
    no = vals.get("F_호수", "").strip()
    stem = f"{compact}-{no}"
    print(f"""홈페이지 게시 폼 입력값
  분류(연도)   {y}
  제목         {y}년 {mo}월 {d}일 주보
  작성자       관리자
  게시 일시    (비워둠)
  발행일자     {iso}
  발행번호     {no}호
  분류         주보

첨부 파일 (순서 중요)
  1  {stem}.pdf      본문삽입 OFF
  2  {stem}_1.png    본문삽입 ON
  3  {stem}_2.png    본문삽입 ON

확인 페이지
  https://www.newpeoplech.com/boardList.do?boardId=WEEKLY&pageId=www24""")
    return 0


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="jubo", description=__doc__,
                                formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="cmd", required=True)

    s = sub.add_parser("prev", help="지난주 주보에서 값 복원")
    s.add_argument("source")
    s.add_argument("--suggest", action="store_true", help="주차/호수 +1 등 제안값 반영")
    s.add_argument("--out")
    s.set_defaults(func=cmd_prev)

    s = sub.add_parser("validate", help="필드 검증")
    s.add_argument("fields")
    s.add_argument("--prev")
    s.add_argument("--birthday", action="store_true")
    s.set_defaults(func=cmd_validate)

    s = sub.add_parser("xlsx", help="필드 JSON → xlsx")
    s.add_argument("fields")
    s.add_argument("out")
    s.set_defaults(func=cmd_xlsx)

    s = sub.add_parser("xlsx-read", help="xlsx → 필드 JSON")
    s.add_argument("xlsx")
    s.set_defaults(func=cmd_xlsx_read)

    s = sub.add_parser("build", help="완성 hwpx 생성")
    s.add_argument("fields")
    s.add_argument("--template", required=True)
    s.add_argument("--out", required=True)
    s.add_argument("--image")
    s.add_argument("--birthday", action="store_true")
    s.add_argument("--force", action="store_true")
    s.set_defaults(func=cmd_build)

    s = sub.add_parser("check", help="hwpx 확인")
    s.add_argument("hwpx")
    s.add_argument("--text", action="store_true")
    s.set_defaults(func=cmd_check)

    s = sub.add_parser("png", help="PDF → PNG")
    s.add_argument("pdf")
    s.add_argument("--out-dir")
    s.add_argument("--dpi", type=int, default=pdf_tools.DEFAULT_DPI)
    s.add_argument("--pages", type=int, default=2)
    s.set_defaults(func=cmd_png)

    s = sub.add_parser("publish", help="홈페이지 게시 폼 값")
    s.add_argument("fields")
    s.set_defaults(func=cmd_publish)

    args = p.parse_args(argv)
    try:
        return args.func(args)
    except BrokenPipeError:  # `| head` 등으로 잘렸을 때
        return 0


if __name__ == "__main__":
    raise SystemExit(main())
