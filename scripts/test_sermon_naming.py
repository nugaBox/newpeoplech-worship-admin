"""설교 원고 파일 이름·참조구절 '편'·제목 '^' 시험 — 한글(COM)·PowerPoint·원고 폴더(NAS) 없이 돈다.

    .venv\\Scripts\\python.exe -X utf8 scripts\\test_sermon_naming.py

- 작업본 이름: 주일낮예배_<제목>.hwpx / 주일찬양예배_<제목>.hwpx, '^' → 띄어쓰기, Windows 금지 글자 제거
- 작업본 찾기: 예배 접두로 구분, 예전 이름 <제목>.hwpx도 찾음, _원본·_백업 제외
- prepare(.hwpx 원고라 한글 변환 없음): _원본을 만들지 않고 original_file=null, 두 번째는 existing
- 올리기: <작업본>_백업.hwpx 하나만, 처음 올리기 전 상태 유지
- 참조구절 '시편 90편 4절'·'시 90편 4~6절'
- 설교 제목 '^': 예배 PPT 제목은 줄바꿈(\\v), 설교목차 머리·OBS 자막은 띄어쓰기, 타이틀 JPG는 줄바꿈
- 시편 표시는 '편'(시편 90편 4절): 성경 슬라이드 제목·예배 PPT 본문/봉독 슬라이드·OBS·타이틀 JPG
- 본문 필드 '시편 90편 1~6절'을 예배 PPT·OBS·타이틀 JPG·영상 글이 모두 읽음
- 홈페이지 설교 영상 글 제목: '^' → 띄어쓰기 하나

실제 D:\\설교 영상 대신 임시 폴더를 쓰고, 끝나면 지운다.
"""

from __future__ import annotations

import io
import shutil
import sys
import tempfile
import zipfile
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.config import settings  # noqa: E402
from app.engines import obs_text as OT  # noqa: E402
from app.engines import scripture as S  # noqa: E402
from app.engines import sermon_files as SF  # noqa: E402
from app.engines import sermon_title as ST  # noqa: E402
from app.engines import worship_ppt as W  # noqa: E402
from app.routers import sermon_automation as SA  # noqa: E402

ok = True


def check(cond: bool, msg: str) -> None:
    global ok
    print(("  OK  " if cond else "  실패 ") + msg)
    ok = ok and cond


def make_hwpx(text: str) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("mimetype", SF.HWPX_MIMETYPE.decode())
        z.writestr("Contents/section0.xml",
                   f'<sec xmlns:hp="urn:hp"><hp:p><hp:run><hp:t>{text}</hp:t></hp:run></hp:p></sec>')
    return buf.getvalue()


def test_names() -> None:
    print("[파일 이름]")
    check(SF.work_filename("day", "우리가 낙심하지^말아야 하는 이유")
          == "주일낮예배_우리가 낙심하지 말아야 하는 이유.hwpx", "낮: '^' → 띄어쓰기")
    check(SF.work_filename("praise", "누가 ^ 이기는가?") == "주일찬양예배_누가 이기는가.hwpx",
          "찬양: '^' 앞뒤 공백 하나로, '?' 제거")
    check(SF.safe_filename('a\\b/c:d*e?f"g<h>i|j') == "abcdefghij", "금지 글자 \\ / : * ? \" < > | 제거")
    check(SF.safe_filename("  제목   두칸  ...  ") == "제목 두칸", "연속 공백·끝 마침표/공백 정리")
    try:
        SF.work_filename("day", " ^ ?? ")
        check(False, "빈 제목은 오류")
    except SF.SermonFileError:
        check(True, "빈 제목은 오류")
    try:
        SF.work_filename("wed", "제목")
        check(False, "모르는 예배는 오류")
    except SF.SermonFileError:
        check(True, "모르는 예배는 오류")


def test_find(tmp: Path) -> None:
    print("[작업본 찾기]")
    folder = tmp / "find"
    folder.mkdir()
    title = "같은 제목^설교"
    data = make_hwpx("x")
    check(SF.find_work_file(folder, title, "day") is None, "빈 폴더 → 없음")
    # 예전 이름만 있는 주
    legacy = folder / "같은 제목 설교.hwpx"
    legacy.write_bytes(data)
    (folder / "같은 제목 설교_원본.hwpx").write_bytes(data)
    check(SF.find_work_file(folder, title, "day") == legacy, "예전 이름 <제목>.hwpx 찾음(낮)")
    check(SF.find_work_file(folder, title, "praise") == legacy, "예전 이름 <제목>.hwpx 찾음(찬양)")
    # 새 이름이 생기면 새 이름 우선, 예배끼리 섞이지 않음
    day = folder / SF.work_filename("day", title)
    praise = folder / SF.work_filename("praise", title)
    day.write_bytes(data)
    check(SF.find_work_file(folder, title, "day") == day, "새 이름 우선(낮)")
    check(SF.find_work_file(folder, title, "praise") == legacy, "찬양은 낮 파일을 쓰지 않음(예전 이름으로)")
    praise.write_bytes(data)
    check(SF.find_work_file(folder, title, "praise") == praise, "새 이름(찬양)")
    legacy.unlink()
    (folder / f"{day.stem}_백업.hwpx").write_bytes(data)
    check(SF.find_work_file(folder, title, "day") == day, "_백업·_원본은 작업본 아님")
    # 문장부호만 다른 이름(사람이 고친 경우)
    other = tmp / "find2"
    other.mkdir()
    near = other / "주일낮예배_주여, 나를 보내소서!.hwpx"
    near.write_bytes(data)
    check(SF.find_work_file(other, "주여 나를 보내소서", "day") == near, "문장부호 차이는 같은 것으로")
    check(SF.find_work_file(other, "주여 나를 보내소서", "praise") is None, "다른 예배 접두 파일은 안 봄")
    check(SF.find_work_file(other, "주여 나를 보내소서") == near, "service 없이 부르면 어느 접두든(옛 호환)")


def test_prepare_upload(tmp: Path) -> None:
    print("[prepare·올리기 — .hwpx 원고, 한글 변환 없음]")
    sunday = date(2026, 12, 13)
    src_root = tmp / "원고"
    (src_root / "장실목사").mkdir(parents=True)
    (src_root / "장실목사" / "낮.hwpx").write_bytes(make_hwpx("낮 원고 본문입니다"))
    (src_root / "장실목사" / "찬양.hwpx").write_bytes(make_hwpx("찬양 원고 본문입니다"))
    fields = {"R_A_설교제목": "우리가 낙심하지^말아야 하는 이유", "R_A_본문": "고린도후서 4장 16~18절",
              "R_B_설교제목": "주여: 나를 보내소서?", "R_B_본문": "이사야 6장 8절"}
    real = (settings.sermon_video_root, SA._outline_fields, SF.resolve_source_root)
    settings.sermon_video_root = str(tmp / "설교 영상")
    SA._outline_fields = lambda _sunday: fields  # type: ignore[assignment]
    SF.resolve_source_root = lambda: SF.SourceRoot(src_root, False)  # type: ignore[assignment]
    try:
        body = SA.PrepareRequest(date=sunday.isoformat(), picks={"day": "장실목사\\낮.hwpx", "praise": "장실목사\\찬양.hwpx"})
        r = SA.prepare_sermons(body)
        check(not r.errors, f"errors 없음 {r.errors}")
        folder = SF.week_dir(sunday)
        names = sorted(p.name for p in folder.iterdir())
        check(names == ["주일낮예배_우리가 낙심하지 말아야 하는 이유.hwpx", "주일찬양예배_주여 나를 보내소서.hwpx"],
              f"주 폴더 파일 {names}")
        check(r.day is not None and r.day.original_file is None and not r.day.existing, "낮 original_file=null, 새로 만듦")
        check(r.praise is not None and r.praise.text == "찬양 원고 본문입니다", "찬양 원고 텍스트")
        r2 = SA.prepare_sermons(SA.PrepareRequest(date=sunday.isoformat(), picks={}))
        check(bool(r2.day and r2.day.existing and r2.praise and r2.praise.existing), "다시 부르면 existing=true")
        check(sorted(p.name for p in folder.iterdir()) == names, "다시 불러도 파일 그대로(_원본 없음)")

        # search의 prepared, GET/PUT file이 쓰는 작업본 찾기
        title, work = SA._work_file(sunday.isoformat(), "day")
        check(work.name == names[0], f"_work_file(day) → {work.name}")
        first = work.read_bytes()
        b1 = SF.upload_work_file(work, make_hwpx("형광펜 1"))
        b2 = SF.upload_work_file(work, make_hwpx("소제목 2"))
        backup = Path(b1)
        check(b1 == b2 == str(folder / "주일낮예배_우리가 낙심하지 말아야 하는 이유_백업.hwpx"), f"백업 경로 {backup.name}")
        check(backup.read_bytes() == first, "백업 = 처음 올리기 전 작업본")
        check(SF.hwpx_text(work) == "소제목 2", "작업본은 마지막 올린 것")
        check(not any("_원본" in p.name or "_백업-" in p.name for p in folder.iterdir()), "_원본·_백업-시각 없음")
        try:
            SF.upload_work_file(backup, make_hwpx("x"))
            check(False, "백업 파일 덮어쓰기 거부")
        except SF.SermonFileError as exc:
            check(exc.status == 403, "백업 파일 덮어쓰기 거부")

        # 예전 이름만 있는 주 — prepare는 그 파일을 그대로 쓰고 새 파일을 만들지 않는다
        old_sunday = date(2026, 11, 29)
        old_folder = SF.week_dir(old_sunday)
        old_folder.mkdir(parents=True)
        (old_folder / "우리가 낙심하지^말아야 하는 이유.hwpx").write_bytes(make_hwpx("예전 작업본"))
        (old_folder / "우리가 낙심하지^말아야 하는 이유_원본.hwpx").write_bytes(make_hwpx("예전 원본"))
        r3 = SA.prepare_sermons(SA.PrepareRequest(date=old_sunday.isoformat(), picks={"day": "장실목사\\낮.hwpx"}))
        check(bool(r3.day and r3.day.existing and r3.day.text == "예전 작업본"), "예전 이름 작업본을 그대로 씀")
        check(bool(r3.day and any("예전 이름" in n for n in r3.day.notes)), "예전 이름 안내 notes")
        check(len(list(old_folder.iterdir())) == 2, "예전 주 폴더에 새 파일 안 만듦")
        _, w_old = SA._work_file(old_sunday.isoformat(), "day")
        check(w_old.name == "우리가 낙심하지^말아야 하는 이유.hwpx", "_work_file이 예전 이름 찾음(_원본 아님)")
    finally:
        settings.sermon_video_root, SA._outline_fields, SF.resolve_source_root = real  # type: ignore[assignment]


def test_reference() -> None:
    print("[참조구절 '편']")
    cases = {"시편 90편 4절": ("시", 90, 4, 4), "시 90편 4~6절": ("시", 90, 4, 6), "시편 23편": ("시", 23, 1, 6),
             "시편90편4절": ("시", 90, 4, 4), "고린도후서 12장 9절": ("고후", 12, 9, 9),
             "예레미야 1장 6~7절": ("렘", 1, 6, 7), "시편 1:1-3": ("시", 1, 1, 3), "요 3:16": ("요", 3, 16, 16)}
    for ref, want in cases.items():
        try:
            p = S.parse_reference(ref)
            got = (p.abbr, p.chapter, p.verse_start, p.verse_end)
        except S.ScriptureError as exc:
            got = str(exc)  # type: ignore[assignment]
        check(got == want, f"{ref} → {got}")
    verses = W._lookup("시 90편 4~6절".partition("::")[0].strip())
    check([v.verse for v in verses] == [4, 5, 6], "예배 PPT 참조 조회(_lookup) 시 90편 4~6절 → 3절")


def test_caret() -> None:
    print("[설교 제목 '^']")
    t = "우리가 낙심하지 ^ 말아야 하는 이유"
    check(W.title_one_line(t) == "우리가 낙심하지 말아야 하는 이유", "설교목차 머리: 띄어쓰기")
    check(W.break_title(t, 11) == "우리가 낙심하지\v말아야 하는 이유", "예배 PPT 제목: '^' 자리에서 \\v 줄바꿈")
    check(W.break_title("짧은 제목^둘", 30) == "짧은 제목\v둘", "글자 수와 상관없이 '^'에서 줄바꿈")
    check(W.break_title("우리가 낙심하지 말아야 하는 이유", 11) == "우리가 낙심하지\v말아야 하는 이유",
          "'^' 없으면 예전처럼 글자 수로 나눔")
    check(W.break_title("짧은 제목", 11) == "짧은 제목", "짧으면 한 줄")
    values, _ = OT.build_values("praise", {"R_B_설교제목": "우리가 낙심하지^말아야 하는 이유", "R_B_본문": "고린도후서 4장 16~18절"})
    check(values["설교제목"] == "우리가 낙심하지 말아야 하는 이유", "OBS 자막: 띄어쓰기")
    text, n = ST.title_text("우리가 낙심하지^말아야 하는 이유", 14)
    check((text, n) == ("우리가 낙심하지\r말아야 하는 이유", 2), "설교 타이틀 JPG: '^'에서 줄바꿈")


class FakeChars:
    def __init__(self, tr: "FakeTR", start: int, length: int) -> None:
        self.tr, self.start, self.length = tr, start, length

    @property
    def Text(self) -> str:  # noqa: N802
        return self.tr.Text[self.start - 1:self.start - 1 + self.length]

    @Text.setter
    def Text(self, new: str) -> None:  # noqa: N802
        t = self.tr.Text
        self.tr.Text = t[:self.start - 1] + new + t[self.start - 1 + self.length:]


class FakeTR:
    """PowerPoint TextRange 흉내(Characters(start, len).Text만)."""

    def __init__(self, text: str) -> None:
        self.Text = text

    def Characters(self, start: int, length: int) -> FakeChars:  # noqa: N802
        return FakeChars(self, start, length)


def test_psalms_label() -> None:
    print("[시편 표시 '편']")
    lab = lambda ref: S.format_reference_label(S.lookup_verses(ref))  # noqa: E731
    check(lab("시편 90편 4절") == "시편 90편 4절", f"한 절 → {lab('시편 90편 4절')}")
    check(lab("시 23:1-6") == "시편 23편 1~6절", f"범위 → {lab('시 23:1-6')}")
    check(lab("고린도후서 12장 9절") == "고린도후서 12장 9절", "다른 책은 '장' 그대로")
    slides = S.build_slides("시편 90편 1~6절")
    check(all(" 90편 " in sl.reference_label for sl in slides), f"성경 슬라이드 제목 {[sl.reference_label for sl in slides]}")
    check(S.chapter_unit("시") == "편" and S.chapter_unit("시편") == "편" and S.chapter_unit("에스더") == "장",
          "chapter_unit: 시/시편 → 편, 에스더 → 장")
    try:
        S.parse_reference("시편 151편 1절")
        check(False, "시편 151편은 오류여야 함")
    except S.ScriptureError as exc:
        check("151편" in str(exc), f"오류 문구도 '편': {exc}")


def test_field_parsing() -> None:
    print("[본문 필드 '편']")
    for raw, label in {"시편 90편 1~6절": "시편 90편 1~6절", "시편90편 1~6절": "시편 90편 1~6절",
                       "시 23편 1절": "시 23편 1절", "에스더 2장 1~7절": "에스더 2장 1~7절",
                       "시편 90장 1~6절": "시편 90편 1~6절"}.items():
        r = S.find_text_reference(raw)
        check(bool(r and r.label == label), f"find_text_reference({raw!r}) → {r.label if r else None}")
    check(ST.reference_text("시편 90편 1~6절") == "시편 90편 1~6절", "타이틀 JPG 본문 글")
    values, warn = OT.build_values("day", {"R_A_설교제목": "제목", "R_A_본문": "시편 90편 1~6절",
                                           "R_A_강해표시": "강해 (3)", "R_A_기도구분": "목양기도"})
    check(values["설교본문"].endswith("본문 : 시편 90편 1~6절"), f"OBS 설교본문: {values['설교본문']}")
    check(values["설교부제목"] == "주일낮예배 설교 | 시편 강해 (3)", f"OBS 부제목: {values['설교부제목']}")
    check(not any("본문" in w for w in warn), "OBS 본문 경고 없음")
    # 예배 PPT: 봉독·본문 슬라이드의 '책 N장 M절'을 책·번호·장|편·절만 바꾼다
    ref = S.find_text_reference("시편 90편 1~6절")
    assert ref is not None
    check(ref.compact == "시편90편1~6절", f"검증용 compact {ref.compact}")
    for before in ("성경봉독 에스더 2장 1~7절 (구약 745쪽)", "시편 23편 1~6절"):
        tr = FakeTR(before)
        got = W._ref_spans(tr.Text, ref)
        check(got is not None, f"슬라이드 글에서 위치 찾음: {before!r}")
        if got:
            W._replace_spans(tr, got[0])
            check("시편 90편 1~6절" in tr.Text, f"바꾼 글: {tr.Text!r}")
    tr = FakeTR("고린도후서 4장 16~18절")
    W._replace_spans(tr, W._ref_spans(tr.Text, ref)[0])  # type: ignore[index]
    tr2 = FakeTR(tr.Text)
    W._replace_spans(tr2, W._ref_spans(tr2.Text, S.find_text_reference("에스더 2장 1~7절"))[0])  # type: ignore[arg-type,index]
    check(tr2.Text == "에스더 2장 1~7절", f"시편 다음 주 다른 책이면 다시 '장': {tr2.Text!r}")
    check(bool(W.REF_RE.search("시편 90편 1절")), "예배 PPT 본문 슬라이드 찾기(REF_RE)가 '편' 제목도 앎")


def test_video_title() -> None:
    print("[설교 영상 글 제목 '^']")
    import importlib
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    up = importlib.import_module("upload_sermon_video")
    check(up.post_title("우리가 낙심하지^말아야 하는 이유") == "우리가 낙심하지 말아야 하는 이유", "'^' → 띄어쓰기")
    check(up.post_title("  누가 ^  이기는가  ") == "누가 이기는가", "앞뒤·겹친 공백 하나로")
    check(up.post_title("제목") == "제목", "'^' 없으면 그대로")


def main() -> int:
    tmp = Path(tempfile.mkdtemp(prefix="sermon_naming_"))
    try:
        test_names()
        test_find(tmp)
        test_prepare_upload(tmp)
        test_reference()
        test_caret()
        test_psalms_label()
        test_field_parsing()
        test_video_title()
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    print("결과:", "모두 통과" if ok else "실패 있음")
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
