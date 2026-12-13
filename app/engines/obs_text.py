"""OBS 방송 자막 글자 파일(06 방송\\OBS\\오전·오후\\*.txt)을 주보 목차 값으로 쓴다.

OBS 장면 모음(예배_스트리밍_2027)의 텍스트 소스는 `06 방송\\OBS\\현재\\*.txt`를 읽는다("파일에서 읽기").
여기서는 `오전`(주일낮예배·절기예배 자리)과 `오후`(주일찬양예배·헌신예배 자리)만 쓰고,
`현재`로 복사하는 일은 `06 방송\\OBS\\obs-start.ps1`(바로가기 "OBS 오전예배"/"OBS 오후예배")이 한다.

파일(UTF-8):
    예배명.txt      주일낮예배 / 성탄절 감사예배 / 주일찬양예배 / 남전도회 헌신예배
    설교자막.txt    <예배명> 설교
    설교제목.txt    설교 제목
    설교본문.txt    설교 : 장  실 목사 / 본문 : 에스더 10장 1~3절
    설교부제목.txt  <예배명> 설교 | 에스더 강해 (15)   (강해가 아니면 "<예배명> 설교")
    대표기도.txt    장  광  장로   (목양기도 주일이면 빈 파일)
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path

from app.engines.scripture import REF_TEXT_RE, find_text_reference, format_text_reference

SLOT_DIR = {"day": "오전", "praise": "오후"}
DEFAULT_NAME = {"day": "주일낮예배", "praise": "주일찬양예배"}
PREFIX = {"day": "R_A_", "praise": "R_B_"}
LEADER_FIELD = {"day": "R_A_설교자", "praise": "R_B_인도자"}
# 본문 필드 '책 N장 M~K절'(시편은 '편') — scripture에 하나로 둔다. 그룹 1 책, 2 장, 3 장|편, 4 절
REF_RE = REF_TEXT_RE
SERIES_RE = re.compile(r"강해\s*\(\s*(\d+)\s*\)")
ROLE_TITLES = ("안수집사", "전도사", "목사", "장로", "권사", "집사", "형제", "자매", "성도", "강도사")
FILES = ("예배명", "설교자막", "설교제목", "설교본문", "설교부제목", "대표기도")


@dataclass
class ObsTextResult:
    folder: str
    changed: list[str] = field(default_factory=list)
    values: dict[str, str] = field(default_factory=dict)
    warnings: list[str] = field(default_factory=list)


def format_person(raw: str, wide_gap: bool = False) -> str:
    """지금 OBS 자막 표기에 맞춘다. 두 글자 이름은 글자 사이를 두 칸 띄운다.

    '장광 장로' → '장  광 장로' (wide_gap=True면 '장  광  장로' — 대표기도 자막),
    '이광춘장로' → '이광춘 장로', '장실 목사' → '장  실 목사'(설교자 자막).
    """
    s = re.sub(r"\s+", " ", (raw or "").strip())
    if not s:
        return ""
    role = next((t for t in ROLE_TITLES if s.endswith(t)), "")
    name = (s[: len(s) - len(role)] if role else s).replace(" ", "")
    two = len(name) == 2
    if two:
        name = f"{name[0]}  {name[1]}"
    if not role:
        return name
    return f"{name}{'  ' if two and wide_gap else ' '}{role}"


def _reference(raw: str) -> str:
    return format_text_reference(raw)  # '시편 90편 1~6절' / '에스더 10장 1~3절'


def build_values(service: str, fields: dict[str, str]) -> tuple[dict[str, str], list[str]]:
    p = PREFIX[service]
    warn: list[str] = []
    name = (fields.get(f"{p}예배명") or "").strip()
    if "예배" not in name:  # 비었거나 '찬양과 경배'처럼 주보 순서 제목이면 기본 예배 이름(주일찬양예배 등)
        name = DEFAULT_NAME[service]
    # 주보 제목의 '^'는 PPT 줄바꿈 표시 — 방송 자막에서는 한 줄로
    title = re.sub(r"\s+", " ", re.sub(r"\s*\^\s*", " ", (fields.get(f"{p}설교제목") or ""))).strip()
    ref = _reference(fields.get(f"{p}본문") or "")
    leader = format_person(fields.get(LEADER_FIELD[service]) or "") or "장  실 목사"
    series = (fields.get(f"{p}강해표시") or "").strip()
    sub = f"{name} 설교"
    sm = SERIES_RE.search(series)
    if sm:
        book = find_text_reference(fields.get(f"{p}본문") or "")
        sub += f" | {book.book} 강해 ({sm.group(1)})" if book else f" | 강해 ({sm.group(1)})"
    kind = (fields.get(f"{p}기도구분") or "").strip()
    prayer = "" if "목양" in kind else format_person(fields.get(f"{p}기도자") or "", wide_gap=True)
    if not title:
        warn.append(f"{p}설교제목이 비어 있습니다.")
    if not ref:
        warn.append(f"{p}본문이 비어 있습니다.")
    if not prayer and "목양" not in kind:
        warn.append(f"{p}기도자가 비어 있어 대표기도 자막이 빈칸입니다.")
    values = {
        "예배명": name,
        "설교자막": sub.split(" | ")[0],
        "설교제목": title,
        "설교본문": f"설교 : {leader} / 본문 : {ref}" if ref else f"설교 : {leader}",
        "설교부제목": sub,
        "대표기도": prayer,
    }
    return values, warn


def write_slot(root: Path, service: str, fields: dict[str, str]) -> ObsTextResult:
    """root(06 방송\\OBS)/오전|오후/*.txt를 쓴다. 내용이 같은 파일은 건드리지 않는다."""
    folder = root / SLOT_DIR[service]
    res = ObsTextResult(str(folder))
    values, res.warnings = build_values(service, fields)
    res.values = values
    folder.mkdir(parents=True, exist_ok=True)
    for key in FILES:
        path = folder / f"{key}.txt"
        data = values[key].encode("utf-8")
        if path.exists() and path.read_bytes() == data:
            continue
        tmp = path.with_suffix(".tmp")
        tmp.write_bytes(data)
        tmp.replace(path)
        res.changed.append(key)
    return res
