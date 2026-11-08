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

#   YYYYMMDD-<호수>.hwpx  (한글에서 최종 수정한 완성본)
#   YYYYMMDD-<호수>-vN.hwpx (주보 생성 기능이 같은 이름을 피해 만든 사본)
ISSUE_FILE_RE = re.compile(r"(?P<ymd>\d{8})-(?P<no>\d{3,5})(?:-v(?P<ver>\d+))?")
DATE_RE = re.compile(r"(\d{4})년\s*(\d{1,2})월\s*(\d{1,2})일")
PASTOR = "장 실 목사"          # SKILL.md §2
PASTORAL_PRAYER = "목양기도"   # SKILL.md §2: 차주기도 자리에 '목양기도' → 장 실 목사
DEVOTION = "헌신예배"          # 찬양예배 차주기도 자리에 '○○회 헌신예배'가 오면 그 주는 헌신예배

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
    "R_B_예배명", "R_B_인도설교", "R_B_인도자",   # §2 원고 칸에 없음 (헌신예배 주는 예외)
    *(f.name for f in F.FIELDS if f.group == "수요예배"),   # §1 '수요예배' (실제로는 1~3주마다 바뀜)
    *(f.name for f in F.FIELDS if f.group == "월행사"),     # §1 '월 행사'
)
# 여기 없는 필드는 지난주 값을 넘기지 않는다(제안값은 별도). 모르는 값은 비우는 쪽이 안전하다(§5).
PRAISE_HEADER_FIELDS: tuple[str, ...] = ("R_B_예배명", "R_B_인도설교", "R_B_인도자")
# 지난주 값에서 '계산'하는 칸. 제안하지 못했을 때도 '비움'이 아니라 '제안 안 함'으로 보낸다
# (화면이 사용자가 직접 넣은 이번 주 날짜·호수 등을 지우지 않도록).
SUGGEST_KEYS: tuple[str, ...] = ("F_날짜", "F_주차", "F_호수", "R_문제호수",
                                 "R_A_기도자", "R_A_기도구분", "R_B_기도자", "F_인용글_제목")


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


def church_week_no(d: date) -> int:
    """주보 주차 = 그해 n번째 주일. ISO 주차가 아니다.

    실측(주보 PDF): 2021-01-03=1(ISO 53), 2022-01-02=1(ISO 52), 2021-12-26=52(ISO 51),
    2025-12-28=52, 2026-01-04=1, 2026-11-01=44, 2026-11-08=45.
    """
    return (d.timetuple().tm_yday - 1) // 7 + 1


# ──────────────────────────────────────────────────────────────
# 기도자 규칙 (SKILL.md §2)
# ──────────────────────────────────────────────────────────────

def _nospace(text: str) -> str:
    return re.sub(r"\s+", "", text or "")


def is_pastor(name: str) -> bool:
    return _nospace(name) == _nospace(PASTOR)


def is_devotion(text: str) -> bool:
    return DEVOTION in _nospace(text)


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
    version: int = 0     # -vN 사본이면 N, 기본 파일이면 0


def iter_bulletin_files(issues_root: str | Path, before: date | None = None,
                        today: date | None = None) -> list[BulletinFile]:
    """`<연도>/YYYYMMDD-<호수>[-vN].hwpx|pdf` 를 우선순위대로.

    - 날짜·호수가 최신인 것부터
    - 같은 호수 안에서는 hwpx → pdf, 각각 기본 파일 → 가장 높은 -vN 순
      (기본 파일이 사용자가 한글에서 최종 수정한 완성본이다)
    - before를 주면 그 날짜보다 앞선 파일만, 주지 않으면 오늘보다 미래인 파일은 뺀다
    - 연도 폴더는 기준 연도와 그 전 해만 훑는다
    """
    root = Path(issues_root)
    if not root.is_dir():
        return []
    today = today or date.today()
    ref = before or today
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
            if (before and d >= before) or (not before and d > today):
                continue
            found.append(BulletinFile(path=str(p), issue_date=d, issue_no=m["no"], kind=ext[1:],
                                      version=int(m["ver"] or 0)))
    found.sort(key=lambda b: (b.issue_date, int(b.issue_no), b.kind == "hwpx", b.version == 0, b.version),
               reverse=True)
    return found


def find_latest_bulletin(issues_root: str | Path, before: date | None = None,
                         today: date | None = None) -> BulletinFile | None:
    """가장 우선인 hwpx (읽을 수 있는지는 보지 않는다)."""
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
    skipped: list[str] = Field(default_factory=list)    # 못 읽고 건너뛴 파일과 이유
    warnings: list[str] = Field(default_factory=list)   # 파일명·내용 불일치, 같은 날짜 다른 호수 등

    @property
    def content_date(self) -> date:
        """주보 안의 F_날짜 (못 읽으면 파일명 날짜)."""
        return parse_korean_date(self.values.get("F_날짜", "")) or self.file.issue_date


def _file_warnings(b: BulletinFile, vals: dict[str, str], all_files: list[BulletinFile]) -> list[str]:
    out: list[str] = []
    name = Path(b.path).name
    nos = sorted({int(x.issue_no) for x in all_files if x.issue_date == b.issue_date})
    if len(nos) > 1:
        out.append(f"{b.issue_date} 날짜에 호수가 다른 주보 파일이 있습니다: {', '.join(map(str, nos))}호")
    content_no = vals.get("F_호수", "")
    if content_no.isdigit() and int(content_no) != int(b.issue_no):
        out.append(f"{name}: 파일명은 {int(b.issue_no)}호인데 내용은 {content_no}호입니다")
    content_d = parse_korean_date(vals.get("F_날짜", ""))
    if content_d and content_d != b.issue_date:
        out.append(f"{name}: 파일명 날짜는 {b.issue_date}인데 내용은 {content_d}입니다")
    if b.version:
        out.append(f"{name}: 기본 파일이 없거나 읽지 못해 -v{b.version} 사본을 썼습니다")
    return out


def load_previous(issues_root: str | Path, before: date | None = None,
                  today: date | None = None) -> PreviousBulletin | None:
    """읽을 수 있는 가장 우선인 주보. 손상된 파일은 건너뛰고 같은 호의 다른 파일이나 그 전 주보로 넘어간다."""
    files = iter_bulletin_files(issues_root, before, today)
    skipped: list[str] = []
    for b in files:
        try:
            vals = read_bulletin(b)
        except ValueError as exc:
            skipped.append(str(exc))
            continue
        return PreviousBulletin(file=b, values=vals, skipped=skipped,
                                warnings=_file_warnings(b, vals, files))
    return None


def is_consecutive(prev_b: PreviousBulletin, target: date | None) -> bool:
    """이번 주(target)가 지난 주보 바로 다음 주일인가. target이 없으면 그렇다고 본다."""
    return target is None or next_sunday_after(prev_b.content_date) == target


# ──────────────────────────────────────────────────────────────
# 지난주 불러오기
# ──────────────────────────────────────────────────────────────

class PrefillResult(BaseModel):
    source: str
    source_kind: str
    source_date: date
    consecutive: bool = True
    fields: dict[str, str]
    restored_count: int
    carried: list[str] = Field(default_factory=list)     # 지난주 값을 그대로 넘긴 필드
    suggested: list[str] = Field(default_factory=list)   # 계산해서 채운 필드(+1, 기도자 승계 등)
    cleared: list[str] = Field(default_factory=list)     # 매주 바뀌어 일부러 비운 필드 (지난주 값이 있었음)
    previous_values: dict[str, str] = Field(default_factory=dict)  # cleared 칸의 지난주 값 (화면 비교용)
    not_suggested: list[str] = Field(default_factory=list)  # 계산할 수 없어 제안하지 않은 칸 — 화면은 비우지 않는다
    unrestored: list[str] = Field(default_factory=list)  # 지난주 파일에서 값이 안 나온 필드(실측)
    empty_fields: list[str] = Field(default_factory=list)
    skipped: list[str] = Field(default_factory=list)
    alerts: list[str] = Field(default_factory=list)      # 눈에 띄게 보여줄 경고 (notes에도 들어 있음)
    notes: list[str] = Field(default_factory=list)


_QUOTE_NO_RE = re.compile(r"^\s*(\d+)\s*\.")


def suggest_from_previous(prev: dict[str, str], prev_date: date
                          ) -> tuple[dict[str, str], list[str], list[str]]:
    """이번주 제안값 (값이 ""이면 '일부러 비움'). SKILL §1(--suggest)·§2(기도자)·§3(인용글 번호).

    반환: (제안값, notes, alerts)
    """
    notes: list[str] = []
    alerts: list[str] = []
    s = prev_bulletin.next_issue(prev)
    new_date = next_sunday_after(parse_korean_date(prev.get("F_날짜", "")) or prev_date)
    s["F_날짜"] = format_korean_date(new_date)
    # 주차는 '그해 n번째 주일'로 다시 계산한다 (라이브러리는 +1만 해서 연초에 틀린다)
    week = str(church_week_no(new_date))
    if s.get("F_주차") and s["F_주차"] != week:
        notes.append(f"주차: 지난주 +1은 {s['F_주차']}이지만 {new_date.year}년 {week}번째 주일이라 {week}(으)로 넣었습니다.")
    s["F_주차"] = week
    # 기도자는 지난주 '차주기도'에서만 넘긴다. 없으면 비운다(지난주 기도자를 다시 쓰지 않는다).
    for cur_key, prev_key in (("R_A_기도자", "R_A_차주기도"), ("R_B_기도자", "R_B_차주기도")):
        if not prev.get(prev_key):
            s.pop(cur_key, None)
            notes.append(f"지난주 주보에서 '{F.BY_NAME[prev_key].label}'를 읽지 못해 "
                         f"{F.BY_NAME[cur_key].group} 기도자는 비워 두었습니다.")
    # 헌신예배 주: 지난주 찬양예배 '차주기도' 자리에 '○○회 헌신예배'
    #   실측 1296→1297, 1300→1301: 예배명 = 그 문구, 인도/설교·인도자 비움, 기도자는 다른 사람
    devotion = prev.get("R_B_차주기도", "")
    if is_devotion(devotion):
        s["R_B_예배명"] = devotion.strip()
        s["R_B_인도설교"] = ""
        s["R_B_인도자"] = ""
        s["R_B_기도자"] = ""
        msg = (f"헌신예배 주로 판단해 찬양예배 예배명을 '{devotion.strip()}'(으)로 넣고 "
               "기도자·인도자를 비웠습니다. 원고로 확인하세요.")
        alerts.append(msg)
        notes.append(msg)
    if m := _QUOTE_NO_RE.match(prev.get("F_인용글_제목", "")):
        s["F_인용글_제목"] = f"{int(m.group(1)) + 1}. "
    elif prev.get("F_인용글_제목"):
        notes.append("지난주 인용글 제목에서 번호를 읽지 못했습니다.")
    return s, notes, alerts


def prefill_from_previous(prev_b: PreviousBulletin, target: date | None = None,
                          praise_fallback: dict[str, str] | None = None) -> PrefillResult:
    """지난주 값에서 이번주 목차 초안을 만든다.

    target: 이번 목차 주일. 지난 주보의 바로 다음 주일이 아니면(손상 파일을 건너뛰었거나 한 주를 비웠을 때)
            날짜·주차·호수·성경문제 호수·기도자·인용글 번호는 제안하지 않는다.
    praise_fallback: 지난주가 헌신예배 주였을 때 찬양예배 예배명·인도자를 가져올 그 전 주보 값.
    """
    prev = prev_b.values
    b = prev_b.file
    notes: list[str] = []
    alerts: list[str] = list(prev_b.warnings)
    consecutive = is_consecutive(prev_b, target)
    if consecutive:
        suggestion, s_notes, s_alerts = suggest_from_previous(prev, b.issue_date)
        notes += s_notes
        alerts += s_alerts
    else:
        suggestion = {}
        alerts.append(f"지난 주보({prev_b.content_date})가 이번 주({target})의 바로 전 주가 아닙니다. "
                      "날짜·주차·호수·성경문제 호수·기도자·인용글 번호는 제안하지 않았습니다. 직접 입력해 주세요.")

    values = F.empty_values()
    for k in CARRY_FIELDS:
        if prev.get(k):
            values[k] = prev[k]
    # 지난주가 헌신예배 주였으면 그 주의 찬양예배 머리(예배명·인도자)는 승계하지 않는다
    if is_devotion(prev.get("R_B_예배명", "")) or (b.kind == "hwpx" and not prev.get("R_B_예배명")):
        fb = praise_fallback or {}
        use_fb = bool(fb.get("R_B_예배명")) and not is_devotion(fb.get("R_B_예배명", ""))
        for k in PRAISE_HEADER_FIELDS:
            values[k] = fb.get(k, "") if use_fb else ""
        if is_devotion(prev.get("R_B_예배명", "")):
            why = f"지난주는 '{prev['R_B_예배명'].strip()}' 주였습니다."
        else:
            why = "지난주 주보에서 찬양예배 예배명을 읽지 못했습니다."
        fb_date = fb.get("F_날짜", "") or "그 전 주"
        msg = (f"{why} 찬양예배 예배명·인도자는 "
               + (f"{fb_date} 주보의 값으로 넣었습니다." if use_fb
                  else "그 전 주보에서도 찾지 못해 비워 두었습니다.")
               + " 원고로 확인하세요.")
        alerts.append(msg)
        notes.append(msg)
    values.update(suggestion)
    prayer_notes = apply_prayer_rules(values)
    if prayer_notes:
        notes.append("기도자 규칙 적용: " + ", ".join(prayer_notes))

    carried = [k for k in CARRY_FIELDS if values.get(k) and values[k] == prev.get(k) and k not in suggestion]
    suggested = sorted(k for k in F.FIELD_NAMES
                       if values.get(k) and k not in carried
                       and (k in suggestion or k == "R_A_기도구분" or k in PRAISE_HEADER_FIELDS))
    cleared = [k for k in F.FIELD_NAMES if prev.get(k) and not values.get(k) and k not in SUGGEST_KEYS]
    not_suggested = [k for k in SUGGEST_KEYS if not values.get(k)]
    unrestored = [f.name for f in F.FIELDS if f.in_template and not prev.get(f.name)]
    if b.kind == "pdf":
        notes.append("hwpx가 없어 PDF에서 날짜·주차·호수·성경문제 호수만 읽었습니다. 나머지는 직접 입력해 주세요.")
    if prev_b.skipped:
        alerts.append("읽지 못해 건너뛴 파일: " + "; ".join(prev_b.skipped))
    d = parse_korean_date(values["F_날짜"]) or target
    if d and values.get("R_행사월") and values["R_행사월"] != f"{d.month}월":
        notes.append(f"월이 바뀌었습니다({values['R_행사월']} → {d.month}월). 월 행사를 새로 입력해 주세요.")
    if any(values.get(f.name) for f in F.FIELDS if f.group == "수요예배"):
        notes.append("수요예배는 지난주 값을 그대로 넣었습니다. 1~3주마다 바뀌니 원고로 확인하세요.")

    empty = [k for k, v in values.items() if not v and F.BY_NAME[k].in_template]
    return PrefillResult(
        source=b.path, source_kind=b.kind, source_date=b.issue_date, consecutive=consecutive,
        fields=values,
        restored_count=sum(1 for v in prev.values() if v),
        carried=carried, suggested=suggested, cleared=cleared,
        previous_values={k: prev[k] for k in cleared}, not_suggested=not_suggested,
        unrestored=unrestored, empty_fields=empty,
        skipped=prev_b.skipped, alerts=alerts, notes=notes,
    )


def build_prefill(issues_root: str | Path, target: date | None = None,
                  today: date | None = None) -> PrefillResult | None:
    """폴더에서 지난 주보를 찾아 초안을 만든다. 헌신예배 다음 주면 그 전 주보도 읽는다."""
    prev_b = load_previous(issues_root, before=target, today=today)
    if not prev_b:
        return None
    fallback = None
    if prev_b.file.kind == "hwpx" and (is_devotion(prev_b.values.get("R_B_예배명", ""))
                                       or not prev_b.values.get("R_B_예배명")):
        older = load_previous(issues_root, before=prev_b.file.issue_date, today=today)
        fallback = older.values if older else None
    return prefill_from_previous(prev_b, target=target, praise_fallback=fallback)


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
    enc16 = _guess_utf16(raw)
    if enc16:
        try:
            return raw.decode(enc16)
        except UnicodeDecodeError:
            pass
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


def _guess_utf16(raw: bytes) -> str | None:
    """BOM 없는 UTF-16 추정. 정상적인 UTF-8/CP949 글에는 NUL이 없다.

    줄바꿈·숫자·'for:' 같은 ASCII 글자가 UTF-16에서는 짝/홀 한쪽 바이트가 NUL이 된다.
    """
    if len(raw) < 4 or len(raw) % 2 or b"\x00" not in raw:
        return None
    odd = raw[1::2].count(0)
    even = raw[0::2].count(0)
    total = len(raw) // 2
    if odd >= max(2, total // 10) and even <= odd // 10:
        return "utf-16-le"
    if even >= max(2, total // 10) and odd <= even // 10:
        return "utf-16-be"
    return None


def precheck_image_path(path_text: str, folder: str | Path) -> str:
    r"""파일 시스템에 닿기 전(resolve·is_file 전)에 하는 글자 검사. 통과하면 다듬은 경로 문자열.

    - UNC(\\server\share), \\?\, \\.\ 로 시작하면 거부 (외부 SMB 접속 방지)
    - 'C:\...' 처럼 드라이브 문자가 있는 전체 경로만 받는다
    - 드라이브가 1분 묵상 폴더의 드라이브와 다르면 거부 (다른 드라이브가 네트워크 드라이브일 수 있다)
    """
    text = (path_text or "").strip()
    if text.startswith(("\\\\", "//", "\\/", "/\\")):
        raise ValueError(f"네트워크(UNC) 경로는 쓸 수 없습니다: {path_text}")
    m = re.match(r"^([A-Za-z]):[\\/]", text)
    if not m:
        raise ValueError(f"드라이브 문자가 있는 전체 경로를 써 주세요: {path_text}")
    folder_drive = re.match(r"^([A-Za-z]):", str(folder))
    if not folder_drive or folder_drive.group(1).upper() != m.group(1).upper():
        raise ValueError(f"1분 묵상 폴더와 다른 드라이브의 경로는 쓸 수 없습니다: {path_text}")
    return text


def check_meditation_image(path_text: str, folder: str | Path) -> tuple[Path, bool]:
    r"""목차 meta에 저장할 그림 경로 검증 → (정규화한 경로, 파일이 있는지).

    - 먼저 precheck_image_path(UNC·드라이브 검사)를 통과해야 resolve한다
    - 1분 묵상 폴더 바로 안의 png/jpg 여야 한다
    - 파일이 없어도 거부하지 않는다 (지워진 그림이 있는 목차도 저장할 수 있게, 호출 쪽에서 경고)
    """
    text = precheck_image_path(path_text, folder)
    folder = Path(folder).resolve()
    p = Path(text).resolve()
    if p.suffix.lower() not in IMAGE_EXTS:
        raise ValueError(f"1분 묵상 그림은 {', '.join(IMAGE_EXTS)} 파일만 쓸 수 있습니다: {path_text}")
    if p.parent != folder:
        raise ValueError(f"1분 묵상 그림은 '{folder}' 폴더 안의 파일이어야 합니다: {path_text}")
    return p, p.is_file()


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

    raw_header = list(rows[0]) if rows else []
    header = [str(c).strip() for c in raw_header if c not in (None, "")]
    dupes = sorted({h for h in header if header.count(h) > 1})
    if dupes:
        warnings.append(f"같은 이름의 열이 여러 개 있습니다: {', '.join(dupes)} (맨 오른쪽 열 값을 씁니다)")
    if not header:
        warnings.append(f"'{ws.title}' 시트 1행에 필드명이 없습니다 (빈 시트).")
        values: dict[str, str] = {}
    else:
        values = {k: v for k, v in xlsx_io.read(path).items() if k in header}
        # 엑셀이 날짜로 바꿔 저장한 셀(datetime)은 '2026년 11월 15일' 형식으로
        second = list(rows[1]) if len(rows) > 1 else []
        for i, h in enumerate(raw_header):
            cell = second[i] if i < len(second) else None
            if h not in (None, "") and isinstance(cell, (datetime, date)):
                name = str(h).strip()
                values[name] = format_korean_date(cell.date() if isinstance(cell, datetime) else cell)
                if name != "F_날짜":
                    warnings.append(f"{name} 칸이 날짜 형식이라 '{values[name]}'(으)로 바꿨습니다.")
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
            elif v.get("F_주차", "").isdigit() and int(v["F_주차"]) != church_week_no(d):
                out.append(F.Issue("warn", "F_주차",
                                   f"{d.year}년 {church_week_no(d)}번째 주일입니다 (현재 {v['F_주차']})"))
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
    """prev가 이번 주보의 바로 전 주가 아니면 주차·호수·기도자 연속성 검사는 건너뛴다(경고로 알림)."""
    v = {k: val for k, val in values.items() if k in F.BY_NAME}
    extra: list[F.Issue] = []
    prev_vals: dict[str, str] | None = None
    if prev:
        extra += [F.Issue("warn", "지난주", w) for w in prev.warnings]
        target = parse_korean_date(v.get("F_날짜", ""))
        if target and not is_consecutive(prev, target):
            extra.append(F.Issue("warn", "지난주",
                                 f"비교할 지난 주보({prev.content_date})가 이번 주({target})의 바로 전 주가 아니어서 "
                                 "주차·호수·성경문제 호수·기도자 연속성 검사를 건너뜁니다."))
        else:
            prev_vals = dict(prev.values)
            # 헌신예배 주: 지난주 '차주기도' 자리는 사람이 아니라 예배 이름이므로 기도자 승계 검사에서 뺀다
            if is_devotion(prev_vals.get("R_B_차주기도", "")):
                if v.get("R_B_예배명", "").strip() != prev_vals["R_B_차주기도"].strip():
                    extra.append(F.Issue("warn", "R_B_예배명",
                                         f"지난주 주보에 이번 주가 '{prev_vals['R_B_차주기도'].strip()}'로 적혀 있습니다"))
                prev_vals["R_B_차주기도"] = ""
    issues = F.validate(v, prev=prev_vals, birthday=birthday)
    issues.extend(_extra_issues(F.normalize(v)))
    issues.extend(extra)
    return ValidationResult(
        ok=not F.has_errors(issues),
        issues=[ValidationIssue(level=i.level, field=i.field, message=i.message) for i in issues],
        prev_source=prev.file.path if prev else "",
    )
