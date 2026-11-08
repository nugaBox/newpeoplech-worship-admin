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


def _expected_rules() -> tuple[set[str], set[str]]:
    carry = {"R_A_설교자", "R_A_영광찬송", "R_B_예배명", "R_B_인도설교", "R_B_인도자"}
    carry |= {f.name for f in F.FIELDS if f.group in ("수요예배", "월행사")}
    must_clear = {"R_묵상말씀", "R_묵상본문", *(f"R_문제{i}" for i in range(1, 11)), "R_문제본문",
                  "R_A_설교제목", "R_A_본문", "R_A_본문페이지", "R_A_강해표시", "R_A_교독문번호", "R_A_교독문본문",
                  "R_A_경배찬송", "R_A_찬송1", "R_A_봉헌찬송", "R_A_차주기도",
                  "R_B_설교제목", "R_B_본문", "R_B_본문페이지", "R_B_찬송", "R_B_차주기도",
                  *(f"F_광고{i}" for i in range(1, 6)), "F_인용글_내용"}
    return carry, must_clear


def test_prefill(issues_root: Path, latest: BI.BulletinFile) -> None:
    print("\n[3] 지난주 불러오기 — SKILL §1~§3 승계 규칙")
    prev_b = BI.load_previous(issues_root, before=BI.next_sunday_after(latest.issue_date))
    if not check("load_previous", prev_b is not None and prev_b.file.path == latest.path,
                 prev_b.file.path if prev_b else "없음"):
        return
    res = BI.prefill_from_previous(prev_b)
    prev = prev_b.values
    v = res.fields
    check("호수 +1", v["F_호수"] == str(int(prev["F_호수"]) + 1), f"{prev['F_호수']} → {v['F_호수']}")
    check("주차 +1", v["F_주차"] == str(int(prev["F_주차"]) + 1), f"{prev['F_주차']} → {v['F_주차']}")
    check("성경문제 호수 +1", F._int_prefix(v["R_문제호수"]) == F._int_prefix(prev["R_문제호수"]) + 1,
          f"{prev['R_문제호수']} → {v['R_문제호수']}")
    d = BI.parse_korean_date(v["F_날짜"])
    check("날짜 = 다음 주일", d is not None and d.weekday() == 6 and d > latest.issue_date, v["F_날짜"])

    carry, must_clear = _expected_rules()
    check("승계(carried)는 규칙 목록 안에서만", set(res.carried) <= carry, ", ".join(sorted(set(res.carried) - carry)))
    check("승계 필드 값 = 지난주 값", all(v[k] == prev[k] for k in res.carried), f"{len(res.carried)}개")
    leaked = sorted(k for k in must_clear if v.get(k))
    check("매주 바뀌는 칸은 비움", not leaked, ", ".join(leaked))
    check("cleared = 지난주 값이 있었는데 비운 칸",
          set(res.cleared) == {k for k in F.FIELD_NAMES if prev.get(k) and not v.get(k)},
          f"{len(res.cleared)}개")
    m = BI._QUOTE_NO_RE.match(prev.get("F_인용글_제목", ""))
    if m:
        check("인용글 제목 = 번호+1 만", v["F_인용글_제목"] == f"{int(m.group(1)) + 1}. ", repr(v["F_인용글_제목"]))
    check("R_A_차주기도 비움", v["R_A_차주기도"] == "")
    if prev.get("R_A_차주기도"):
        check("지난주 차주기도 → 이번 주 낮예배 기도자",
              v["R_A_기도자"] == BI.normalize_prayer_name(prev["R_A_차주기도"]), v["R_A_기도자"])
        check("기도 구분 자동", v["R_A_기도구분"] == BI.prayer_kind(v["R_A_기도자"]), v["R_A_기도구분"])
    if prev.get("R_B_차주기도"):
        check("찬양예배 기도자 승계", v["R_B_기도자"] == prev["R_B_차주기도"], v["R_B_기도자"])
    check("unrestored = 실제 복원 결과",
          res.unrestored == [f.name for f in F.FIELDS if f.in_template and not prev.get(f.name)],
          ", ".join(res.unrestored))
    iss = BI.validate_values(v, prev_b).issues
    check("광고 '위부터 채우세요' 경고 없음", not any(i.field.startswith("F_광고") for i in iss))
    check("연속성 경고 없음", not any(i.field in ("F_주차", "F_호수", "R_문제호수") and i.level == "warn" for i in iss))
    print(f"     승계 {len(res.carried)} · 계산 {len(res.suggested)} · 비움 {len(res.cleared)} · "
          f"복원 안 됨 {', '.join(res.unrestored) or '없음'}")
    for n in res.notes:
        print(f"     note: {n}")

    older = BI.find_latest_bulletin(issues_root, before=latest.issue_date)
    check("before 필터(같은 주 제외)", older is None or older.issue_date < latest.issue_date,
          older.path if older else "없음")
    check("next_sunday_after", BI.next_sunday_after(date(2026, 11, 8)) == date(2026, 11, 15)
          and BI.next_sunday_after(date(2026, 11, 11)) == date(2026, 11, 15))


def test_prayer_rules() -> None:
    print("\n[3-1] 기도자 규칙 (SKILL §2)")
    check("장 실 목사 판별은 공백 무시", BI.is_pastor("장실목사") and BI.is_pastor(" 장 실  목사 ")
          and not BI.is_pastor("장성민 안수집사"))
    check("기도 구분", BI.prayer_kind("장실 목사") == "목양기도" and BI.prayer_kind("이광춘 장로") == "대표기도")
    prev = F.normalize({"F_날짜": "2026년 11월 8일", "F_주차": "45", "F_호수": "1304", "R_문제호수": "1181호",
                        "R_A_차주기도": "목양기도", "R_B_차주기도": "오창주 권사", "F_인용글_제목": "149. 제목"})
    fake = BI.BulletinFile(path="x.hwpx", issue_date=date(2026, 11, 8), issue_no="1304")
    res = BI.prefill_from_previous(BI.PreviousBulletin(file=fake, values=prev))
    check("차주기도 '목양기도' → 기도자 '장 실 목사'", res.fields["R_A_기도자"] == "장 실 목사", res.fields["R_A_기도자"])
    check("→ 기도 구분 '목양기도'", res.fields["R_A_기도구분"] == "목양기도")
    check("인용글 '149. 제목' → '150. '", res.fields["F_인용글_제목"] == "150. ")
    res2 = BI.prefill_from_previous(BI.PreviousBulletin(file=fake, values=dict(prev, R_A_차주기도="")))
    check("차주기도 없음 → 기도자 비움(지난주 기도자 재사용 안 함)", res2.fields["R_A_기도자"] == "",
          res2.notes[0] if res2.notes else "")

    v = {"F_날짜": "2026년 11월 15일", "R_A_기도자": "장성민 안수집사", "R_A_차주기도": "장성민  안수집사",
         "R_A_기도구분": "목양기도", "R_B_기도자": "오창주 권사", "R_B_차주기도": "오창주 권사"}
    iss = BI.validate_values(v).issues
    check("이번 주 = 다음 주 기도자 → 경고(낮)", any(i.field == "R_A_차주기도" and "같습니다" in i.message for i in iss))
    check("이번 주 = 다음 주 기도자 → 경고(찬양)", any(i.field == "R_B_차주기도" and "같습니다" in i.message for i in iss))
    check("기도 구분 불일치 → 경고", any(i.field == "R_A_기도구분" for i in iss))
    iss = BI.validate_values({"R_A_기도자": "목양기도"}).issues
    check("기도자 '목양기도' → 경고", any(i.field == "R_A_기도자" and "장 실 목사" in i.message for i in iss))
    iss = BI.validate_values({"F_날짜": "2026년 2월 30일"}).issues
    check("없는 날짜(2월 30일) → 오류", any(i.field == "F_날짜" and i.level == "error" for i in iss))
    iss = BI.validate_values({"F_날짜": "2026년 11월 15일", "R_행사월": "10월"}).issues
    check("월 행사 월 불일치 → 경고", any(i.field == "R_행사월" for i in iss))


def test_corrupt_and_pdf(issues_root: Path, latest: BI.BulletinFile, out_dir: Path) -> None:
    print("\n[3-2] 손상된 hwpx 건너뛰기 · PDF만 있는 해 (임시 폴더에 복사본으로)")
    import shutil

    older = BI.find_latest_bulletin(issues_root, before=latest.issue_date)
    if not older:
        check("비교용 이전 주보", False, "없음")
        return
    root = out_dir / "issues"
    y = root / str(latest.issue_date.year)
    y.mkdir(parents=True)
    shutil.copy2(older.path, y / Path(older.path).name)
    (y / Path(latest.path).name).write_bytes(b"")   # 동기화 중인 0바이트 파일
    nxt = BI.next_sunday_after(latest.issue_date)
    pb = BI.load_previous(root, before=nxt)
    check("손상된 최신 hwpx 건너뛰고 그 전 주보", pb is not None and pb.file.path.endswith(Path(older.path).name),
          pb.file.path if pb else "없음")
    check("건너뛴 파일 기록", bool(pb and pb.skipped), "; ".join(pb.skipped) if pb else "")

    pdf = Path(latest.path).with_suffix(".pdf")
    if pdf.is_file():
        y2 = out_dir / "issues_pdf" / str(latest.issue_date.year)
        y2.mkdir(parents=True)
        (y2 / Path(latest.path).name).write_bytes(b"PK\x03\x04garbage")
        shutil.copy2(pdf, y2 / pdf.name)
        pb = BI.load_previous(y2.parent, before=nxt)
        check("같은 호 hwpx가 손상되면 pdf로", pb is not None and pb.file.kind == "pdf", pb.file.path if pb else "없음")

    prev_year = issues_root / str(latest.issue_date.year - 1)
    pdfs = sorted(prev_year.glob("*.pdf")) if prev_year.is_dir() else []
    if pdfs and not list(prev_year.glob("*.hwpx")):
        root2 = out_dir / "issues2"
        (root2 / prev_year.name).mkdir(parents=True)
        shutil.copy2(pdfs[-1], root2 / prev_year.name / pdfs[-1].name)
        (root2 / str(latest.issue_date.year)).mkdir()
        d0 = BI.parse_korean_date(F.normalize(prev_bulletin.from_pdf(pdfs[-1]))["F_날짜"])
        pb = BI.load_previous(root2, before=BI.next_sunday_after(d0))
        ok = pb is not None and pb.file.kind == "pdf"
        check("PDF만 있는 해 → from_pdf", ok, pb.file.path if pb else "없음")
        if ok:
            res = BI.prefill_from_previous(pb)
            check("PDF에서 호수 +1·날짜", res.fields["F_호수"] == str(int(pb.values["F_호수"]) + 1)
                  and res.fields["F_날짜"] == BI.format_korean_date(BI.next_sunday_after(d0)),
                  f"{res.fields['F_날짜']} {res.fields['F_호수']}호")
    else:
        print("     (전년도 PDF 전용 폴더 없음 — PDF 연도 테스트 생략)")


def test_xlsx(xlsx: Path, out_dir: Path) -> None:
    print("\n[4] 주보_메일머지필드.xlsx 가져오기")
    from openpyxl import Workbook

    vals = {n: "" for n in F.FIELD_NAMES}
    vals.update({"F_날짜": "2026년 11월 15일", "F_호수": "1305", "R_묵상말씀": "가^나", "F_인용글_내용": "문단1\\문단2"})
    tmp = xlsx_io.write(out_dir / "roundtrip.xlsx", vals)
    res = BI.import_fields_xlsx(tmp)
    check("임시 xlsx 왕복", all(res.fields[k] == v for k, v in vals.items() if v) and len(res.fields) == 65
          and not res.missing_columns, f"{len(res.fields)}개, 경고 {res.warnings}")

    wb = Workbook()
    ws = wb.active
    ws.title = "주보"
    ws.append(["F_날짜", "F_호수", "R_A_기도자"])
    ws.append(["2026년 11월 15일", "1305", "목양기도"])
    wb.save(out_dir / "partial.xlsx")
    res = BI.import_fields_xlsx(out_dir / "partial.xlsx")
    check("빠진 열 경고(원본 헤더 기준)", len(res.missing_columns) == 62 and any("없는 열 62개" in w for w in res.warnings),
          f"{len(res.missing_columns)}개")
    check("없는 열은 값으로 채우지 않음", set(res.fields) <= {"F_날짜", "F_호수", "R_A_기도자", "R_A_기도구분"},
          ", ".join(res.fields))
    check("xlsx 기도자 '목양기도' → 장 실 목사", res.fields.get("R_A_기도자") == "장 실 목사"
          and res.fields.get("R_A_기도구분") == "목양기도")

    wb = Workbook()
    wb.active.title = "주보"
    wb.save(out_dir / "empty.xlsx")
    res = BI.import_fields_xlsx(out_dir / "empty.xlsx")
    check("빈 시트 경고", not res.fields and any("빈 시트" in w for w in res.warnings), "; ".join(res.warnings))

    if xlsx.is_file():
        real = BI.import_fields_xlsx(xlsx)
        check("실제 xlsx 읽기", len(real.fields) == 65 and not real.unknown_columns and not real.missing_columns,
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
    header = "for: 261108\nupdated: 2026-11-06 12:03 KST\nsource: x\n"

    (d / "말씀.txt").write_text(header + body, encoding="utf-8")
    r = BI.load_meditation(d, sunday, now=datetime(2026, 11, 7, 9, 0))
    check("for 일치 → ok", r.status == "ok", r.message)
    check("마지막 줄 → R_묵상본문", r.fields.get("R_묵상본문") == "고린도후서 4장 18절 말씀")
    check("나머지 ^ 연결, 아멘 제거", r.fields.get("R_묵상말씀", "").count("^") == 1 and "아멘" not in r.fields["R_묵상말씀"],
          r.fields.get("R_묵상말씀"))
    check("그림 후보 2개(png, jpg) → 사용자 선택", len(r.image_candidates) == 2,
          ", ".join(Path(p).name for p in r.image_candidates))
    r = BI.load_meditation(d, sunday, now=datetime(2026, 11, 20, 9, 0))
    check("updated 7일 초과 → stale", r.status == "stale", r.message)
    r = BI.load_meditation(d, date(2026, 11, 15), now=datetime(2026, 11, 7))
    check("for 불일치 → mismatch", r.status == "mismatch", r.message)

    (d / "말씀.txt").write_text(header + body, encoding="utf-16")   # BOM 포함
    r = BI.load_meditation(d, sunday, now=datetime(2026, 11, 7))
    check("UTF-16(BOM) 읽기", r.status == "ok" and r.fields.get("R_묵상본문") == "고린도후서 4장 18절 말씀", r.status)

    (d / "말씀.txt").write_text(header + "---\n\n아멘\n", encoding="utf-8")
    r = BI.load_meditation(d, sunday)
    check("본문 없음 → empty", r.status == "empty" and not r.fields, r.message)

    (d / "말씀.txt").write_text("한 줄\n\n요한복음 20장 1절 말씀", encoding="cp949")
    r = BI.load_meditation(d, sunday)
    check("머리말 없음(cp949) → no_header", r.status == "no_header" and r.fields.get("R_묵상말씀") == "한 줄",
          r.fields.get("R_묵상말씀"))

    try:
        BI.load_meditation(out_dir / "없는폴더", sunday)
        check("말씀.txt 없음 → FileNotFoundError", False)
    except FileNotFoundError as exc:
        check("말씀.txt 없음 → 구체적 메시지", "1분 묵상" in str(exc), str(exc))

    (out_dir / "outside.png").write_bytes(b"x")
    for path_text, ok_expected, name in ((str(d / "261108.png"), True, "폴더 안 그림"),
                                         (str(d / "말씀.txt"), False, "그림이 아닌 파일"),
                                         (str(d / ".." / "med" / "261108.png"), True, "상대경로 정규화"),
                                         (str(d / "..") + "\\outside.png", False, "../ 로 폴더 밖"),
                                         (str(d / "999999.png"), False, "없는 파일")):
        try:
            BI.check_meditation_image(path_text, d)
            ok = True
        except ValueError:
            ok = False
        check(f"meditation_image 검증: {name}", ok == ok_expected)

    if (meditation_dir / "말씀.txt").is_file():
        r = BI.load_meditation(meditation_dir, sunday)
        check("실제 말씀.txt 읽기", r.status in ("ok", "stale", "mismatch", "no_header", "empty"),
              f"status={r.status}: {r.message}")


def test_validate(issues_root: Path, latest: BI.BulletinFile | None) -> None:
    print("\n[6] 검증")
    if not latest:
        return
    prev_b = BI.load_previous(issues_root, before=BI.next_sunday_after(latest.issue_date))
    v = dict(BI.prefill_from_previous(prev_b).fields)
    v["F_호수"] = str(int(v["F_호수"]) + 1)
    bad = BI.validate_values(v, prev_b)
    check("호수 건너뛰면 경고", any(i.field == "F_호수" and i.level == "warn" for i in bad.issues))
    v["F_주차"] = "45주"
    bad = BI.validate_values(v, prev_b)
    check("주차에 숫자 외 문자 → 오류", any(i.field == "F_주차" and i.level == "error" for i in bad.issues))
    bad = BI.validate_values({"F_날짜": "2026년 11월 15일"})
    blank_q = [i for i in bad.issues if i.field == "R_문제*"]
    check("R_문제* 오류에 빈 문제 번호 목록", bool(blank_q) and "1, 2" in blank_q[0].message)


# ──────────────────────────────────────────────────────────────
# 라우터 — ASGI로 직접 호출 (httpx 불필요). 저장 파일은 임시 파일로 바꿔 끼운다.
# ──────────────────────────────────────────────────────────────

def _asgi(app, method: str, path: str, params: dict | None = None, body: object = None) -> tuple[int, dict]:
    import asyncio
    import json
    from urllib.parse import quote, urlencode

    raw = b"" if body is None else (body if isinstance(body, bytes) else json.dumps(body).encode("utf-8"))
    scope = {
        "type": "http", "asgi": {"version": "3.0"}, "http_version": "1.1", "method": method,
        "scheme": "http", "path": path, "raw_path": quote(path).encode(), "root_path": "",
        "query_string": urlencode(params or {}).encode(),
        "headers": [(b"content-type", b"application/json"), (b"host", b"test")],
        "client": ("127.0.0.1", 1), "server": ("test", 80),
    }
    out: dict = {"status": 0, "body": b""}

    async def receive():
        return {"type": "http.request", "body": raw, "more_body": False}

    async def send(msg):
        if msg["type"] == "http.response.start":
            out["status"] = msg["status"]
        elif msg["type"] == "http.response.body":
            out["body"] += msg.get("body", b"")

    asyncio.run(app(scope, receive, send))
    try:
        data = json.loads(out["body"] or b"{}")
    except ValueError:
        data = {"raw": out["body"][:200].decode("utf-8", "replace")}
    return out["status"], data


def test_router(issues_root: Path, latest: BI.BulletinFile | None, out_dir: Path) -> None:
    print("\n[7] 라우터 (임시 저장 파일 — 실제 outlines.json은 건드리지 않음)")
    from fastapi import FastAPI

    from app.routers import outlines as R

    real_data_file, real_paths = R.DATA_FILE, R._intake_paths
    med = out_dir / "med"
    med.mkdir(exist_ok=True)
    (med / "261115.png").write_bytes(b"x")
    fake_issues = out_dir / "issues"   # test_corrupt_and_pdf가 만든 폴더(0바이트 최신 hwpx 포함)
    R.DATA_FILE = out_dir / "outlines-test.json"
    R._intake_paths = lambda: R.IntakePaths(
        edit_dir=out_dir, issues_root=fake_issues if fake_issues.is_dir() else issues_root, meditation_dir=med)
    app = FastAPI()
    app.include_router(R.router)
    try:
        st, js = _asgi(app, "GET", "/api/outlines/schema")
        check("GET /schema 65필드·8그룹", st == 200 and len(js["fields"]) == 65 and len(js["group_list"]) == 8, str(st))
        st, js = _asgi(app, "GET", "/api/outlines/prefill/previous", {"date": "2026년 2월 30일"})
        check("previous: 없는 날짜(2월 30일) → 400 한국어", st == 400 and "실제 날짜" in js.get("detail", ""),
              js.get("detail", ""))
        st, js = _asgi(app, "GET", "/api/outlines/prefill/previous", {"date": "다음주"})
        check("previous: 형식 오류 → 400", st == 400)
        st, js = _asgi(app, "GET", "/api/outlines/prefill/meditation", {"date": "2026년 13월 1일"})
        check("meditation: 없는 날짜 → 400", st == 400, js.get("detail", ""))
        st, js = _asgi(app, "GET", "/api/outlines/prefill/meditation")
        check("meditation: date 누락 → 422 한국어", st == 422 and "요청 형식" in js.get("detail", ""), js.get("detail", ""))
        if latest:
            nxt = BI.format_korean_date(BI.next_sunday_after(latest.issue_date))
            st, js = _asgi(app, "GET", "/api/outlines/prefill/previous", {"date": nxt})
            check("previous: 손상 파일 있어도 200 + 건너뜀 기록", st == 200 and len(js.get("skipped", [])) == 1,
                  f"{st} {Path(js.get('source', '')).name}")
            check("previous 응답에 carried/cleared", "carried" in js and "cleared" in js)
            st, js = _asgi(app, "POST", "/api/outlines/validate", body={"fields": {"F_날짜": nxt}})
            check("validate: 손상 파일 있어도 200", st == 200, f"{st} {len(js.get('issues', []))}건")
        st, js = _asgi(app, "POST", "/api/outlines/validate", body=b"{not json")
        check("validate: 잘못된 JSON → 422 한국어", st == 422 and "요청 형식" in js.get("detail", ""), js.get("detail", ""))

        st, js = _asgi(app, "POST", "/api/outlines", body={"fields": {"F_날짜": "2026년 11월 15일", "F_없는필드": "x"}})
        check("저장: 정의에 없는 필드 → 400", st == 400 and "F_없는필드" in js.get("detail", ""), js.get("detail", ""))
        st, js = _asgi(app, "POST", "/api/outlines", body={"fields": {"F_날짜": "2026년 11월 15일"}, "meta": {"x": "1"}})
        check("저장: 알 수 없는 meta 키 → 400", st == 400, js.get("detail", ""))
        st, js = _asgi(app, "POST", "/api/outlines", body={"fields": {"F_날짜": "2026년 11월 15일"},
                                                           "meta": {"meditation_image": str(out_dir / "outside.png")}})
        check("저장: 1분 묵상 폴더 밖 그림 → 400", st == 400, js.get("detail", ""))
        check("거부된 저장은 파일을 만들지 않음", not R.DATA_FILE.exists())
        st, js = _asgi(app, "POST", "/api/outlines", body={"fields": {"F_날짜": "2026년 11월 15일"},
                                                           "meta": {"meditation_image": str(med / "261115.png")}})
        check("저장: 정상(임시 파일)", st == 200 and js.get("meta", {}).get("meditation_image", "").endswith("261115.png"),
              str(st))
        st, js = _asgi(app, "DELETE", "/api/outlines/nope")
        check("삭제: 없는 id → 404", st == 404, js.get("detail", ""))
    finally:
        R.DATA_FILE, R._intake_paths = real_data_file, real_paths
    st, js = _asgi(app, "GET", "/api/outlines")
    check("실제 목록(기존 35필드 목차 호환) 읽기", st == 200, f"{len(js.get('outlines', []))}개")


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
        latest = None
        if template.is_file():
            test_fields_vs_template(template)
            latest = test_rebuild(template, issues_root, med, xlsx, out_dir)
        else:
            check("템플릿 있음", False, str(template))
        if latest:
            test_prefill(issues_root, latest)
            test_corrupt_and_pdf(issues_root, latest, out_dir)
        test_prayer_rules()
        test_xlsx(xlsx, out_dir)
        test_meditation(med, out_dir)
        test_validate(issues_root, latest)
        if not args.skip_router:
            test_router(issues_root, latest, out_dir)

    failed = [r for r in results if not r[1]]
    print(f"\n결과: {len(results) - len(failed)}/{len(results)} 통과")
    for name, _, detail in failed:
        print(f"  FAIL {name} — {detail}")
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
