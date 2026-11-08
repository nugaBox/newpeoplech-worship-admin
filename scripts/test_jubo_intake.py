"""jubo 엔진 · 목차 불러오기 오프라인 테스트 (한글/PowerPoint 불필요, COM 사용 안 함).

    .venv/Scripts/python.exe scripts/test_jubo_intake.py
    .venv/Scripts/python.exe scripts/test_jubo_intake.py --template ... --issues-root ...

실제 데이터(churchCloud)는 읽기만 한다. 생성물은 모두 임시 폴더에 쓴다.
경로를 주지 않으면 설정의 hwp_template 위치에서 유도한다.
"""

from __future__ import annotations

import argparse
import sys
import tempfile
from collections import Counter
from datetime import date, datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from app.engines import bulletin_intake as BI  # noqa: E402
from app.engines.jubo import fields as F  # noqa: E402
from app.engines.jubo import hwpx_merge, prev_bulletin, xlsx_io  # noqa: E402

results: list[tuple[str, bool, str]] = []


def check(name: str, ok: bool, detail: str = "") -> bool:
    results.append((name, ok, detail))
    print(f"  {'PASS' if ok else 'FAIL'}  {name}" + (f" — {detail}" if detail else ""))
    return ok


def default_paths() -> dict[str, Path]:
    from app.path_settings import get_resolved_path

    template = get_resolved_path("hwp_template")
    edit_dir = template.parent
    issues_root = edit_dir.parent
    return {
        "template": template,
        "issues_root": issues_root,
        "xlsx": edit_dir / "주보_메일머지필드.xlsx",
        "meditation_dir": issues_root.parent / "1분 묵상" / "콰이어트툰",
    }


# ──────────────────────────────────────────────────────────────

def test_fields_vs_template(template: Path) -> None:
    print("\n[1] 필드 정의 ↔ 템플릿 플레이스홀더")
    ph = set(hwpx_merge.placeholders(template))
    in_tpl = {f.name for f in F.FIELDS if f.in_template}
    check("정의 65개", len(F.FIELDS) == 65, f"{len(F.FIELDS)}개")
    check("템플릿에 정의 밖 플레이스홀더 없음", not (ph - set(F.FIELD_NAMES)), ", ".join(sorted(ph - set(F.FIELD_NAMES))))
    check("in_template 필드가 모두 템플릿에 있음", not (in_tpl - ph), ", ".join(sorted(in_tpl - ph)))


def _rebuild_compare(template: Path, ref: Path, image: Path | None, out_dir: Path,
                     values: dict[str, str], tag: str, threshold: float) -> None:
    out = out_dir / f"rebuild-{tag}-{ref.stem}.hwpx"
    rep = hwpx_merge.merge(template, out, values, image_path=image)
    check(f"재생성({tag}): 남은 플레이스홀더 없음", rep.ok, ", ".join(sorted(set(rep.unresolved))))
    if image:
        check(f"재생성({tag}): 1분 묵상 그림 삽입", rep.image_inserted, rep.image_note)
    check(f"재생성({tag}): 파일이 임시 폴더에 생김", out.is_file() and out_dir in out.parents, str(out))

    ref_paras = leaf_paragraphs(ref)
    new_paras = leaf_paragraphs(out)
    rc, nc = Counter(ref_paras), Counter(new_paras)
    common = sum((rc & nc).values())
    ratio = common / max(1, len(ref_paras))
    detail = f"참조 {len(ref_paras)}문단 중 {common}문단 일치 ({ratio:.1%})"
    check(f"재생성({tag}): 문단 일치 ≥{threshold:.0%}", ratio >= threshold, detail)
    for title, items in (("완성본에만 있음(복원 안 된 칸 또는 한글에서 손으로 고친 곳)", rc - nc),
                         ("재생성본에만 있음", nc - rc)):
        lines = list(items.elements())
        if lines:
            print(f"     {title}:")
            for line in lines[:8]:
                print(f"       · {line[:80]}")


def leaf_paragraphs(path: Path) -> list[str]:
    """표를 품은 바깥 문단은 빼고, 가장 안쪽 문단만 텍스트로 뽑는다 (`^`=줄바꿈)."""
    import re
    import zipfile

    from lxml import etree

    p_tag, t_tag = f"{{{hwpx_merge.HP}}}p", f"{{{hwpx_merge.HP}}}t"
    out: list[str] = []
    with zipfile.ZipFile(path) as z:
        for name in sorted(n for n in z.namelist() if re.fullmatch(r"Contents/section\d+\.xml", n)):
            for para in etree.fromstring(z.read(name)).iter(p_tag):
                if para.find(f".//{p_tag}") is not None:
                    continue
                buf: list[str] = []
                for t in para.iter(t_tag):
                    buf.append(t.text or "")
                    for c in t:
                        if etree.QName(c).localname == "lineBreak":
                            buf.append("^")
                        buf.append(c.tail or "")
                text = "".join(buf).strip()
                if text:
                    out.append(text)
    return out


def test_rebuild(template: Path, issues_root: Path, meditation_dir: Path, xlsx: Path,
                 out_dir: Path) -> BI.BulletinFile | None:
    print("\n[2] 최신 완성 주보 → 값 복원 → 템플릿으로 재생성 (임시 폴더)")
    latest = BI.find_latest_bulletin(issues_root)
    if not check("최신 완성 주보 찾기", latest is not None, str(latest.path) if latest else str(issues_root)):
        return None
    yymmdd = latest.issue_date.strftime("%y%m%d")
    imgs = BI.find_meditation_images(meditation_dir, yymmdd)
    image = Path(imgs[0]) if imgs else None
    restored = prev_bulletin.from_hwpx(latest.path)
    # (a) hwpx에서 복원한 값만으로 — 한글이 누름틀을 지운 칸은 비므로 느슨하게 본다
    _rebuild_compare(template, Path(latest.path), image, out_dir, restored, "복원값", 0.85)
    # (b) 같은 호수의 편집 xlsx가 있으면 그 값으로 — 한글 메일머지 결과와 거의 같아야 한다
    if xlsx.is_file():
        xv = xlsx_io.read(xlsx)
        if xv.get("F_호수") == latest.issue_no:
            _rebuild_compare(template, Path(latest.path), image, out_dir, xv, "xlsx값", 0.95)
        else:
            print(f"     (xlsx 호수 {xv.get('F_호수')!r} ≠ 최신 주보 {latest.issue_no} — xlsx 회귀 비교 생략)")
    return latest


def test_prefill(issues_root: Path, latest: BI.BulletinFile) -> None:
    print("\n[3] 지난주 불러오기 (--suggest)")
    res = BI.prefill_from_previous(latest)
    prev = prev_bulletin.from_hwpx(latest.path)
    v = res.fields
    check("호수 +1", v["F_호수"] == str(int(prev["F_호수"]) + 1), f"{prev['F_호수']} → {v['F_호수']}")
    check("주차 +1", v["F_주차"] == str(int(prev["F_주차"]) + 1), f"{prev['F_주차']} → {v['F_주차']}")
    check("성경문제 호수 +1", BI.F._int_prefix(v["R_문제호수"]) == BI.F._int_prefix(prev["R_문제호수"]) + 1,
          f"{prev['R_문제호수']} → {v['R_문제호수']}")
    d = BI.parse_korean_date(v["F_날짜"])
    check("날짜 = 다음 주일", d is not None and d.weekday() == 6 and d > latest.issue_date, v["F_날짜"])
    if prev.get("R_B_차주기도"):
        check("찬양예배 기도자 승계", v["R_B_기도자"] == prev["R_B_차주기도"], v["R_B_기도자"])
    print(f"     복원 {res.restored_count}개, 빈 칸: {', '.join(res.empty_fields) or '없음'}")
    for n in res.notes:
        print(f"     note: {n}")

    # before 필터: 최신 주보 날짜를 기준으로 하면 그보다 앞선 주보가 나와야 한다
    older = BI.find_latest_bulletin(issues_root, before=latest.issue_date)
    check("before 필터(같은 주 제외)", older is None or older.issue_date < latest.issue_date,
          older.path if older else "없음")
    check("next_sunday_after", BI.next_sunday_after(date(2026, 11, 8)) == date(2026, 11, 15)
          and BI.next_sunday_after(date(2026, 11, 11)) == date(2026, 11, 15))
    check("기도 구분 규칙", BI.prayer_kind("장 실 목사") == "목양기도" and BI.prayer_kind("이광춘 장로") == "대표기도")


def test_xlsx(xlsx: Path, out_dir: Path) -> None:
    print("\n[4] 주보_메일머지필드.xlsx 가져오기")
    vals = {n: "" for n in F.FIELD_NAMES}
    vals.update({"F_날짜": "2026년 11월 15일", "F_호수": "1305", "R_묵상말씀": "가^나", "F_인용글_내용": "문단1\\문단2"})
    tmp = xlsx_io.write(out_dir / "roundtrip.xlsx", vals)
    res = BI.import_fields_xlsx(tmp)
    check("임시 xlsx 왕복", all(res.fields[k] == v for k, v in vals.items() if v) and len(res.fields) == 65,
          f"{len(res.fields)}개, 경고 {res.warnings}")
    if xlsx.is_file():
        real = BI.import_fields_xlsx(xlsx)
        check("실제 xlsx 읽기", len(real.fields) == 65 and not real.unknown_columns,
              f"F_날짜={real.fields.get('F_날짜')!r}, 수정 {real.file_modified}, 경고 {real.warnings}")
    else:
        check("실제 xlsx 있음", False, str(xlsx))
    try:
        BI.import_fields_xlsx(out_dir / "없음.xlsx")
        check("없는 xlsx → FileNotFoundError", False)
    except FileNotFoundError as exc:
        check("없는 xlsx → 구체적 메시지", "없습니다" in str(exc), str(exc))


def test_meditation(meditation_dir: Path, out_dir: Path) -> None:
    print("\n[5] 1분 묵상 말씀.txt")
    sunday = date(2026, 11, 8)
    d = out_dir / "med"
    d.mkdir(exist_ok=True)
    (d / "261108.png").write_bytes(b"x")
    (d / "261108.jpg").write_bytes(b"x")
    body = ("---\n우리가 주목하는 것은 보이는 것이 아니요\n"
            "보이지 않는 것이니 보이는 것은 잠깐이요 보이지 않는 것은 영원함이라.\n아멘\n"
            "고린도후서 4장 18절 말씀\n")

    (d / "말씀.txt").write_text("for: 261108\nupdated: 2026-11-06 12:03 KST\nsource: x\n" + body, encoding="utf-8")
    r = BI.load_meditation(d, sunday, now=datetime(2026, 11, 7, 9, 0))
    check("for 일치 → ok", r.status == "ok", r.message)
    check("마지막 줄 → R_묵상본문", r.fields.get("R_묵상본문") == "고린도후서 4장 18절 말씀")
    check("나머지 ^ 연결, 아멘 제거", r.fields.get("R_묵상말씀", "").count("^") == 1 and "아멘" not in r.fields["R_묵상말씀"],
          r.fields.get("R_묵상말씀"))
    check("그림 후보 2개(png, jpg) → 사용자 선택", len(r.image_candidates) == 2, ", ".join(Path(p).name for p in r.image_candidates))

    r = BI.load_meditation(d, sunday, now=datetime(2026, 11, 20, 9, 0))
    check("updated 7일 초과 → stale", r.status == "stale", r.message)

    r = BI.load_meditation(d, date(2026, 11, 15), now=datetime(2026, 11, 7))
    check("for 불일치 → mismatch", r.status == "mismatch", r.message)

    (d / "말씀.txt").write_text("한 줄\n\n요한복음 20장 1절 말씀", encoding="cp949")
    r = BI.load_meditation(d, sunday)
    check("머리말 없음(cp949) → no_header", r.status == "no_header" and r.fields.get("R_묵상말씀") == "한 줄",
          r.fields.get("R_묵상말씀"))

    try:
        BI.load_meditation(out_dir / "없는폴더", sunday)
        check("말씀.txt 없음 → FileNotFoundError", False)
    except FileNotFoundError as exc:
        check("말씀.txt 없음 → 구체적 메시지", "1분 묵상" in str(exc), str(exc))

    if (meditation_dir / "말씀.txt").is_file():
        r = BI.load_meditation(meditation_dir, sunday)
        check("실제 말씀.txt 읽기", bool(r.fields), f"status={r.status}: {r.message}")


def test_validate(latest: BI.BulletinFile | None) -> None:
    print("\n[6] 검증")
    if not latest:
        return
    res = BI.prefill_from_previous(latest)
    v = dict(res.fields)
    ok = BI.validate_values(v, latest)
    check("제안값은 주차·호수 연속성 경고 없음",
          not any(i.field in ("F_주차", "F_호수", "R_문제호수") for i in ok.issues),
          "; ".join(f"{i.field}:{i.message}" for i in ok.issues if i.level != "info")[:200])
    v["F_호수"] = str(int(v["F_호수"]) + 1)
    bad = BI.validate_values(v, latest)
    check("호수 건너뛰면 경고", any(i.field == "F_호수" and i.level == "warn" for i in bad.issues))
    v["F_주차"] = "45주"
    bad = BI.validate_values(v, latest)
    check("주차에 숫자 외 문자 → 오류", any(i.field == "F_주차" and i.level == "error" for i in bad.issues))


def test_router() -> None:
    """핸들러 함수를 직접 부른다 (TestClient는 httpx 의존성이 있어 쓰지 않음). 저장(POST)은 하지 않는다."""
    print("\n[7] 라우터 핸들러 (읽기 전용)")
    import asyncio

    from fastapi import HTTPException

    from app.routers import outlines as R

    sc = asyncio.run(R.outline_field_schema())
    check("schema 65필드·8그룹", len(sc.fields) == 65 and len(sc.group_list) == 8,
          ", ".join(g.label for g in sc.group_list))
    lst = asyncio.run(R.list_outlines())
    check("목록(기존 35필드 목차 호환)", True, f"{len(lst.outlines)}개")
    pv = R.prefill_previous(date_text=None)
    check("prefill/previous", pv.fields["F_호수"].isdigit(), f"{Path(pv.source).name} → {pv.fields['F_호수']}호")
    pv2 = R.prefill_previous(date_text="2026년 11월 8일")
    check("prefill/previous?date=11월 8일 → 그 전 주보", Path(pv2.source).name.startswith("20261101"), Path(pv2.source).name)
    try:
        R.prefill_meditation(date_text="아무거나")
        check("날짜 형식 오류 → 400", False)
    except HTTPException as exc:
        check("날짜 형식 오류 → 400", exc.status_code == 400, exc.detail)
    try:
        m = R.prefill_meditation(date_text="2026년 11월 15일")
        check("prefill/meditation", True, f"{m.status}: {m.message}")
    except HTTPException as exc:
        check("prefill/meditation (파일 없음 404)", exc.status_code == 404, exc.detail)
    xr = R.prefill_xlsx()
    check("prefill/xlsx", len(xr.fields) == 65, xr.file)
    vr = R.validate_outline(R.ValidateRequest(fields={"F_날짜": "2026년 11월 15일"}))
    check("validate (빈 목차 → 오류)", vr.ok is False, f"{len(vr.issues)}건, prev={Path(vr.prev_source).name}")


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--template")
    ap.add_argument("--issues-root")
    ap.add_argument("--xlsx")
    ap.add_argument("--meditation-dir")
    ap.add_argument("--skip-router", action="store_true")
    args = ap.parse_args()

    paths = default_paths()
    template = Path(args.template) if args.template else paths["template"]
    issues_root = Path(args.issues_root) if args.issues_root else paths["issues_root"]
    xlsx = Path(args.xlsx) if args.xlsx else paths["xlsx"]
    med = Path(args.meditation_dir) if args.meditation_dir else paths["meditation_dir"]

    with tempfile.TemporaryDirectory(prefix="jubo-test-") as tmp:
        out_dir = Path(tmp)
        if template.is_file():
            test_fields_vs_template(template)
            latest = test_rebuild(template, issues_root, med, xlsx, out_dir)
        else:
            check("템플릿 있음", False, str(template))
            latest = None
        if latest:
            test_prefill(issues_root, latest)
        test_xlsx(xlsx, out_dir)
        test_meditation(med, out_dir)
        test_validate(latest)
        if not args.skip_router:
            test_router()

    failed = [r for r in results if not r[1]]
    print(f"\n결과: {len(results) - len(failed)}/{len(results)} 통과")
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
