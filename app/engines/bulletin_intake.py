"""주보 목차 입력 보조 — jubo 라이브러리를 앱에서 쓰기 좋게 감싼다.

- 지난주 완성 주보(`<연도 폴더>/YYYYMMDD-<호수>.hwpx`, 없으면 `.pdf`)에서 값 복원 + 이번주 제안값
- 1분 묵상 `말씀.txt` 해석 (jubo-intake SKILL.md §4-1 규칙)
- 스킬이 만든 `주보_메일머지필드.xlsx` 가져오기
- 필드 검증 (jubo.fields.validate + 기도자 규칙)

업무 규칙의 근거는 jubo-intake SKILL.md다. 경로는 모두 인자로 받는다.
이 모듈은 파일을 읽기만 하고 쓰지 않는다.
"""

from __future__ import annotations

import codecs
import re
import zipfile
from datetime import date, datetime, timedelta
from pathlib import Path

from pydantic import BaseModel, Field

from app.engines.jubo import fields as F
from app.engines.jubo import prev_bulletin, xlsx_io

ISSUE_FILE_RE = re.compile(r"(?P<ymd>\d{8})-(?P<no>\d{3,5})")
DATE_RE = re.compile(r"(\d{4})년\s*(\d{1,2})월\s*(\d{1,2})일")
PASTOR = "장 실 목사"          # SKILL.md §2
PASTORAL_PRAYER = "목양기도"   # SKILL.md §2: 차주기도 자리에 '목양기도' → 장 실 목사

# ──────────────────────────────────────────────────────────────
# 지난주 승계 규칙 (SKILL.md §1·§2·§3)
# ──────────────────────────────────────────────────────────────
# §1 "원고에 안 적힌 값(수요예배, 월 행사, 표어, 설교자 등)은 전부 지난주 것을 승계한다."
# §2 원고에 적히는 칸(낮예배: 경배찬송·교독문·찬송·기도자·본문+쪽수·강해/설교제목·봉헌찬송·차주기도자,
#    찬양예배: 찬송·기도자/차주기도자·본문+쪽수·설교제목)은 매주 새로 받으므로 비운다.
# 표어는 템플릿 고정 문구라 필드가 없다.
CARRY_FIELDS: tuple[str, ...] = (
    "R_A_설교자",      # §1 '설교자'
    "R_A_영광찬송",    # §2 원고 칸에 없음 (근거 약함 — 보고서 참조)
    "R_B_예배명", "R_B_인도설교", "R_B_인도자",   # §2 원고 칸에 없음
    *(f.name for f in F.FIELDS if f.group == "수요예배"),   # §1 '수요예배'
    *(f.name for f in F.FIELDS if f.group == "월행사"),     # §1 '월 행사'
)
# 여기 없는 필드는 지난주 값을 넘기지 않는다(제안값은 별도). 모르는 값은 비우는 쪽이 안전하다(§5).


# ──────────────────────────────────────────────────────────────
# 날짜
# ──────────────────────────────────────────────────────────────

def parse_korean_date(text: str) -> date | None:
    """'2026년 11월 15일' → date. 형식이 틀리거나 없는 날짜(2월 30일)면 None."""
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
# 기도자 규칙 (SKILL.md §2)
# ──────────────────────────────────────────────────────────────

def _nospace(text: str) -> str:
    return re.sub(r"\s+", "", text or "")


def is_pastor(name: str) -> bool:
    return _nospace(name) == _nospace(PASTOR)


def normalize_prayer_name(name: str) -> str:
    """'목양기도' 또는 띄어쓰기가 다른 '장실 목사' → '장 실 목사'. 그 외는 그대로."""
    if _nospace(name) == PASTORAL_PRAYER or is_pastor(name):
        return PASTOR
    return name


def prayer_kind(prayer: str) -> str:
    """기도자가 장 실 목사면 목양기도, 그 외(장로·안수집사·권사 등)는 대표기도."""
    return PASTORAL_PRAYER if is_pastor(prayer) else "대표기도"


def apply_prayer_rules(values: dict[str, str]) -> list[str]:
    """R_A_기도자·R_A_차주기도의 '목양기도' 표기를 바꾸고 기도 구분을 맞춘다. values를 고친다."""
    notes: list[str] = []
    for key in ("R_A_기도자", "R_A_차주기도"):
        cur = values.get(key, "")
        new = normalize_prayer_name(cur)
        if cur and new != cur:
            values[key] = new
            notes.append(f"{F.BY_NAME[key].label}: '{cur}' → '{new}'")
    if values.get("R_A_기도자"):
        kind = prayer_kind(values["R_A_기도자"])
        old = values.get("R_A_기도구분", "")
        if old != kind:
            values["R_A_기도구분"] = kind
            if old:
                notes.append(f"기도 구분 '{old}' → '{kind}'")
    return notes


# ──────────────────────────────────────────────────────────────
# 지난주 주보 찾기 / 읽기
# ──────────────────────────────────────────────────────────────

class BulletinFile(BaseModel):
    path: str
    issue_date: date
    issue_no: str
    kind: str = "hwpx"   # "hwpx" | "pdf"


def iter_bulletin_files(issues_root: str | Path, before: date | None = None,
                        today: date | None = None) -> list[BulletinFile]:
    """`<연도>/YYYYMMDD-<호수>.hwpx|pdf` 를 최신순으로. 같은 주보는 hwpx가 pdf보다 앞선다.

    before를 주면 그 날짜보다 앞선 파일만 본다(같은 주 주보를 지난주로 착각하지 않게).
    연도 폴더는 기준 연도와 그 전 해만 훑는다.
    """
    root = Path(issues_root)
    if not root.is_dir():
        return []
    ref = before or today or date.today()
    found: list[BulletinFile] = []
    for year in (ref.year, ref.year - 1):
        folder = root / str(year)
        if not folder.is_dir():
            continue
        for p in folder.iterdir():
            ext = p.suffix.lower()
            if ext not in (".hwpx", ".pdf") or not p.is_file():
                continue
            m = ISSUE_FILE_RE.fullmatch(p.stem)
            if not m:
                continue
            try:
                d = datetime.strptime(m["ymd"], "%Y%m%d").date()
            except ValueError:
                continue
            if before and d >= before:
                continue
            found.append(BulletinFile(path=str(p), issue_date=d, issue_no=m["no"], kind=ext[1:]))
    found.sort(key=lambda b: (b.issue_date, b.issue_no, b.kind == "hwpx"), reverse=True)
    return found


def find_latest_bulletin(issues_root: str | Path, before: date | None = None,
                         today: date | None = None) -> BulletinFile | None:
    """가장 최신 hwpx 완성본 (읽을 수 있는지는 보지 않는다)."""
    for b in iter_bulletin_files(issues_root, before, today):
        if b.kind == "hwpx":
            return b
    return None


def read_bulletin(b: BulletinFile) -> dict[str, str]:
    """hwpx는 누름틀에서 전체 값, pdf는 날짜·주차·호수·성경문제 호수만. 못 읽으면 ValueError."""
    try:
        if b.kind == "hwpx":
            vals = prev_bulletin.from_hwpx(b.path)
        else:
            vals = F.normalize(prev_bulletin.from_pdf(b.path))
    except (zipfile.BadZipFile, KeyError, OSError, ValueError) as exc:
        raise ValueError(f"{Path(b.path).name}: {exc or type(exc).__name__}") from exc
    except Exception as exc:  # lxml XMLSyntaxError, pypdf PdfReadError 등
        raise ValueError(f"{Path(b.path).name}: {type(exc).__name__} {exc}") from exc
    if not (vals.get("F_호수") or vals.get("F_날짜")):
        raise ValueError(f"{Path(b.path).name}: 날짜·호수를 읽지 못했습니다 (손상됐거나 동기화 중일 수 있음)")
    return vals


class PreviousBulletin(BaseModel):
    file: BulletinFile
    values: dict[str, str]
    skipped: list[str] = Field(default_factory=list)   # 못 읽고 건너뛴 파일과 이유


def load_previous(issues_root: str | Path, before: date | None = None,
                  today: date | None = None) -> PreviousBulletin | None:
    """읽을 수 있는 가장 최신 주보. 손상된 파일은 건너뛰고 그 전 파일(또는 같은 호 pdf)로 넘어간다."""
    skipped: list[str] = []
    for b in iter_bulletin_files(issues_root, before, today):
        try:
            return PreviousBulletin(file=b, values=read_bulletin(b), skipped=skipped)
        except ValueError as exc:
            skipped.append(str(exc))
    return None


# ──────────────────────────────────────────────────────────────
# 지난주 불러오기
# ──────────────────────────────────────────────────────────────

class PrefillResult(BaseModel):
    source: str
    source_kind: str
    source_date: date
    fields: dict[str, str]
    restored_count: int
    carried: list[str] = Field(default_factory=list)     # 지난주 값을 그대로 넘긴 필드
    suggested: list[str] = Field(default_factory=list)   # 계산해서 채운 필드(+1, 기도자 승계 등)
    cleared: list[str] = Field(default_factory=list)     # 매주 바뀌어 일부러 비운 필드
    unrestored: list[str] = Field(default_factory=list)  # 지난주 파일에서 값이 안 나온 필드(실측)
    empty_fields: list[str] = Field(default_factory=list)
    skipped: list[str] = Field(default_factory=list)
    notes: list[str] = Field(default_factory=list)


_QUOTE_NO_RE = re.compile(r"^\s*(\d+)\s*\.")


def suggest_from_previous(prev: dict[str, str], prev_date: date) -> tuple[dict[str, str], list[str]]:
    """이번주 제안값. SKILL §1(--suggest)·§2(기도자)·§3(인용글 번호)."""
    notes: list[str] = []
    s = prev_bulletin.next_issue(prev)
    # 날짜는 '지난 주보 날짜 다음 주일' (지난 주보가 주일이면 next_issue의 +7일과 같다)
    s["F_날짜"] = format_korean_date(next_sunday_after(parse_korean_date(prev.get("F_날짜", "")) or prev_date))
    # 기도자는 지난주 '차주기도'에서만 넘긴다. 없으면 비운다(지난주 기도자를 다시 쓰지 않는다).
    for cur_key, prev_key in (("R_A_기도자", "R_A_차주기도"), ("R_B_기도자", "R_B_차주기도")):
        if not prev.get(prev_key):
            s.pop(cur_key, None)
            notes.append(f"지난주 주보에서 '{F.BY_NAME[prev_key].label}'를 읽지 못해 "
                         f"{F.BY_NAME[cur_key].group} 기도자는 비워 두었습니다.")
    if m := _QUOTE_NO_RE.match(prev.get("F_인용글_제목", "")):
        s["F_인용글_제목"] = f"{int(m.group(1)) + 1}. "
    elif prev.get("F_인용글_제목"):
        notes.append("지난주 인용글 제목에서 번호를 읽지 못했습니다.")
    return s, notes


def prefill_from_previous(prev_b: PreviousBulletin) -> PrefillResult:
    prev = prev_b.values
    b = prev_b.file
    suggestion, notes = suggest_from_previous(prev, b.issue_date)

    values = F.empty_values()
    carried: list[str] = []
    for k in CARRY_FIELDS:
        if prev.get(k):
            values[k] = prev[k]
            carried.append(k)
    values.update(suggestion)
    prayer_notes = apply_prayer_rules(values)
    if prayer_notes:
        notes.append("기도자 규칙 적용: " + ", ".join(prayer_notes))
    suggested = sorted(set(suggestion) | ({"R_A_기도구분"} if values.get("R_A_기도구분") else set()))

    cleared = [k for k in F.FIELD_NAMES if k not in carried and k not in suggested and prev.get(k)]
    unrestored = [f.name for f in F.FIELDS if f.in_template and not prev.get(f.name)]
    if b.kind == "pdf":
        notes.append("hwpx가 없어 PDF에서 날짜·주차·호수·성경문제 호수만 읽었습니다. 나머지는 직접 입력해 주세요.")
    if prev_b.skipped:
        notes.append("읽지 못해 건너뛴 파일: " + "; ".join(prev_b.skipped))
    d = parse_korean_date(values["F_날짜"])
    if d and values.get("R_행사월") and values["R_행사월"] != f"{d.month}월":
        notes.append(f"월이 바뀌었습니다({values['R_행사월']} → {d.month}월). 월 행사를 새로 입력해 주세요.")

    empty = [k for k, v in values.items() if not v and F.BY_NAME[k].in_template]
    return PrefillResult(
        source=b.path, source_kind=b.kind, source_date=b.issue_date,
        fields=values,
        restored_count=sum(1 for v in prev.values() if v),
        carried=carried, suggested=suggested, cleared=cleared,
        unrestored=unrestored, empty_fields=empty,
        skipped=prev_b.skipped, notes=notes,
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
    - mismatch  : for: 가 다른 주일 → 넣지 않음
    - no_header : for:/--- 머리말이 없는 옛 형식 → 날짜를 확인할 수 없어 확인 필요
    - empty     : 본문이 비어 있음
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
    if raw.startswith((codecs.BOM_UTF16_LE, codecs.BOM_UTF16_BE)):
        return raw.decode("utf-16")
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


def check_meditation_image(path_text: str, folder: str | Path) -> Path:
    """목차 meta에 저장할 그림 경로 검증. 1분 묵상 폴더 바로 안의 그림 파일이어야 한다."""
    folder = Path(folder).resolve()
    p = Path(path_text).resolve()
    if p.suffix.lower() not in IMAGE_EXTS:
        raise ValueError(f"1분 묵상 그림은 {', '.join(IMAGE_EXTS)} 파일만 쓸 수 있습니다: {path_text}")
    if p.parent != folder:
        raise ValueError(f"1분 묵상 그림은 '{folder}' 폴더 안의 파일이어야 합니다: {path_text}")
    if not p.is_file():
        raise ValueError(f"1분 묵상 그림 파일이 없습니다: {path_text}")
    return p


def load_meditation(folder: str | Path, sunday: date,
                    now: datetime | None = None,
                    filename: str = "말씀.txt") -> MeditationResult:
    folder = Path(folder)
    path = folder / filename
    yymmdd = sunday.strftime("%y%m%d")
    if not path.is_file():
        raise FileNotFoundError(f"1분 묵상 파일이 없습니다: {path}")

    header, values = parse_meditation_text(_read_text(path))
    mtime = datetime.fromtimestamp(path.stat().st_mtime)
    for_val = header.get("for", "")
    res = MeditationResult(
        status="ok", message="", file=str(path), for_date=for_val,
        updated=header.get("updated", ""), source_url=header.get("source", ""),
        fields=values, image_candidates=find_meditation_images(folder, for_val or yymmdd),
        file_modified=mtime.strftime("%Y-%m-%d %H:%M"),
    )
    if not values:
        res.status, res.message = "empty", f"말씀.txt에 말씀 본문이 없습니다: {path}"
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
    missing_columns: list[str] = Field(default_factory=list)
    unknown_columns: list[str] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)


def import_fields_xlsx(path: str | Path) -> XlsxImportResult:
    """편집/주보_메일머지필드.xlsx → 필드값. 빠진 열·빈 시트·여러 행은 경고로 알린다."""
    from openpyxl import load_workbook

    path = Path(path)
    if not path.is_file():
        raise FileNotFoundError(f"주보 메일머지 필드 xlsx가 없습니다: {path}")

    warnings: list[str] = []
    wb = load_workbook(path, read_only=True, data_only=True)
    try:
        ws = wb[xlsx_io.DATA_SHEET] if xlsx_io.DATA_SHEET in wb.sheetnames else wb.worksheets[0]
        rows = list(ws.iter_rows(values_only=True))
    finally:
        wb.close()

    header = [str(c).strip() for c in (rows[0] if rows else ()) if c not in (None, "")]
    if not header:
        warnings.append(f"'{ws.title}' 시트 1행에 필드명이 없습니다 (빈 시트).")
        values: dict[str, str] = {}
    else:
        values = {k: v for k, v in xlsx_io.read(path).items() if k in header}
        if len(rows) < 2 or not any(c not in (None, "") for c in rows[1]):
            warnings.append(f"'{ws.title}' 시트 2행(값)이 비어 있습니다.")
        extra = [r for r in rows[2:] if any(c not in (None, "") for c in r)]
        if extra:
            warnings.append(f"데이터 시트에 값 행이 {len(extra) + 1}개 있습니다. 2행만 가져왔습니다 "
                            "(한글 메일머지는 행마다 주보를 따로 만듭니다).")

    missing = [k for k in F.FIELD_NAMES if k not in header]
    if header and missing:
        warnings.append(f"xlsx에 없는 열 {len(missing)}개: {', '.join(missing)}")
    unknown = [k for k in header if k not in F.BY_NAME]

    fields = {k: v for k, v in values.items() if k in F.BY_NAME}
    prayer_notes = apply_prayer_rules(fields) if fields else []
    if prayer_notes:
        warnings.append("기도자 규칙 적용: " + ", ".join(prayer_notes))
    mtime = datetime.fromtimestamp(path.stat().st_mtime).strftime("%Y-%m-%d %H:%M")
    return XlsxImportResult(file=str(path), file_modified=mtime, fields=fields,
                            missing_columns=missing, unknown_columns=unknown, warnings=warnings)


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


def _extra_issues(v: dict[str, str]) -> list[F.Issue]:
    out: list[F.Issue] = []
    date_text = v.get("F_날짜", "")
    if date_text:
        d = parse_korean_date(date_text)
        if not d:
            out.append(F.Issue("error", "F_날짜", f"'YYYY년 M월 D일' 형식의 실제 날짜가 아닙니다 (현재: {date_text!r})"))
        else:
            if d.weekday() != 6:
                out.append(F.Issue("warn", "F_날짜", f"{date_text}은(는) 주일이 아닙니다"))
            month = v.get("R_행사월", "")
            if month and month != f"{d.month}월":
                out.append(F.Issue("warn", "R_행사월", f"주보는 {d.month}월인데 월 행사는 {month}입니다"))
    for key in ("R_A_기도자", "R_A_차주기도"):
        if _nospace(v.get(key, "")) == PASTORAL_PRAYER:
            out.append(F.Issue("warn", key, f"'{PASTORAL_PRAYER}'는 '{PASTOR}'로 적습니다"))
    if v.get("R_A_기도자") and v.get("R_A_기도구분"):
        kind = prayer_kind(normalize_prayer_name(v["R_A_기도자"]))
        if v["R_A_기도구분"] != kind:
            out.append(F.Issue("warn", "R_A_기도구분",
                               f"기도자가 {v['R_A_기도자']!r}이면 기도 구분은 '{kind}'입니다"))
    for cur, nxt, label in (("R_A_기도자", "R_A_차주기도", "주일낮예배"),
                            ("R_B_기도자", "R_B_차주기도", "주일찬양예배")):
        a, b = _nospace(normalize_prayer_name(v.get(cur, ""))), _nospace(normalize_prayer_name(v.get(nxt, "")))
        if a and a == b:
            out.append(F.Issue("warn", nxt, f"{label} 이번 주 기도자와 다음 주 기도자가 같습니다 ({v.get(cur)!r})"))
    return out


def validate_values(values: dict[str, str],
                    prev: PreviousBulletin | None = None,
                    birthday: bool = False) -> ValidationResult:
    v = {k: val for k, val in values.items() if k in F.BY_NAME}
    issues = F.validate(v, prev=prev.values if prev else None, birthday=birthday)
    issues.extend(_extra_issues(F.normalize(v)))
    return ValidationResult(
        ok=not F.has_errors(issues),
        issues=[ValidationIssue(level=i.level, field=i.field, message=i.message) for i in issues],
        prev_source=prev.file.path if prev else "",
    )
