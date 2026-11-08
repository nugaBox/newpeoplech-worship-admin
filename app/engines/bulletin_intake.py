"""주보 목차 입력 보조 — jubo 라이브러리를 앱에서 쓰기 좋게 감싼다.

- 지난주 완성 주보(`<연도 폴더>/YYYYMMDD-<호수>.hwpx`)에서 값 복원 + 이번주 제안값
- 1분 묵상 `말씀.txt` 해석 (jubo-intake SKILL.md §4-1 규칙)
- 스킬이 만든 `주보_메일머지필드.xlsx` 가져오기
- 필드 검증 (jubo.fields.validate)

경로는 모두 인자로 받는다. 이 모듈은 파일을 읽기만 하고 쓰지 않는다.
"""

from __future__ import annotations

import re
from datetime import date, datetime, timedelta
from pathlib import Path

from pydantic import BaseModel, Field

from app.engines.jubo import fields as F
from app.engines.jubo import prev_bulletin, xlsx_io

# 한글 메일머지가 누름틀을 지워 지난주 hwpx에서 복원되지 않는 것으로 관측된 필드
# (jubo-intake SKILL.md §5)
KNOWN_UNRESTORABLE: tuple[str, ...] = (
    "R_묵상말씀", "R_묵상본문", "R_행사4주", "R_A_차주기도", "F_인용글_내용",
)

ISSUE_FILE_RE = re.compile(r"(?P<ymd>\d{8})-(?P<no>\d{3,5})")
DATE_RE = re.compile(r"(\d{4})년\s*(\d{1,2})월\s*(\d{1,2})일")
PASTOR = "장 실 목사"  # SKILL.md §2: 기도자가 목사면 '목양기도', 그 외 '대표기도'


# ──────────────────────────────────────────────────────────────
# 날짜
# ──────────────────────────────────────────────────────────────

def parse_korean_date(text: str) -> date | None:
    """'2026년 11월 15일' → date. 실패하면 None."""
    m = DATE_RE.search(text or "")
    if not m:
        return None
    try:
        return date(*(int(x) for x in m.groups()))
    except ValueError:
        return None


def format_korean_date(d: date) -> str:
    return f"{d.year}년 {d.month}월 {d.day}일"


def next_sunday_after(d: date) -> date:
    """d 다음에 오는 주일 (d가 주일이면 7일 뒤)."""
    days = (6 - d.weekday()) % 7 or 7
    return d + timedelta(days=days)


# ──────────────────────────────────────────────────────────────
# 지난주 주보
# ──────────────────────────────────────────────────────────────

class BulletinFile(BaseModel):
    path: str
    issue_date: date
    issue_no: str


def find_latest_bulletin(issues_root: str | Path,
                         before: date | None = None,
                         today: date | None = None) -> BulletinFile | None:
    """`■ 새백성교회보/<연도>/YYYYMMDD-<호수>.hwpx` 중 가장 최신 파일.

    before를 주면 그 날짜보다 앞선 파일만 본다(같은 주 주보를 지난주로 착각하지 않게).
    연도 폴더는 기준 연도와 그 전 해만 훑는다.
    """
    root = Path(issues_root)
    if not root.is_dir():
        return None
    ref = before or today or date.today()
    best: BulletinFile | None = None
    for year in (ref.year, ref.year - 1):
        folder = root / str(year)
        if not folder.is_dir():
            continue
        for p in folder.glob("*.hwpx"):
            m = ISSUE_FILE_RE.fullmatch(p.stem)
            if not m:
                continue
            try:
                d = datetime.strptime(m["ymd"], "%Y%m%d").date()
            except ValueError:
                continue
            if before and d >= before:
                continue
            if best is None or (d, p.name) > (best.issue_date, Path(best.path).name):
                best = BulletinFile(path=str(p), issue_date=d, issue_no=m["no"])
    return best


class PrefillResult(BaseModel):
    source: str
    source_date: date
    fields: dict[str, str]
    restored_count: int
    empty_fields: list[str] = Field(default_factory=list)
    known_unrestorable: list[str] = Field(default_factory=list)
    suggested: list[str] = Field(default_factory=list)
    notes: list[str] = Field(default_factory=list)


def prayer_kind(prayer: str) -> str:
    """SKILL.md §2: 기도자가 '장 실 목사'면 목양기도, 그 외는 대표기도."""
    return "목양기도" if prayer.strip() == PASTOR else "대표기도"


def prefill_from_previous(bulletin: BulletinFile) -> PrefillResult:
    """지난주 완성 hwpx에서 값을 복원하고 `--suggest` 제안값을 덮는다."""
    prev = prev_bulletin.from_hwpx(bulletin.path)
    restored = sum(1 for v in prev.values() if v)
    suggestion = prev_bulletin.next_issue(prev)
    # 날짜는 '지난 주보 날짜 다음 주일'로 계산 (지난 주보가 주일이면 next_issue와 같다)
    prev_date = parse_korean_date(prev.get("F_날짜", "")) or bulletin.issue_date
    suggestion["F_날짜"] = format_korean_date(next_sunday_after(prev_date))
    values = {**prev, **suggestion}

    notes: list[str] = []
    if "R_A_기도자" in suggestion and values.get("R_A_기도자"):
        kind = prayer_kind(values["R_A_기도자"])
        if kind != values.get("R_A_기도구분"):
            values["R_A_기도구분"] = kind
            suggestion["R_A_기도구분"] = kind
            notes.append(f"기도자가 바뀌어 기도 구분을 '{kind}'(으)로 맞췄습니다.")
    else:
        notes.append("지난주 주보에서 '차주 대표기도자'를 읽지 못해 낮예배 기도자는 지난주 값입니다. "
                     "원고로 확인해 주세요.")

    empty = [k for k, v in values.items()
             if not v and k in F.BY_NAME and F.BY_NAME[k].in_template]
    return PrefillResult(
        source=bulletin.path,
        source_date=bulletin.issue_date,
        fields=values,
        restored_count=restored,
        empty_fields=empty,
        known_unrestorable=list(KNOWN_UNRESTORABLE),
        suggested=sorted(suggestion),
        notes=notes,
    )


# ──────────────────────────────────────────────────────────────
# 1분 묵상 (말씀.txt)
# ──────────────────────────────────────────────────────────────

_AMEN_RE = re.compile(r"^\s*아멘\s*[.!。]?\s*$")
IMAGE_EXTS: tuple[str, ...] = (".png", ".jpg", ".jpeg")


class MeditationResult(BaseModel):
    """status
    - ok        : for: 가 주일과 같음 → 그대로 사용
    - stale     : for: 는 맞지만 updated: 가 7일 넘게 지남 → 사용하되 확인
    - mismatch  : for: 가 다른 주일 → 값은 참고로만, 기본은 비워 둠
    - no_header : for:/--- 머리말이 없는 옛 형식 → 날짜를 확인할 수 없어 확인 필요
    """
    status: str
    message: str
    file: str
    for_date: str = ""
    updated: str = ""
    source_url: str = ""
    fields: dict[str, str] = Field(default_factory=dict)
    image_candidates: list[str] = Field(default_factory=list)
    file_modified: str = ""


def _read_text(path: Path) -> str:
    raw = path.read_bytes()
    for enc in ("utf-8-sig", "cp949"):
        try:
            return raw.decode(enc)
        except UnicodeDecodeError:
            continue
    return raw.decode("utf-8", "replace")


def parse_meditation_text(text: str) -> tuple[dict[str, str], dict[str, str]]:
    """말씀.txt → (머리말 dict, 필드 dict). 머리말이 없으면 첫 번째 dict는 비어 있다."""
    lines = text.replace("\r\n", "\n").replace("\r", "\n").split("\n")
    header: dict[str, str] = {}
    body = lines
    if any(l.strip() == "---" for l in lines):
        cut = next(i for i, l in enumerate(lines) if l.strip() == "---")
        for l in lines[:cut]:
            if ":" in l:
                k, v = l.split(":", 1)
                header[k.strip().lower()] = v.strip()
        body = lines[cut + 1:]
    body = [l.strip() for l in body if l.strip() and not _AMEN_RE.match(l)]
    if not body:
        return header, {}
    return header, {
        "R_묵상본문": body[-1],
        "R_묵상말씀": F.LINE_BREAK.join(body[:-1]),
    }


def find_meditation_images(folder: str | Path, yymmdd: str) -> list[str]:
    folder = Path(folder)
    if not folder.is_dir():
        return []
    return [str(folder / f"{yymmdd}{ext}") for ext in IMAGE_EXTS
            if (folder / f"{yymmdd}{ext}").is_file()]


def load_meditation(folder: str | Path, sunday: date,
                    now: datetime | None = None,
                    filename: str = "말씀.txt") -> MeditationResult:
    folder = Path(folder)
    path = folder / filename
    yymmdd = sunday.strftime("%y%m%d")
    if not path.is_file():
        raise FileNotFoundError(f"1분 묵상 파일이 없습니다: {path}")

    text = _read_text(path)
    header, values = parse_meditation_text(text)
    mtime = datetime.fromtimestamp(path.stat().st_mtime)
    for_val = header.get("for", "")
    images = find_meditation_images(folder, for_val or yymmdd)
    res = MeditationResult(
        status="ok", message="", file=str(path), for_date=for_val,
        updated=header.get("updated", ""), source_url=header.get("source", ""),
        fields=values, image_candidates=images,
        file_modified=mtime.strftime("%Y-%m-%d %H:%M"),
    )
    if not values:
        res.status, res.message = "mismatch", f"말씀.txt에 본문이 없습니다: {path}"
        return res

    if not header:
        res.status = "no_header"
        res.message = (f"말씀.txt에 'for:' 날짜 머리말이 없어 {yymmdd} 주일용인지 확인할 수 없습니다 "
                       f"(파일 수정 {res.file_modified}). 내용을 보고 넣을지 결정해 주세요.")
        return res
    if for_val != yymmdd:
        res.status = "mismatch"
        res.message = (f"말씀.txt는 {for_val or '(날짜 없음)'} 주일용입니다. "
                       f"이번 주보 주일은 {yymmdd}이라 넣지 않습니다.")
        return res

    now = now or datetime.now()
    updated_dt = _parse_updated(res.updated)
    if updated_dt and (now - updated_dt) > timedelta(days=7):
        res.status = "stale"
        res.message = (f"말씀.txt의 갱신 시각({res.updated})이 7일 넘게 지났습니다. "
                       "이번 주 말씀이 맞는지 확인해 주세요.")
        return res
    res.message = f"{yymmdd} 주일 1분 묵상을 불러왔습니다."
    return res


def _parse_updated(text: str) -> datetime | None:
    m = re.match(r"\s*(\d{4}-\d{2}-\d{2})(?:[ T](\d{1,2}:\d{2}))?", text or "")
    if not m:
        return None
    try:
        return datetime.strptime(f"{m[1]} {m[2] or '00:00'}", "%Y-%m-%d %H:%M")
    except ValueError:
        return None


# ──────────────────────────────────────────────────────────────
# xlsx 가져오기
# ──────────────────────────────────────────────────────────────

class XlsxImportResult(BaseModel):
    file: str
    file_modified: str
    fields: dict[str, str]
    unknown_columns: list[str] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)


def import_fields_xlsx(path: str | Path) -> XlsxImportResult:
    from openpyxl import load_workbook

    path = Path(path)
    if not path.is_file():
        raise FileNotFoundError(f"주보 메일머지 필드 xlsx가 없습니다: {path}")
    values = xlsx_io.read(path)

    warnings: list[str] = []
    wb = load_workbook(path, read_only=True, data_only=True)
    try:
        ws = wb[xlsx_io.DATA_SHEET] if xlsx_io.DATA_SHEET in wb.sheetnames else wb.worksheets[0]
        rows = [r for r in ws.iter_rows(min_row=3, values_only=True)
                if any(c not in (None, "") for c in r)]
        if rows:
            warnings.append(f"데이터 시트에 값 행이 {len(rows) + 1}개 있습니다. 2행만 가져왔습니다 "
                            "(한글 메일머지는 행마다 주보를 따로 만듭니다).")
    finally:
        wb.close()

    unknown = [k for k in values if k not in F.BY_NAME]
    missing = [k for k in F.FIELD_NAMES if k not in values]
    if missing:
        warnings.append(f"xlsx에 없는 필드 {len(missing)}개: {', '.join(missing)}")
    mtime = datetime.fromtimestamp(path.stat().st_mtime).strftime("%Y-%m-%d %H:%M")
    return XlsxImportResult(
        file=str(path), file_modified=mtime,
        fields={k: v for k, v in values.items() if k in F.BY_NAME},
        unknown_columns=unknown, warnings=warnings,
    )


# ──────────────────────────────────────────────────────────────
# 검증
# ──────────────────────────────────────────────────────────────

class ValidationIssue(BaseModel):
    level: str
    field: str
    message: str


class ValidationResult(BaseModel):
    ok: bool
    issues: list[ValidationIssue]
    prev_source: str = ""


def validate_values(values: dict[str, str],
                    prev_bulletin_file: BulletinFile | None = None,
                    birthday: bool = False) -> ValidationResult:
    prev = prev_bulletin.from_hwpx(prev_bulletin_file.path) if prev_bulletin_file else None
    issues = F.validate({k: v for k, v in values.items() if k in F.BY_NAME},
                        prev=prev, birthday=birthday)
    return ValidationResult(
        ok=not F.has_errors(issues),
        issues=[ValidationIssue(level=i.level, field=i.field, message=i.message) for i in issues],
        prev_source=prev_bulletin_file.path if prev_bulletin_file else "",
    )
