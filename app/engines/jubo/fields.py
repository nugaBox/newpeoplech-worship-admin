"""주보 메일머지 필드 정의·검증.

필드명은 템플릿 hwpx의 `{{필드명}}` 플레이스홀더와 1:1 대응한다.
추측으로 필드를 추가하지 말 것 — 템플릿을 먼저 확인한다.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field as dc_field
from pathlib import Path

# 개행 마커 (원고 작성 규칙)
LINE_BREAK = "^"   # 같은 문단 안에서 줄만 바꿈  -> <hp:lineBreak/>
PARA_BREAK = "\\"  # 문단 자체를 나눔            -> 새 <hp:p>


@dataclass(frozen=True)
class FieldSpec:
    name: str
    group: str
    label: str
    sample: str = ""
    required: bool = True
    multiline: bool = False      # ^ 사용 가능
    multipara: bool = False      # \ 사용 가능
    in_template: bool = True     # 일반 템플릿에 존재
    birthday_only: bool = False  # 생일 템플릿에만 존재


def _f(name, group, label, sample="", required=True, multiline=False,
       multipara=False, in_template=True, birthday_only=False):
    return FieldSpec(name, group, label, sample, required, multiline,
                     multipara, in_template, birthday_only)


FIELDS: tuple[FieldSpec, ...] = (
    # ── 기본 정보 ──────────────────────────────────────────────
    _f("F_날짜", "기본", "발행 날짜", "2026년 8월 16일"),
    _f("F_주차", "기본", "연중 주차 (숫자만)", "33"),
    _f("F_호수", "기본", "주보 호수 (숫자만)", "1292"),
    _f("F_광고1", "기본", "교회 소식 1", required=False, multiline=True),
    _f("F_광고2", "기본", "교회 소식 2", required=False, multiline=True),
    _f("F_광고3", "기본", "교회 소식 3", required=False, multiline=True),
    _f("F_광고4", "기본", "교회 소식 4", required=False, multiline=True),
    _f("F_광고5", "기본", "교회 소식 5", required=False, multiline=True),
    _f("F_생일자", "기본", "생일자 명단", required=False, multiline=True,
       in_template=False, birthday_only=True),
    _f("F_인용글_제목", "인용글", "창조경륜과 구속사 — 번호. 제목",
       "137. 그리스도 안에 있는 자"),
    _f("F_인용글_내용", "인용글", "창조경륜과 구속사 — 본문",
       multiline=True, multipara=True),

    # ── 주일낮예배 (R_A_) ──────────────────────────────────────
    _f("R_A_예배명", "주일낮예배", "예배명", required=False),
    _f("R_A_경배찬송", "주일낮예배", "경배찬송", "27장"),
    _f("R_A_교독문번호", "주일낮예배", "교독문 번호", "53번"),
    _f("R_A_교독문본문", "주일낮예배", "교독문 본문", "시편 121편"),
    _f("R_A_찬송1", "주일낮예배", "찬송", "391장"),
    _f("R_A_기도구분", "주일낮예배", "기도 구분", "대표기도"),
    _f("R_A_기도자", "주일낮예배", "기도자", "장성민 안수집사"),
    _f("R_A_본문", "주일낮예배", "성경 본문", "에스더 2장 1~7절"),
    _f("R_A_본문페이지", "주일낮예배", "성경 쪽수", "구약 751쪽"),
    _f("R_A_강해표시", "주일낮예배", "강해 회차", "강해 (3)", required=False),
    _f("R_A_설교제목", "주일낮예배", "설교 제목",
       "섭리 안에 있으면 하나님이 일하신다", multiline=True),
    _f("R_A_설교자", "주일낮예배", "설교자", "장 실 목사"),
    _f("R_A_봉헌찬송", "주일낮예배", "봉헌찬송", "216장"),
    _f("R_A_영광찬송", "주일낮예배", "영광찬송", "383장"),
    _f("R_A_차주기도", "주일낮예배", "다음 주 대표기도자", "장성민 안수집사"),

    # ── 주일찬양예배 (R_B_) ────────────────────────────────────
    _f("R_B_예배명", "주일찬양예배", "예배명", "찬양과 경배"),
    _f("R_B_인도설교", "주일찬양예배", "인도/설교 라벨", "인도/설교"),
    _f("R_B_인도자", "주일찬양예배", "인도자", "장 실 목사"),
    _f("R_B_찬송", "주일찬양예배", "찬송", "310장, 419장"),
    _f("R_B_기도자", "주일찬양예배", "기도자", "이라임 권사"),
    _f("R_B_차주기도", "주일찬양예배", "다음 주 기도자", "오창주 권사"),
    _f("R_B_본문", "주일찬양예배", "성경 본문", "야고보서 1장 2~4절"),
    _f("R_B_본문페이지", "주일찬양예배", "성경 쪽수", "신약 371쪽"),
    _f("R_B_강해표시", "주일찬양예배", "강해 회차", required=False),
    _f("R_B_설교제목", "주일찬양예배", "설교 제목",
       "세상이 알지 못하는 기쁨", multiline=True),

    # ── 수요예배 (R_C_) ────────────────────────────────────────
    # 예배명/인도설교/인도자는 템플릿에 고정 텍스트로 박혀 있어 플레이스홀더가 없다.
    _f("R_C_예배명", "수요예배", "예배명", "찬송과 기도",
       required=False, in_template=False),
    _f("R_C_인도설교", "수요예배", "인도/설교 라벨", "인도/설교",
       required=False, in_template=False),
    _f("R_C_인도자", "수요예배", "인도자", "장 실 목사",
       required=False, in_template=False),
    _f("R_C_찬송", "수요예배", "찬송", "259장, 358장, 461장"),
    _f("R_C_본문", "수요예배", "성경 본문", "시편 6편 1~10절"),
    _f("R_C_본문페이지", "수요예배", "성경 쪽수", "구약 807쪽"),
    _f("R_C_강해표시", "수요예배", "강해 회차", "시편 강해 (10)", required=False),
    _f("R_C_설교제목", "수요예배", "설교 제목", "나를 견책하지 마소서",
       multiline=True),

    # ── 성경문제 ───────────────────────────────────────────────
    _f("R_문제호수", "성경문제", "성경문제 호수", "1169호"),
    _f("R_문제본문", "성경문제", "성경문제 본문 범위", "시편 89편 1~18절"),
    *[_f(f"R_문제{i}", "성경문제", f"문제 {i}") for i in range(1, 11)],

    # ── 1분 묵상 ───────────────────────────────────────────────
    _f("R_묵상말씀", "1분묵상", "묵상 말씀 (줄바꿈 ^)", multiline=True),
    _f("R_묵상본문", "1분묵상", "묵상 본문 출처", "요한복음 20장 21절 말씀"),

    # ── 월 행사 ────────────────────────────────────────────────
    _f("R_행사월", "월행사", "행사 월", "8월"),
    _f("R_행사1주", "월행사", "1주 행사", required=False),
    _f("R_행사2주", "월행사", "2주 행사", required=False),
    _f("R_행사3주", "월행사", "3주 행사", required=False),
    _f("R_행사4주", "월행사", "4주 행사", required=False),
    _f("R_행사5주", "월행사", "5주 행사", required=False),
    _f("R_행사5주_여부", "월행사", "5주 표시 여부", required=False),
)

FIELD_NAMES: tuple[str, ...] = tuple(f.name for f in FIELDS)
BY_NAME: dict[str, FieldSpec] = {f.name: f for f in FIELDS}
GROUPS: tuple[str, ...] = tuple(dict.fromkeys(f.group for f in FIELDS))


# ──────────────────────────────────────────────────────────────
# 값 처리
# ──────────────────────────────────────────────────────────────

def empty_values() -> dict[str, str]:
    return {name: "" for name in FIELD_NAMES}


def normalize(values: dict[str, str]) -> dict[str, str]:
    """정의된 필드만 남기고 문자열로 정규화. 알 수 없는 키는 버리지 않고 그대로 둔다."""
    out = empty_values()
    for k, v in values.items():
        out[k] = "" if v is None else str(v).strip()
    return out


def load(path: str | Path) -> dict[str, str]:
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    if "fields" in data and isinstance(data["fields"], dict):
        data = data["fields"]
    return normalize(data)


def save(path: str | Path, values: dict[str, str], meta: dict | None = None) -> Path:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = {"meta": meta or {}, "fields": normalize(values)}
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    return path


# ──────────────────────────────────────────────────────────────
# 검증
# ──────────────────────────────────────────────────────────────

@dataclass
class Issue:
    level: str      # "error" | "warn" | "info"
    field: str
    message: str

    def __str__(self) -> str:
        tag = {"error": "✗", "warn": "!", "info": "·"}[self.level]
        return f"  {tag} {self.field}: {self.message}"


def validate(values: dict[str, str], prev: dict[str, str] | None = None,
             birthday: bool = False) -> list[Issue]:
    """필드값을 검증한다. prev를 주면 지난주 대비 연속성까지 확인한다."""
    v = normalize(values)
    issues: list[Issue] = []

    for spec in FIELDS:
        val = v.get(spec.name, "")
        if spec.birthday_only and not birthday:
            continue
        if not spec.in_template and not spec.birthday_only:
            if val:
                issues.append(Issue("info", spec.name,
                                    "템플릿에 플레이스홀더가 없어 출력되지 않습니다"))
            continue
        if spec.required and not val:
            issues.append(Issue("error", spec.name, f"{spec.label} 값이 비어 있습니다"))
        if not spec.multiline and LINE_BREAK in val:
            issues.append(Issue("warn", spec.name, f"'{LINE_BREAK}' 는 이 필드에서 예상 밖입니다"))
        if not spec.multipara and PARA_BREAK in val:
            issues.append(Issue("warn", spec.name, f"'{PARA_BREAK}' 는 이 필드에서 예상 밖입니다"))

    # 숫자 필드
    for name in ("F_주차", "F_호수"):
        val = v.get(name, "")
        if val and not val.isdigit():
            issues.append(Issue("error", name, f"숫자만 넣어주세요 (현재: {val!r})"))

    # 성경문제 10개
    missing = [i for i in range(1, 11) if not v.get(f"R_문제{i}")]
    if missing:
        issues.append(Issue("error", "R_문제*",
                            f"성경문제 {', '.join(map(str, missing))}번이 비어 있습니다"))

    # 광고는 위에서부터 채운다
    ads = [v.get(f"F_광고{i}", "") for i in range(1, 6)]
    seen_blank = False
    for i, a in enumerate(ads, 1):
        if not a:
            seen_blank = True
        elif seen_blank:
            issues.append(Issue("warn", f"F_광고{i}",
                                "앞 광고 칸이 비어 있는데 값이 있습니다 (위부터 채우세요)"))
            break

    if not birthday and v.get("F_생일자"):
        issues.append(Issue("warn", "F_생일자",
                            "생일자 값이 있습니다 — 생일 템플릿을 써야 하지 않나요?"))

    # 지난주 대비 연속성
    if prev:
        for name in ("F_주차", "F_호수"):
            cur, old = v.get(name, ""), prev.get(name, "")
            if cur.isdigit() and old.isdigit() and int(cur) != int(old) + 1:
                issues.append(Issue("warn", name,
                                    f"지난주 {old} → 이번주 {cur} (보통 +1입니다)"))
        cur, old = v.get("R_문제호수", ""), prev.get("R_문제호수", "")
        cn, on = _int_prefix(cur), _int_prefix(old)
        if cn and on and cn != on + 1:
            issues.append(Issue("warn", "R_문제호수",
                                f"지난주 {old} → 이번주 {cur} (보통 +1입니다)"))
        for cur_key, prev_key, label in (
            ("R_A_기도자", "R_A_차주기도", "주일낮예배 대표기도"),
            ("R_B_기도자", "R_B_차주기도", "주일찬양예배 기도"),
        ):
            cur, old = v.get(cur_key, ""), prev.get(prev_key, "")
            if cur and old and cur != old:
                issues.append(Issue("warn", cur_key,
                                    f"지난주 주보의 '다음주 {label}'는 {old!r}였습니다 (현재 {cur!r})"))

    return issues


def _int_prefix(text: str) -> int | None:
    m = re.match(r"\s*(\d+)", text or "")
    return int(m.group(1)) if m else None


def report(issues: list[Issue]) -> str:
    if not issues:
        return "검증 통과 — 문제 없습니다."
    lines = []
    for level, title in (("error", "오류"), ("warn", "확인 필요"), ("info", "참고")):
        group = [i for i in issues if i.level == level]
        if group:
            lines.append(f"[{title}] {len(group)}건")
            lines.extend(str(i) for i in group)
    return "\n".join(lines)


def has_errors(issues: list[Issue]) -> bool:
    return any(i.level == "error" for i in issues)
