"""예배 PPT(주일낮·주일찬양·절기·헌신) — 지난번 덱을 이번 주 목차 값으로 바꾼다.

`[[마커]]` 템플릿을 쓰지 않고, 사람이 매주 쓰던 덱의 PPT 구역(섹션)을 이름으로 찾아 그 안만 바꾼다.
덱 종류별 단계 목록은 `section_config/deck_*.json` (AGENTS §2 — 구역 구성은 JSON에서만 바꾼다).

단계 타입:
- main: 메인 슬라이드 날짜.
- hymn: 구역 안 `찬송가…` 슬라이드를 찬송가 PPT 파일로 바꾸고, 라벨 슬라이드("봉헌 찬송 찬송가 N장")의 번호만 고친다.
- responsive: 교독문 구역(들)을 교독문 PPT 파일로 바꾼다. 번호와 본문 제목이 다르면 본문 제목으로 찾는다.
- prayer: 대표기도 이름 바꾸기(rename) 또는 대표/목양 기도 슬라이드 골라 보이기(select).
- sermon: 성경 봉독 슬라이드·본문 슬라이드(절 수에 맞춰 늘리고 줄임)·설교 제목(+강해 표기).
- outline: 설교 소제목 수만큼 슬라이드를 만들고 n번째 슬라이드에서 n번째 소제목을 강조한다.
- references: 참조 구절마다 한 장씩.
- ads: 낮예배 덱의 광고 구역을 그대로 가져온다.
- glory_check: 영광찬송 구역 이름에 이번 주 번호가 있는지만 본다(경고).

덱에 없는 구역은 경고 후 건너뛴다(메인 날짜만 필수). 구역에 슬라이드를 넣을 때는 기존 구간 마지막 뒤에 먼저
넣고 기존 것을 지운다 — 먼저 지우면 빈 구역이 되어 새 슬라이드가 앞 구역으로 들어간다. 빈 구역이면 덱 끝에
넣은 뒤 `MoveToSectionStart`로 옮긴다. 성경 본문은 결과 PPT에만 남기고 따로 저장하지 않는다 (AGENTS §3).

COM 주의: 도형 이름이 한/영 섞여 오므로 제목은 PlaceholderFormat.Type(1,3)으로 판별한다. 본문 절 번호는
자동 번호의 `ParagraphFormat.Bullet.StartValue`다.
"""

from __future__ import annotations

import hashlib
import json
import math
import re
import zipfile
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path
from typing import Any

from app.engines import scripture as scripture_engine
from app.engines.file_matcher import FileMatchError, find_hymn_file, find_responsive_file

CONFIG_DIR = Path(__file__).resolve().parent.parent / "section_config"
DECK_KINDS = ("sunday_day", "feast_day", "sunday_praise", "devotion")
CR = "\r"
LINE_BREAK = "\v"  # PowerPoint 줄바꿈(같은 문단)
PP_BULLET_NUMBERED = 2

DATE_RE = re.compile(r"(\d{4})\s*년\s*(\d{1,2})\s*월\s*(\d{1,2})\s*일")
# '책 N장 M~K절'(시편은 '책 N편 M~K절') — scripture에 하나로 둔다. 그룹 1 책, 2 장, 3 장|편, 4 절
REF_RE = scripture_engine.REF_TEXT_RE
PAGE_RE = re.compile(r"([신구])\s*약\s*(\d+)\s*쪽")
HYMN_RE = re.compile(r"찬송가\s*(\d+)\s*장")
RESP_RE = re.compile(r"교독문\s*(\d+)\s*번")
SERIES_RE = re.compile(r"강해\s*\(\s*(\d+)\s*\)")
SUB_SERIES_RE = re.compile(r"([가-힣]+)\s*강해\s*\(\s*(\d+)\s*\)")
NUM_PREFIX_RE = re.compile(r"^\s*\d+\.\s*")
CARET_RE = re.compile(r"\s*\^\s*")  # 주보 설교 제목의 '^' = PPT 줄바꿈 자리


class WorshipPptError(RuntimeError):
    """사용자에게 그대로 보여줄 수 있는 오류."""


@dataclass
class DeckInputs:
    fields: dict[str, str]
    outline: list[str] | None  # None이면 설교목차는 지난번 그대로(경고)
    references: list[str] | None  # None이면 참조 구역은 지난번 그대로(경고)
    hymn_dir: Path
    responsive_dir: Path
    ads_deck: Path | None = None  # 광고를 가져올 낮예배 덱
    ads_check_date: bool = True  # 같은 실행에서 만든 덱이면 False
    bible_csv: Path | None = None
    skip_ads: bool = False


@dataclass
class DeckResult:
    warnings: list[str] = field(default_factory=list)
    # (구역 이름, 값) — 보이는 슬라이드에 남으면 안 되는 지난번 값. 그 구역 안은 늘, 덱 전체 보이는
    # 슬라이드는 local_only에 없는 값만 본다(구역이 깨진 덱에서 다른 구역으로 옮겨 보이는 경우).
    old_values: list[tuple[str, str]] = field(default_factory=list)
    # 그 구역 안에서만 볼 지난번 값 — 이번 주 다른 찬송 번호와 겹쳐 덱 다른 곳에 정상으로 있을 수 있는 것
    local_only: set[str] = field(default_factory=set)
    # 입력이 없어 일부러 지난번 그대로 둔 구역(설교목차·참조·광고) — 지난번 설교 제목 등이 남아 있는 게 정상이므로
    # 다른 구역의 지난번 값을 덱 전체에서 찾을 때 이 구역 슬라이드는 빼고 경고만 남긴다.
    kept_sections: set[str] = field(default_factory=set)
    expect: list[dict[str, Any]] = field(default_factory=list)  # 검증용


@dataclass
class ServicePlan:
    service: str  # "day" | "praise"
    kind: str  # DECK_KINDS
    name: str  # 복사본 이름 앞부분 (예: 주일낮예배, 추수감사절, 청장년회)
    deck: Path  # 이번 주 작업 덱(덮어쓴다) — 예: 주일찬양예배-2026.pptx, 성탄절-2026.pptx
    base: Path  # 바꿀 원본 — 템플릿(예배 PPT/템플릿/…-템플릿.pptx). 템플릿이 없으면 예전처럼 작업 덱
    archive: Path  # 다음 주에 이 덱을 보관할 곳 — 그 주 설교 영상 폴더/<이름>-YYYYMMDD.pptx
    in_place: bool  # 템플릿 없이 작업 덱을 제자리에서 바꾼다(예전 방식)
    warnings: list[str] = field(default_factory=list)


# ──────────────────────────────────────────────────────────────
# 설정
# ──────────────────────────────────────────────────────────────

def load_config(kind: str) -> dict[str, Any]:
    if kind not in DECK_KINDS:
        raise WorshipPptError(f"알 수 없는 덱 종류입니다: {kind}")
    return json.loads((CONFIG_DIR / f"deck_{kind}.json").read_text(encoding="utf-8"))


def worship_ppt_dir() -> Path:
    """작업 덱이 있는 05 PPT 폴더(2026-12-06 ■ PPT에서 옮김). 찬송가 PPT 폴더(05 PPT/찬송가 PPT)의 상위로 정한다.
    05 PPT 맨 위에는 작업 덱(주일낮예배·주일찬양예배)만 두고 나머지는 하위 폴더에 둔다."""
    from app.config import settings

    return Path(settings.hymn_ppt_dir).parent


TEMPLATE_FOLDER = "예배 PPT/템플릿"
DECK_LOG = Path(__file__).resolve().parent.parent / "data" / "worship_deck_log.json"


def template_dir() -> Path:
    """템플릿 폴더 — 05 PPT/예배 PPT/템플릿 (2026-12-13 정리).
    주일: `주일낮예배-YYYY-템플릿.pptx`·`주일찬양예배-YYYY-템플릿.pptx`, 절기·헌신: `절기예배/<이름>-템플릿.pptx`·`헌신예배/<단체>-템플릿.pptx`."""
    return worship_ppt_dir() / TEMPLATE_FOLDER


def weekly_template(name: str, year: int) -> Path | None:
    """`<name>-YYYY-템플릿.pptx` 중 year 이하에서 가장 최근 것(없으면 가장 최근 것). 없으면 None."""
    folder = template_dir()
    if not folder.is_dir():
        return None
    pat = re.compile(re.escape(name) + r"-(\d{4})-템플릿\.pptx")
    found = sorted(((int(m.group(1)), p) for p in folder.iterdir()
                    if p.is_file() and (m := pat.fullmatch(p.name))), key=lambda t: t[0])
    if not found:
        return None
    upto = [p for y, p in found if y <= year]
    return (upto or [found[-1][1]])[-1]


def special_template(kind: str, prefix: str) -> Path:
    cfg = load_config(kind)
    return template_dir() / Path(cfg["folder"]).name / f"{prefix}-템플릿.pptx"


def week_archive_dir(d: date) -> Path:
    """예배 PPT 날짜 복사본을 두는 곳 — 그 주 설교 원고와 같은 폴더 `<sermon_video_root>/YYYY/YYYYMMDD`."""
    from app.config import settings

    return Path(settings.sermon_video_root) / f"{d:%Y}" / f"{d:%Y%m%d}"


def _norm(text: str) -> str:
    return re.sub(r"\s+", "", text or "")


def split_hymns(value: str) -> list[str]:
    return re.findall(r"\d+", value or "")


def title_one_line(title: str) -> str:
    """설교 제목의 '^'를 띄어쓰기로(설교목차 머리·방송 자막처럼 한 줄로 쓰는 곳)."""
    return re.sub(r"\s+", " ", CARET_RE.sub(" ", title or "")).strip()


def title_with_breaks(title: str, line_break: str = LINE_BREAK) -> str:
    """설교 제목의 '^'를 줄바꿈으로(예배 PPT 설교 제목 슬라이드). 빈 줄은 뺀다."""
    parts = [re.sub(r"\s+", " ", p).strip() for p in (title or "").split("^")]
    return line_break.join(p for p in parts if p)


def break_title(title: str, max_chars: int) -> str:
    """설교 제목 줄 나누기. '^'가 있으면 그 자리에서 줄을 바꾼다(주보에 적은 대로, 글자 수는 보지 않는다).
    없으면 긴 제목을 단어 단위로 두 줄로 나눈다(첫 줄을 max_chars 안에서 최대한 채움). 0이면 나누지 않는다."""
    if "^" in (title or ""):
        return title_with_breaks(title)
    if max_chars <= 0 or len(title) <= max_chars or " " not in title:
        return title
    words, first = title.split(" "), []
    for w in words:
        if first and len(" ".join(first + [w])) > max_chars:
            break
        first.append(w)
    rest = words[len(first):]
    return " ".join(first) + (LINE_BREAK + " ".join(rest) if rest else "")


def match_sections(names: list[str], spec: str | list[str], many: bool = False) -> list[int]:
    """구역 이름 목록에서 spec(이름 또는 후보 목록)에 맞는 구역 번호(1-기준). 후보는 앞에서부터 본다.
    정확히 같은 이름 또는 `이름(…)` 꼴(예: 교독문(105번), 성경봉독(눅 1:26~38))을 찾는다."""
    for cand in [spec] if isinstance(spec, str) else spec:
        pat = re.compile(re.escape(cand) + r"\s*\(")
        found = [i for i, n in enumerate(names, 1) if n == cand or pat.match(n)]
        if found:
            return found if many else found[:1]
    return []


def _spec_label(spec: str | list[str]) -> str:
    return spec if isinstance(spec, str) else " / ".join(spec)


# ──────────────────────────────────────────────────────────────
# pptx 읽기 (zip) — COM 없이 구역·텍스트·그림을 본다. 검증에도 쓴다.
# ──────────────────────────────────────────────────────────────

@dataclass
class ZipSlide:
    text: str
    hidden: bool
    media: list[str]
    title: str  # 제목 상자 글자
    body: list[tuple[str, str]]  # (문단 텍스트, 문단 XML) — 제목 제외
    units: list[tuple[str, str]]  # 본문을 문단·줄바꿈 단위로 나눈 (텍스트, XML)
    starts: list[int]
    xml: str


def read_deck(path: Path) -> tuple[list[ZipSlide], dict[str, list[int]]]:
    with zipfile.ZipFile(path) as z:
        pres = z.read("ppt/presentation.xml").decode("utf-8")
        rels = z.read("ppt/_rels/presentation.xml.rels").decode("utf-8")
        target = {re.search(r'Id="([^"]+)"', t).group(1): re.search(r'Target="([^"]+)"', t).group(1)  # type: ignore[union-attr]
                  for t in re.findall(r"<Relationship [^>]*/>", rels)}
        # 속성 순서가 덱마다 다를 수 있어 태그 단위로 읽는다
        order = [(re.search(r'\bid="(\d+)"', tag).group(1), re.search(r'r:id="([^"]+)"', tag).group(1))  # type: ignore[union-attr]
                 for tag in re.findall(r"<p:sldId\b[^>]*>", pres)]
        slides: list[ZipSlide] = []
        for _, rid in order:
            name = "ppt/" + target[rid].lstrip("/").removeprefix("ppt/")
            x = z.read(name).decode("utf-8", "ignore")
            rel = name.replace("slides/", "slides/_rels/") + ".rels"
            media = re.findall(r'Target="\.\./media/([^"]+)"', z.read(rel).decode()) if rel in z.namelist() else []
            hashes = [hashlib.md5(z.read("ppt/media/" + f)).hexdigest() for f in media]
            body: list[tuple[str, str]] = []
            units: list[tuple[str, str]] = []
            title = ""
            for sp in re.findall(r"<p:sp>.*?</p:sp>", x, re.S):
                if re.search(r'<p:ph [^>]*type="(title|ctrTitle)"', sp):
                    title += "".join(re.findall(r"<a:t>([^<]*)</a:t>", sp))
                    continue
                for pp in re.findall(r"<a:p>.*?</a:p>", sp, re.S):
                    t = "".join(re.findall(r"<a:t>([^<]*)</a:t>", pp))
                    if t.strip():
                        body.append((t, pp))
                    for n_, chunk in enumerate(re.split(r"<a:br\b", pp)):
                        if n_:  # 줄바꿈 자신의 글자 서식은 앞 줄 것이라 뺀다
                            chunk = chunk.split("</a:br>", 1)[-1] if "</a:br>" in chunk else chunk.split("/>", 1)[-1]
                        u ="".join(re.findall(r"<a:t>([^<]*)</a:t>", chunk))
                        if u.strip():
                            units.append((u, chunk))
            slides.append(ZipSlide(
                text="".join(re.findall(r"<a:t>([^<]*)</a:t>", x)),
                hidden='show="0"' in x[:600],
                media=sorted(hashes), title=title, body=body, units=units,
                starts=[int(re.search(r'startAt="(\d+)"', t).group(1)) if 'startAt=' in t else 1  # type: ignore[union-attr]
                        for t in re.findall(r"<a:buAutoNum\b[^>]*>", x)], xml=x))  # startAt 기본값 1은 PowerPoint가 저장하지 않는다
    pos = {sid: i + 1 for i, (sid, _) in enumerate(order)}
    # 구역 목록에 지워진 슬라이드 id가 남아 있는 덱이 있다(PowerPoint는 무시함) — 없는 id는 건너뛴다
    sections = {n: [pos[s] for s in re.findall(r'<p14:sldId id="(\d+)"', b) if s in pos]
                for n, b in re.findall(r'<p14:section name="([^"]*)"[^>]*>(.*?)</p14:section>', pres, re.S)}
    return slides, sections


def deck_date(path: Path, cfg: dict[str, Any] | None = None) -> tuple[int, int, int] | None:
    """메인 구역 첫 슬라이드의 날짜. 날짜 글자가 없으면 None."""
    slides, sections = read_deck(path)
    spec: str | list[str] = "메인"
    if cfg:
        spec = next((s["section"] for s in cfg["steps"] if s["type"] == "main"), "메인")
    names = list(sections)
    found = match_sections(names, spec)
    idx = sections[names[found[0] - 1]] if found else []
    if not idx:
        idx = [1]
    m = DATE_RE.search(_norm(slides[idx[0] - 1].text))
    return tuple(int(g) for g in m.groups()) if m else None  # type: ignore[return-value]


# ──────────────────────────────────────────────────────────────
# 예배 종류 고르기
# ──────────────────────────────────────────────────────────────

def _year_decks(folder: Path, prefix: str) -> list[Path]:
    """folder에서 `<prefix>.pptx` 또는 `<prefix>-YYYY.pptx` 중 구역이 있는 덱을 연도 큰 순으로."""
    if not folder.is_dir():
        return []
    pat = re.compile(re.escape(prefix) + r"(?:-(\d{4}))?\.pptx$")
    found: list[tuple[int, Path]] = []
    for p in folder.iterdir():
        m = pat.fullmatch(p.name)
        if not m or not p.is_file():
            continue
        try:
            _, sections = read_deck(p)
        except Exception:
            continue
        if any(sections.values()):
            found.append((int(m.group(1) or 0), p))
    return [p for _, p in sorted(found, key=lambda t: t[0], reverse=True)]


def _find_moved_deck(name: str) -> list[Path]:
    """05 PPT 아래 어디로 옮겨졌든 같은 이름의 덱을 찾는다. `_`로 시작하는 폴더(_보관·_이전 등)는 뺀다."""
    root = worship_ppt_dir()
    if not root.is_dir():
        return []
    return sorted(p for p in root.rglob(name)
                  if p.is_file() and not any(part.startswith("_") for part in p.relative_to(root).parts[:-1]))


def weekly_deck_path(kind: str, year: int) -> tuple[Path, str | None]:
    """주일 작업 덱(주일낮예배-YYYY.pptx 등)의 경로와, 설정 폴더 밖에서 찾았을 때의 안내.
    설정 폴더(deck_<kind>.json의 folder)에 있으면 그것을 쓰고, 없으면 05 PPT 전체에서 같은 이름을 찾는다.
    한 곳에서만 찾으면 그것을 쓰고 안내를 돌려준다. 여러 곳이면 고르지 않고 WorshipPptError."""
    cfg = load_config(kind)
    name = cfg["deck_name"].format(year=year)
    expected = worship_ppt_dir() / cfg.get("folder", "") / name
    if expected.exists():
        return expected, None
    hits = _find_moved_deck(name)
    if len(hits) > 1:
        raise WorshipPptError(f"{name}이 05 PPT 안에 여러 개 있습니다 — 어느 것을 쓸지 정할 수 없습니다: "
                              + ", ".join(str(h) for h in hits)
                              + f". 하나만 남기거나 app/section_config/deck_{kind}.json의 folder를 고치세요.")
    if hits:
        return hits[0], (f"{name}이 설정 폴더({expected.parent})에 없어 {hits[0].parent}에서 찾아 썼습니다. "
                         f"덱을 옮겼다면 app/section_config/deck_{kind}.json의 folder를 맞춰 주세요.")
    return expected, None


def _weekly_plan(service: str, kind: str, sunday: date) -> ServicePlan:
    """주일 덱: 템플릿(예배 PPT/템플릿/<이름>-YYYY-템플릿.pptx)을 바탕으로 만들어 작업 덱(<이름>-YYYY.pptx)에 쓴다.
    템플릿이 없으면 예전처럼 작업 덱(새해 첫 주면 지난해 덱)을 바탕으로 한다."""
    cfg = load_config(kind)
    deck, moved = weekly_deck_path(kind, sunday.year)
    warnings = [moved] if moved else []
    tpl = weekly_template(cfg["name"], sunday.year)
    if tpl is not None:
        base = tpl
    elif deck.exists():
        base = deck
        warnings.append(f"템플릿({TEMPLATE_FOLDER}/{cfg['name']}-{sunday.year}-템플릿.pptx)이 없어 지난주 작업 덱을 바탕으로 만듭니다.")
    else:  # 새해 첫 주: 지난해 덱을 바탕으로 올해 덱을 만든다(같은 폴더에 저장)
        prev, prev_moved = weekly_deck_path(kind, sunday.year - 1)
        base = prev
        if prev.exists():
            if prev_moved:
                warnings.append(prev_moved)
        warnings.append(f"템플릿({TEMPLATE_FOLDER}/{cfg['name']}-{sunday.year}-템플릿.pptx)이 없어 {prev.name}을 바탕으로 만듭니다.")
    archive = week_archive_dir(sunday) / cfg["archive_name"].format(yyyymmdd=f"{sunday:%Y%m%d}")
    return ServicePlan(service=service, kind=kind, name=cfg["name"], deck=deck, base=base, archive=archive,
                       in_place=False, warnings=warnings)


def _special_plan(service: str, kind: str, prefix: str, sunday: date, label: str) -> ServicePlan | None:
    """절기·헌신 덱: 템플릿(예배 PPT/템플릿/<절기예배|헌신예배>/<이름>-템플릿.pptx)으로 그해 덱(<이름>-YYYY.pptx)을 만든다.
    템플릿이 없으면 예전처럼 그 폴더의 가장 최근 연도 덱을 제자리에서 바꾼다."""
    cfg = load_config(kind)
    folder = worship_ppt_dir() / cfg["folder"]
    archive = week_archive_dir(sunday) / f"{prefix}-{sunday:%Y%m%d}.pptx"
    tpl = special_template(kind, prefix)
    if tpl.is_file():
        deck = folder / f"{prefix}-{sunday.year}.pptx"
        plan = ServicePlan(service=service, kind=kind, name=prefix, deck=deck, base=tpl, archive=archive, in_place=False)
        plan.warnings.append(f"{label}: 템플릿 {tpl.name}으로 {cfg['folder']}/{deck.name}을 만듭니다.")
        return plan
    decks = _year_decks(folder, prefix)
    if not decks:
        return None
    deck = decks[0]
    plan = ServicePlan(service=service, kind=kind, name=prefix, deck=deck, base=deck, archive=archive, in_place=True)
    plan.warnings.append(f"{label}: 템플릿({TEMPLATE_FOLDER}/{Path(cfg['folder']).name}/{prefix}-템플릿.pptx)이 없어 "
                         f"{cfg['folder']}/{deck.name} 덱을 제자리에서 바꿉니다.")
    return plan


# ──────────────────────────────────────────────────────────────
# 지난주 덱 보관 — 이번 주 덱을 만들기 전에, 지난번에 만든(사람이 손본) 작업 덱을 그 주 설교 영상 폴더에 남긴다
# ──────────────────────────────────────────────────────────────

def _load_deck_log() -> dict[str, dict[str, Any]]:
    try:
        data = json.loads(DECK_LOG.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def _save_deck_log(log: dict[str, dict[str, Any]]) -> None:
    DECK_LOG.parent.mkdir(parents=True, exist_ok=True)
    tmp = DECK_LOG.with_name(DECK_LOG.name + ".tmp")
    tmp.write_text(json.dumps(log, ensure_ascii=False, indent=1), encoding="utf-8")
    tmp.replace(DECK_LOG)


def record_built_deck(plan: ServicePlan, sunday: date) -> None:
    """이번 주 덱을 만들었다고 적어 둔다 — 다음 주 실행이 이 덱을 plan.archive로 보관한다."""
    log = _load_deck_log()
    log[str(plan.deck)] = {"date": sunday.isoformat(), "archive": str(plan.archive), "archived": False}
    _save_deck_log(log)


def archive_previous_decks(sunday: date, plans: dict[str, ServicePlan]) -> tuple[list[str], list[str]]:
    """sunday 전 주에 만든 작업 덱을 그 주 설교 영상 폴더로 복사한다(있으면 덮어씀 — 사람이 손본 최종본이 맞다).
    기록(app/data/worship_deck_log.json)에 없는 주일 덱은 첫 슬라이드 날짜로 판단한다.
    돌려주는 값: (보관한 경로들, 경고들)."""
    import shutil

    log = _load_deck_log()
    done: list[str] = []
    warns: list[str] = []

    def copy(deck: Path, dest: Path) -> None:
        if (deck.parent / f"~${deck.name}").exists():
            warns.append(f"{deck.name}이 PowerPoint에 열려 있습니다 — 마지막으로 저장한 내용으로 보관했습니다: {dest}")
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(deck, dest)
        done.append(str(dest))

    for key, rec in log.items():
        if rec.get("archived"):
            continue
        try:
            built = date.fromisoformat(rec["date"])
        except (KeyError, ValueError):
            continue
        if built >= sunday:
            continue
        deck = Path(key)
        if deck.is_file():
            try:
                copy(deck, Path(rec["archive"]))
            except OSError as exc:
                warns.append(f"지난 덱을 보관하지 못했습니다({deck.name} → {rec['archive']}): {exc}")
                continue
        rec["archived"] = True

    for plan in plans.values():  # 기록이 없는 주일 덱(이 기능 전에 만든 것) — 첫 슬라이드 날짜로
        if str(plan.deck) in log or plan.kind not in ("sunday_day", "sunday_praise") or not plan.deck.is_file():
            continue
        try:
            old = deck_date(plan.deck)
        except Exception:  # noqa: BLE001 — 읽기 실패는 보관만 건너뛴다
            old = None
        if not old or date(*old) >= sunday:
            continue
        old_day = date(*old)
        dest = week_archive_dir(old_day) / load_config(plan.kind)["archive_name"].format(yyyymmdd=f"{old_day:%Y%m%d}")
        try:
            copy(plan.deck, dest)
        except OSError as exc:
            warns.append(f"지난 덱을 보관하지 못했습니다({plan.deck.name} → {dest}): {exc}")
            continue
        log[str(plan.deck)] = {"date": old_day.isoformat(), "archive": str(dest), "archived": True}
    _save_deck_log(log)
    return done, warns


def resolve_services(fields: dict[str, str], sunday: date) -> dict[str, ServicePlan]:
    """낮 자리(day)·찬양 자리(praise)에 쓸 덱을 고른다. 못 찾으면 주일 덱으로 하고 경고."""
    plans: dict[str, ServicePlan] = {}

    day_name = (fields.get("R_A_예배명") or "").strip()
    day: ServicePlan | None = None
    warn: list[str] = []
    if day_name:
        table: dict[str, str] = load_config("feast_day")["keywords"]
        prefix = next((p for k, p in table.items() if k in day_name), None)
        if prefix:
            day = _special_plan("day", "feast_day", prefix, sunday, f"절기예배 '{day_name}'")
        if day is None:
            warn.append(f"R_A_예배명 '{day_name}'에 맞는 절기예배 덱을 찾지 못해 주일낮예배 덱으로 만듭니다. "
                        "절기 순서가 다르면 직접 고치세요.")
    if day is None:
        day = _weekly_plan("day", "sunday_day", sunday)
        day.warnings += warn
    plans["day"] = day

    praise_name = (fields.get("R_B_예배명") or "").strip()
    praise: ServicePlan | None = None
    warn = []
    if "헌신예배" in praise_name:
        group = praise_name.split("헌신예배")[0].strip()
        if group:
            praise = _special_plan("praise", "devotion", group, sunday, f"헌신예배 '{praise_name}'")
        if praise is None:
            warn.append(f"R_B_예배명 '{praise_name}'에 맞는 헌신예배 덱(예배 PPT\\헌신예배\\{group or '?'}-YYYY.pptx)을 "
                        "찾지 못해 주일찬양예배 덱으로 만듭니다.")
    if praise is None:
        praise = _weekly_plan("praise", "sunday_praise", sunday)
        praise.warnings += warn
    plans["praise"] = praise
    return plans


# ──────────────────────────────────────────────────────────────
# COM 도우미
# ──────────────────────────────────────────────────────────────

class _Deck:
    """열린 프레젠테이션 + 구역 찾기. 구역은 지우지 않으므로 구역 번호는 작업 내내 그대로다."""

    def __init__(self, pres: Any) -> None:
        self.pres = pres
        sp = pres.SectionProperties
        self.names = [sp.Name(i) for i in range(1, sp.Count + 1)]

    def find(self, spec: str | list[str], many: bool = False) -> list[int]:
        return match_sections(self.names, spec, many)

    def slides(self, sec: int) -> list[int]:
        sp = self.pres.SectionProperties
        n = sp.SlidesCount(sec)
        return list(range(sp.FirstSlide(sec), sp.FirstSlide(sec) + n)) if n else []

    def slide(self, i: int) -> Any:
        return self.pres.Slides(i)

    def visible(self, sec: int) -> list[int]:
        return [i for i in self.slides(sec) if not _hidden(self.slide(i))]

    def ids(self, idx: list[int]) -> list[int]:
        return [self.slide(i).SlideID for i in idx]

    def by_id(self, sid: int) -> Any:
        return self.pres.Slides.FindBySlideID(sid)

    def insert(self, sec: int, source: Path, after: int | None = None, first: int = 1, last: int = -1) -> list[int]:
        """source 슬라이드를 구역 sec에 넣고 새 슬라이드 id를 돌려준다. after가 없으면 구역 끝.
        빈 구역이면 덱 끝에 넣은 뒤 구역 맨 앞으로 옮긴다."""
        cur = self.slides(sec)
        total = self.pres.Slides.Count
        at = after if after is not None else (cur[-1] if cur else total)
        n = self.pres.Slides.InsertFromFile(str(source), at, first, last)
        new_ids = [self.slide(at + k).SlideID for k in range(1, n + 1)]
        if not cur:
            for sid in reversed(new_ids):
                self.by_id(sid).MoveToSectionStart(sec)
        return new_ids

    def delete_ids(self, ids: list[int]) -> None:
        for sid in ids:
            self.by_id(sid).Delete()


def _hidden(slide: Any) -> bool:
    return bool(slide.SlideShowTransition.Hidden)


def _text_shapes(slide: Any) -> list[Any]:
    return [sh for sh in slide.Shapes if sh.HasTextFrame]


def _is_title(sh: Any) -> bool:
    try:
        return sh.PlaceholderFormat.Type in (1, 3)  # ppPlaceholderTitle, ppPlaceholderCenterTitle
    except Exception:
        return False


def _title_shape(slide: Any) -> Any:
    for sh in _text_shapes(slide):
        if _is_title(sh):
            return sh
    raise WorshipPptError(f"{slide.SlideIndex}번 슬라이드에 제목 상자가 없습니다.")


def _title_text(slide: Any) -> str:
    try:
        return _title_shape(slide).TextFrame.TextRange.Text
    except WorshipPptError:
        return ""


def _body_shape(slide: Any) -> Any:
    shapes = [sh for sh in _text_shapes(slide) if not _is_title(sh)]
    if not shapes:
        raise WorshipPptError(f"{slide.SlideIndex}번 슬라이드에 본문 상자가 없습니다.")
    return max(shapes, key=lambda sh: sh.Width * sh.Height)


def _text_of(slide: Any) -> str:
    out = []
    for sh in _text_shapes(slide):
        try:
            out.append(sh.TextFrame.TextRange.Text)
        except Exception:
            continue
    return "".join(out)


def _replace_spans(tr: Any, spans: list[tuple[int, int, str]]) -> None:
    """(0-기준 시작, 길이, 새 글자) — 뒤에서부터 바꿔 앞 위치가 밀리지 않게 한다. 글자 서식은 유지된다."""
    for start, length, new in sorted(spans, reverse=True):
        tr.Characters(start + 1, length).Text = new


def _is_numbered(tr: Any) -> bool:
    try:
        return tr.Paragraphs(1).ParagraphFormat.Bullet.Type == PP_BULLET_NUMBERED
    except Exception:
        return False


def _set_verses(slide: Any, verses: list[Any], lines: list[str] | None = None) -> bool:
    """본문 상자에 절 텍스트(문단마다 한 절). 자동 번호면 첫 절 번호를 시작 번호로. 자동 번호 여부를 돌려준다.
    lines를 주면 절 전체 대신 그 글을 넣는다(원고에서 인용한 부분만 보일 때)."""
    btr = _body_shape(slide).TextFrame.TextRange
    numbered = _is_numbered(btr)
    if lines and numbered:  # 자동 번호가 붙으므로 글 앞의 같은 절 번호("6  …")는 뺀다
        lines[0] = re.sub(rf"^\s*{verses[0].verse}\s+", "", lines[0])
    btr.Text = CR.join(lines if lines else [v.text for v in verses])
    if numbered:
        btr.ParagraphFormat.Bullet.StartValue = verses[0].verse  # 자동 번호 = 절 번호
    return numbered


def _ensure_bible(inp: DeckInputs) -> None:
    if inp.bible_csv is not None and scripture_engine._bible_index is None:
        scripture_engine.load_bible_index(inp.bible_csv)


def _lookup(reference: str) -> list[Any]:
    try:
        verses = scripture_engine.lookup_verses(reference)
    except scripture_engine.ScriptureError as exc:
        raise WorshipPptError(f"성경 구절 '{reference}'을 찾지 못했습니다: {exc}") from exc
    if not verses:
        raise WorshipPptError(f"성경 구절 '{reference}'에 해당하는 절이 없습니다.")
    return verses


def _missing(res: DeckResult, step: dict[str, Any], what: str) -> None:
    res.warnings.append(f"덱에 '{_spec_label(step['section'])}' 구역이 없어 {what}은(는) 건너뛰었습니다.")


# ──────────────────────────────────────────────────────────────
# 단계별 처리
# ──────────────────────────────────────────────────────────────

def _do_main(d: _Deck, cfg: dict[str, Any], step: dict[str, Any], inp: DeckInputs, res: DeckResult) -> None:
    want = DATE_RE.search(inp.fields.get(cfg["date_field"], ""))
    if not want:
        raise WorshipPptError(f"{cfg['date_field']} 값 '{inp.fields.get(cfg['date_field'], '')}'을 날짜로 읽지 못했습니다.")
    secs = d.find(step["section"])
    idx = d.slides(secs[0]) if secs else []
    if not idx:
        raise WorshipPptError(f"덱에 '{_spec_label(step['section'])}' 구역이 없거나 비어 있습니다(메인 날짜는 필수).")
    name = d.names[secs[0] - 1]
    for sh in _text_shapes(d.slide(idx[0])):
        tr = sh.TextFrame.TextRange
        m = DATE_RE.search(tr.Text)
        if not m:
            continue
        if m.group(0) != want.group(0):
            res.old_values.append((name, _norm(m.group(0))))
        _replace_spans(tr, [(m.start(k), len(m.group(k)), str(int(want.group(k)))) for k in (1, 2, 3)])
        res.expect.append({"type": "main", "section": name, "date": _norm(want.group(0))})
        return
    if step.get("required", True):
        raise WorshipPptError(f"'{name}' 구역 첫 슬라이드에서 'YYYY년 M월 D일'을 찾지 못했습니다.")
    res.warnings.append(f"'{name}' 슬라이드에 날짜 글자가 없어 그대로 두었습니다(그림이면 직접 확인하세요).")


def _hymn_number(step: dict[str, Any], inp: DeckInputs, res: DeckResult) -> tuple[int, str] | None:
    """(0-기준 순번, 찬송 번호). 번호가 모자라면 경고하고 None."""
    raw = inp.fields.get(step["field"], "")
    numbers = split_hymns(raw)
    index = step.get("index", 0)
    k = len(numbers) - 1 if index == "last" else int(index)
    need = max(step.get("min_count", 1), (k + 1) if index != "last" else 1)
    if len(numbers) < need or k < 0 or k >= len(numbers):
        res.warnings.append(f"{step['field']} 값 '{raw}'에 '{_spec_label(step['section'])}' 구역용 찬송 번호가 없어 "
                            "지난번 찬송을 그대로 두었습니다. 확인하세요.")
        return None
    return k, numbers[k]


def _week_hymns(cfg: dict[str, Any], inp: DeckInputs) -> set[str]:
    """이번 주 목차에서 이 덱이 쓰는 찬송 번호 전부(찬송·영광찬송 필드). 앞자리 0은 뗀다."""
    out: set[str] = set()
    for s in cfg["steps"]:
        if s["type"] in ("hymn", "glory_check"):
            out.update(str(int(n)) for n in split_hymns(inp.fields.get(s["field"], "")))
    return out


def _do_hymn(d: _Deck, cfg: dict[str, Any], step: dict[str, Any], inp: DeckInputs, res: DeckResult) -> None:
    secs = d.find(step["section"])
    if not secs:
        _missing(res, step, "찬송")
        return
    got = _hymn_number(step, inp, res)
    if got is None:
        return
    k, number = got
    sec, name = secs[0], d.names[secs[0] - 1]
    try:
        path = find_hymn_file(inp.hymn_dir, number)
    except FileMatchError as exc:
        extra = f" 후보: {', '.join(exc.candidates)}" if exc.candidates else ""
        raise WorshipPptError(f"{step['field']}의 {k + 1}번째 번호 '{number}': {exc}{extra} — '{name}' 구역") from exc
    idx = d.slides(sec)
    hymn = [i for i in idx if _norm(_text_of(d.slide(i))).startswith("찬송가")]
    labels = [i for i in idx if i not in hymn and HYMN_RE.search(_text_of(d.slide(i)))]
    for i in hymn[:1]:
        m = HYMN_RE.search(_text_of(d.slide(i)))
        if m and m.group(1) != number:
            old = f"찬송가{m.group(1)}장"
            res.old_values.append((name, old))
            # 이번 주 다른 찬송과 같은 번호면 덱 다른 곳(그 찬송 구역·고정 슬라이드)에 정상으로 있다
            if str(int(m.group(1))) in _week_hymns(cfg, inp):
                res.local_only.add(old)
    # 라벨 슬라이드("봉헌 찬송 찬송가 N장")가 있으면 그것이 제목 노릇을 하므로 파일 첫(제목) 슬라이드는 뺀다
    skip_title = bool(labels) if step.get("title", "auto") == "auto" else not step["title"]
    for i in labels:
        for sh in _text_shapes(d.slide(i)):
            tr = sh.TextFrame.TextRange
            spans = [(m.start(1), len(m.group(1)), number) for m in HYMN_RE.finditer(tr.Text)]
            if spans:
                _replace_spans(tr, spans)
    old_ids = d.ids(hymn)
    after = hymn[-1] if hymn else (labels[0] if labels else None)
    d.insert(sec, path, after=after, first=2 if skip_title else 1)
    d.delete_ids(old_ids)
    res.expect.append({"type": "hymn", "section": name, "file": str(path), "number": number, "skip_title": skip_title})


def _resp_title(path: Path) -> str:
    return path.stem.split("_", 1)[1] if "_" in path.stem else path.stem


def _resp_number(path: Path) -> str:
    m = re.search(r"\d+", path.stem)
    return str(int(m.group(0))) if m else path.stem


def _resp_by_title(directory: Path, title: str) -> list[Path]:
    hits = [p for p in sorted(directory.iterdir())
            if p.is_file() and p.suffix.lower() == ".pptx" and p.name.startswith("교독문")
            and _norm(_resp_title(p)) == _norm(title)]
    return hits


def _pick_responsive(inp: DeckInputs, number: str, title: str, res: DeckResult, sec_name: str) -> Path | None:
    err = ""
    try:
        path: Path | None = find_responsive_file(inp.responsive_dir, number)
    except FileMatchError as exc:
        path = None
        err = str(exc)
    if path is not None and (not title or _norm(_resp_title(path)) == _norm(title)):
        return path
    if path is not None:  # 번호와 본문이 다르면 번호를 따른다(2026-12-12 사용자 확정 — 1309호 84번 히브리서 11장)
        hits = _resp_by_title(inp.responsive_dir, title)
        other = f" (본문 '{title}'은 {', '.join(_resp_number(h) + '번' for h in hits)}입니다)" if hits else ""
        res.warnings.append(f"주보 교독문 {number}번 파일 제목은 '{_resp_title(path)}'인데 주보의 교독문 본문은 "
                            f"'{title}'입니다{other}. 번호대로 {number}번을 썼습니다. 주보를 확인하세요.")
        return path
    # 번호로 파일을 못 찾았을 때만 본문 제목으로 찾는다
    hits = _resp_by_title(inp.responsive_dir, title) if title else []
    if len(hits) == 1:
        alt = _resp_number(hits[0])
        res.warnings.append(f"주보 교독문 {number}번 파일을 찾지 못해({err}) 본문 '{title}'에 맞는 {alt}번을 썼습니다. "
                            "주보를 확인하세요.")
        return hits[0]
    if len(hits) > 1:
        res.warnings.append(f"'{sec_name}' 구역: {err} 본문 '{title}'에 맞는 파일도 여럿입니다"
                            f"({', '.join(p.name for p in hits)}). 지난번 교독문을 그대로 두었습니다.")
    else:
        res.warnings.append(f"'{sec_name}' 구역: {err} 지난번 교독문을 그대로 두었습니다.")
    return None


def _do_responsive(d: _Deck, cfg: dict[str, Any], step: dict[str, Any], inp: DeckInputs, res: DeckResult) -> None:
    secs = d.find(step["section"], many=True)
    if not secs:
        _missing(res, step, "교독문")
        return
    raw = inp.fields.get(step["number_field"], "")
    numbers = re.findall(r"\d+", raw)
    titles = [t.strip() for t in (inp.fields.get(step["title_field"], "") or "").split(",")]
    if not numbers:
        res.warnings.append(f"{step['number_field']}이(가) 비어 있어 교독문은 지난번 그대로 두었습니다.")
        return
    if len(numbers) > len(secs):
        res.warnings.append(f"교독문 번호가 {len(numbers)}개인데 덱의 교독문 구역은 {len(secs)}개라 "
                            f"{', '.join(numbers[len(secs):])}번은 넣지 못했습니다.")
    if len(numbers) < len(secs):
        rest = ", ".join(d.names[s - 1] for s in secs[len(numbers):])
        res.warnings.append(f"교독문 번호가 {len(numbers)}개뿐이라 '{rest}' 구역은 지난번 그대로입니다. 필요 없으면 숨기세요.")
    for k, (sec, number) in enumerate(zip(secs, numbers)):
        name = d.names[sec - 1]
        title = titles[k] if len(titles) == len(numbers) else (titles[0] if k == 0 and len(titles) == 1 else "")
        path = _pick_responsive(inp, number, title, res, name)
        if path is None:
            continue
        idx = d.slides(sec)
        for i in idx[:1]:
            m = RESP_RE.search(_text_of(d.slide(i)))
            if m and m.group(1) != _resp_number(path):
                res.old_values.append((name, f"교독문{m.group(1)}번"))
        old_ids = d.ids(idx)
        d.insert(sec, path)
        d.delete_ids(old_ids)
        res.expect.append({"type": "responsive", "section": name, "file": str(path)})


def _rename_prayer(slide: Any, new: str, res: DeckResult, sec_name: str) -> None:
    for sh in _text_shapes(slide):
        if _is_title(sh):
            continue
        tr = sh.TextFrame.TextRange
        old_tokens = list(re.finditer(r"\S+", tr.Text))
        new_tokens = new.split()
        if not old_tokens:
            continue
        if _norm(tr.Text) != _norm(new):
            res.old_values.append((sec_name, _norm(tr.Text)))
        if len(old_tokens) == len(new_tokens):
            _replace_spans(tr, [(m.start(), len(m.group(0)), t) for m, t in zip(old_tokens, new_tokens)])
        else:
            tr.Text = new
        return


def _prayer_body(slide: Any) -> str:
    return "".join(sh.TextFrame.TextRange.Text for sh in _text_shapes(slide) if not _is_title(sh))


def _do_prayer(d: _Deck, cfg: dict[str, Any], step: dict[str, Any], inp: DeckInputs, res: DeckResult) -> None:
    secs = d.find(step["section"])
    if not secs:
        _missing(res, step, "기도")
        return
    sec, name = secs[0], d.names[secs[0] - 1]
    new = inp.fields.get(step["field"], "").strip()
    idx = d.slides(sec)
    rep = [i for i in idx if _norm(_text_of(d.slide(i))).startswith("대표기도")]

    if step.get("mode", "rename") == "rename":
        if not new:
            res.warnings.append(f"{step['field']}(대표기도)가 비어 있어 지난번 그대로 두었습니다.")
            return
        vis = [i for i in rep if not _hidden(d.slide(i))]
        if not vis:
            raise WorshipPptError(f"'{name}' 구역에서 보이는 '대표 기도' 슬라이드를 찾지 못했습니다.")
        _rename_prayer(d.slide(vis[0]), new, res, name)
        res.expect.append({"type": "prayer", "mode": "rename", "section": name, "text": _norm(new)})
        return

    # select: 목양기도면 목양 기도 슬라이드만, 아니면 이름이 같은 대표기도 슬라이드만 보인다
    pastoral = [i for i in idx if _norm(_text_of(d.slide(i))).startswith("목양기도")]
    kind = inp.fields.get(step.get("kind_field", ""), "").strip()
    if "목양" in kind:
        if not pastoral:
            res.warnings.append(f"'{name}' 구역에 '목양 기도' 슬라이드가 없어 기도 슬라이드는 그대로 두었습니다.")
            return
        show = pastoral[:1]
        text = "목양기도"
    else:
        if not new:
            res.warnings.append(f"{step['field']}(대표기도자)가 비어 있어 기도 슬라이드는 그대로 두었습니다.")
            return
        same = [i for i in rep if _norm(_prayer_body(d.slide(i))) == _norm(new)]
        if same:
            show = same[:1]
        elif rep:
            show = rep[:1]
            _rename_prayer(d.slide(rep[0]), new, res, name)
            res.warnings.append(f"'{name}' 구역에 '{new}' 대표기도 슬라이드가 없어 첫 대표기도 슬라이드의 이름을 바꿨습니다.")
        else:
            res.warnings.append(f"'{name}' 구역에 대표기도 슬라이드가 없어 '{new}' 슬라이드를 만들지 못했습니다. 직접 넣으세요.")
            return
        text = _norm(new)
    for i in rep + pastoral:
        d.slide(i).SlideShowTransition.Hidden = 0 if i in show else -1
    res.expect.append({"type": "prayer", "mode": "select", "section": name, "text": text})


def _ref_spans(text: str, ref: scripture_engine.TextReference) -> tuple[list[tuple[int, int, str]], str] | None:
    """슬라이드 글의 '책 N장 M절'에서 책·장 번호·장|편·절만 바꿀 위치(글자 서식 유지). 시편은 '편'으로 바뀐다."""
    m = REF_RE.search(text)
    if not m:
        return None
    spans = [(m.start(1), len(m.group(1)), ref.book), (m.start(2), len(m.group(2)), ref.chapter),
             (m.start(3), len(m.group(3)), ref.unit), (m.start(4), len(m.group(4)), ref.verses)]
    return spans, m.group(0)


def _sermon_layout(d: _Deck, step: dict[str, Any]) -> dict[str, Any] | None:
    """성경봉독·본문·설교 제목 슬라이드 위치. 봉독 구역이 없으면 None."""
    rsecs = d.find(step["reading_section"])
    tsecs = d.find(step["title_section"])
    if not rsecs:
        return None
    rsec = rsecs[0]
    tsec = tsecs[0] if tsecs else None
    vis = d.visible(rsec)
    reading = next((i for i in vis if _norm(_text_of(d.slide(i))).startswith("성경봉독")), None)
    verses: list[int] = []
    title: int | None = None
    if reading is not None:
        for i in [v for v in vis if v > reading]:
            if REF_RE.search(_title_text(d.slide(i))):
                verses.append(i)
            else:
                break
    after = verses[-1] if verses else (reading or 0)
    if tsec == rsec:
        rest = [i for i in vis if i > after]
        title = next((i for i in rest if "설교" in _text_of(d.slide(i))), rest[0] if rest else None)
    elif tsec is not None:
        # 보통 마지막 보이는 슬라이드가 제목이다. 구역 목록이 어긋난 덱은 목차·참조가 뒤에 붙어 있어
        # 부제에 '설교'가 있는 마지막 슬라이드를 먼저 본다.
        tvis = d.visible(tsec)
        hits = [i for i in tvis if "설교" in _text_of(d.slide(i))]
        title = hits[-1] if hits else (tvis[-1] if tvis else None)
    return {"rsec": rsec, "tsec": tsec, "reading": reading, "verses": verses, "title": title}


def _switch_title_variant(d: _Deck, lay: dict[str, Any], series: str, mode: str, res: DeckResult) -> None:
    """설교 제목 슬라이드는 '강해용'(부제에 'OO 강해 (N)')과 '강해 없는 용'이 숨김으로 번갈아 있다.
    이번 주 강해 표시가 비었으면 강해 없는 용을, 있으면(부제를 바꾸는 덱만) 강해용을 보이고 다른 쪽은 숨긴다.
    고른 슬라이드를 lay["title"]로 바꾼다. 맞는 슬라이드가 없으면 지금 보이는 것을 그대로 쓴다."""
    cur = lay["title"]
    sec = lay["tsec"] or lay["rsec"]
    if cur is None or sec is None:
        return
    skip = {lay["reading"], *lay["verses"]}
    cands = [i for i in d.slides(sec) if i not in skip and "설교" in _text_of(d.slide(i))]
    if lay["tsec"] in (None, lay["rsec"]):  # 같은 구역이면 본문 뒤 슬라이드만 제목 후보다
        after = max([i for i in skip if i] or [0])
        cands = [i for i in cands if i > after]
    plain = [i for i in cands if not SUB_SERIES_RE.search(_text_of(d.slide(i)))]
    with_series = [i for i in cands if i not in plain]
    want = plain if not series else (with_series if mode == "subtitle" else [])
    if not want or cur in want:
        return
    target = want[-1]
    d.slide(target).SlideShowTransition.Hidden = 0
    for i in cands:
        if i != target and not _hidden(d.slide(i)):
            d.slide(i).SlideShowTransition.Hidden = -1
    lay["title"] = target
    kind = "강해 없는" if not series else "강해"
    res.warnings.append(f"설교 제목 슬라이드를 {kind} 것({target}번)으로 바꿔 보이고 {cur}번은 숨겼습니다.")


def _do_sermon(d: _Deck, cfg: dict[str, Any], step: dict[str, Any], inp: DeckInputs, res: DeckResult) -> None:
    f = inp.fields
    reference = f.get(step["reference_field"], "").strip()
    rm = scripture_engine.find_text_reference(reference)
    if rm is None:
        raise WorshipPptError(f"성경 본문 '{reference}'을 '책 N장 M~K절'(시편은 '시편 N편 M~K절') 형식으로 읽지 못했습니다.")
    book = rm.book
    page = PAGE_RE.search(f.get(step["page_field"], "").replace(" ", ""))
    raw_title = f.get(step["title_field"], "").strip()
    title = title_one_line(raw_title)  # 비교·검증용(줄바꿈 없이)
    if not title:
        raise WorshipPptError(f"{step['title_field']}(설교 제목)이 비어 있습니다.")
    series = f.get(step.get("series_field", ""), "").strip()
    _ensure_bible(inp)
    verses = _lookup(reference)

    lay = _sermon_layout(d, step)
    if lay is None:
        res.warnings.append(f"덱에 '{_spec_label(step['reading_section'])}' 구역이 없어 성경봉독·설교는 건너뛰었습니다.")
        return
    rname = d.names[lay["rsec"] - 1]
    tname = d.names[lay["tsec"] - 1] if lay["tsec"] else None
    exp: dict[str, Any] = {"type": "sermon", "reading_section": rname, "title_section": tname,
                           "reference": rm.compact, "page": page.group(0) if page else None,
                           "title": None, "verses": None, "series": None}

    _switch_title_variant(d, lay, series, step.get("series_mode", "warn"), res)
    exp["no_series"] = not series

    # 설교 제목 (아래부터 바꿔야 위 번호가 안 밀린다)
    if lay["title"] is None:
        res.warnings.append(f"'{_spec_label(step['title_section'])}' 구역에서 설교 제목 슬라이드를 찾지 못해 건너뛰었습니다.")
    else:
        slide = d.slide(lay["title"])
        tshape = _title_shape(slide)
        old_title = tshape.TextFrame.TextRange.Text.replace(LINE_BREAK, " ").strip()
        if _norm(old_title) != _norm(title):
            res.old_values.append((tname or rname, _norm(old_title)))
        tshape.TextFrame.TextRange.Text = break_title(raw_title, step.get("title_line_chars", 0))
        exp["title"] = title
        leader = f.get(step.get("leader_field", ""), "").strip()
        if leader and _norm(leader) not in _norm(_text_of(slide)):
            res.warnings.append(f"설교 제목 슬라이드의 설교자가 '{leader}'와 다릅니다. 직접 확인하세요.")
        mode = step.get("series_mode", "warn")
        sub = [sh for sh in _text_shapes(slide) if not _is_title(sh)]
        if mode == "subtitle":
            done = False
            for sh in sub:
                tr = sh.TextFrame.TextRange
                m = SUB_SERIES_RE.search(tr.Text)
                if not m:
                    continue
                done = True
                if not series:
                    res.warnings.append(f"강해 표시가 비었는데 설교 제목 슬라이드 부제에 '{m.group(0)}'가 있습니다. 확인하세요.")
                    break
                sm = SERIES_RE.search(series)
                if _norm(m.group(0)) != _norm(f"{book}{series}"):
                    res.old_values.append((tname or rname, _norm(m.group(0))))
                if sm:  # 책 이름과 번호만 바꿔 글자 서식을 살린다
                    _replace_spans(tr, [(m.start(1), len(m.group(1)), book), (m.start(2), len(m.group(2)), sm.group(1))])
                else:
                    _replace_spans(tr, [(m.start(), len(m.group(0)), f"{book} {series}")])
                exp["series"] = _norm(f"{book}{series}")
                break
            if series and not done:
                res.warnings.append(f"강해 표시 '{series}'가 있지만 설교 제목 슬라이드 부제에 강해 표기가 없어 넣지 않았습니다.")
        elif series:
            res.warnings.append(f"강해 표시 '{series}'가 있지만 설교 제목 슬라이드에는 넣지 않았습니다. 확인하세요.")

    # 본문 슬라이드 수 맞추기
    verse_idx = list(lay["verses"])
    per = cfg["verses_per_slide"]
    if not verse_idx:
        res.warnings.append(f"'{rname}' 구역에 본문 슬라이드(성경 봉독 다음, 제목이 '책 N장 M절')가 없어 본문은 넣지 못했습니다.")
    elif verse_idx != list(range(verse_idx[0], verse_idx[-1] + 1)):
        raise WorshipPptError(f"'{rname}' 구역의 본문 슬라이드가 연속되지 않습니다: {verse_idx}")
    else:
        need = math.ceil(len(verses) / per)
        while len(verse_idx) < need:
            d.slide(verse_idx[-1]).Duplicate()
            verse_idx.append(verse_idx[-1] + 1)
        while len(verse_idx) > need:
            d.slide(verse_idx.pop()).Delete()
        numbered: list[bool] = []
        for k, idx in enumerate(verse_idx):
            slide = d.slide(idx)
            ttr = _title_shape(slide).TextFrame.TextRange
            got = _ref_spans(ttr.Text, rm)
            if got is None:
                raise WorshipPptError(f"{idx}번 본문 슬라이드 제목에서 '책 N장 M절'을 찾지 못했습니다: {ttr.Text!r}")
            spans, old_ref = got
            if _norm(old_ref) != _norm(rm.compact):
                res.old_values.append((rname, _norm(old_ref)))
            _replace_spans(ttr, spans)
            numbered.append(_set_verses(slide, verses[k * per:(k + 1) * per]))
        exp["verses"] = [(v.verse, v.text) for v in verses]
        exp["per"] = per
        exp["numbered"] = numbered

    # 성경 봉독 슬라이드
    if lay["reading"] is None:
        res.warnings.append(f"'{rname}' 구역에서 '성경 봉독' 슬라이드를 찾지 못했습니다.")
    else:
        for sh in _text_shapes(d.slide(lay["reading"])):
            tr = sh.TextFrame.TextRange
            got = _ref_spans(tr.Text, rm)
            if got is None:
                continue
            spans, old_ref = got
            if _norm(old_ref) != _norm(rm.compact):
                res.old_values.append((rname, _norm(old_ref)))
            pm = PAGE_RE.search(tr.Text)
            if page and pm:
                spans += [(pm.start(1), 1, page.group(1)), (pm.start(2), len(pm.group(2)), page.group(2))]
            elif not page:
                res.warnings.append(f"{step['page_field']} 값을 '신약 N쪽' 형식으로 읽지 못해 쪽수는 그대로 두었습니다.")
            _replace_spans(tr, spans)
    res.expect.append(exp)


def _units(text: str) -> list[tuple[int, int]]:
    """문단(\\r)·줄바꿈(\\v)으로 나눈 글자 구간 (0-기준 시작, 길이). 빈 구간은 뺀다."""
    out, pos = [], 0
    for part in re.split(r"[\r\v]", text):
        if part.strip():
            out.append((pos, len(part)))
        pos += len(part) + 1
    return out


FIT_MIN_SCALE = 0.7  # 목차 글자를 본보기 크기의 몇 배까지 줄일지
FIT_STEP = 0.05
FIT_TOLERANCE = 1.0  # pt — 이만큼 넘치는 것은 넘침으로 보지 않는다


def _overflow(sh: Any) -> float:
    """본문 글 높이가 상자 안쪽 높이(위아래 여백 뺀 것)를 넘는 양(pt). 음수면 남는다."""
    tf = sh.TextFrame
    try:
        height = sh.TextFrame2.TextRange.BoundHeight
    except Exception:
        height = tf.TextRange.BoundHeight
    return height - (sh.Height - tf.MarginTop - tf.MarginBottom)


def _fit_outline(shapes: list[Any], res: DeckResult, sec_name: str, count: int) -> None:
    """목차 본문 상자들(소제목마다 한 장)이 넘치면 모든 장의 글자 크기를 똑같이 단계적으로 줄인다
    (본보기 크기의 FIT_MIN_SCALE까지). 강조 줄이 굵어 줄바꿈이 달라질 수 있어 가장 넘치는 장을 기준으로 한다.
    '도형을 넘치면 글자 크기 줄이기'(자동 맞춤)는 COM으로 글을 바꾸면 바로 적용되지 않아 직접 줄인다."""
    if max(_overflow(sh) for sh in shapes) <= FIT_TOLERANCE:
        return
    # 글자 크기가 섞인 상자도 있어 구간(시작, 길이)마다 본래 크기를 기억해 같은 비율로 줄인다
    orig = [[(r.Start, r.Length, r.Font.Size) for r in sh.TextFrame.TextRange.Runs()] for sh in shapes]
    scale = 1.0
    while scale - FIT_STEP >= FIT_MIN_SCALE - 1e-9:
        scale = round(scale - FIT_STEP, 2)
        for sh, runs in zip(shapes, orig):
            tr = sh.TextFrame.TextRange
            for start, length, size in runs:
                tr.Characters(start, length).Font.Size = round(size * scale * 2) / 2  # 0.5pt 단위
        if max(_overflow(sh) for sh in shapes) <= FIT_TOLERANCE:
            res.warnings.append(f"'{sec_name}' 구역: 설교 소제목 {count}개가 상자를 넘쳐 목차 글자 크기를 "
                                f"{round(scale * 100)}%로 줄였습니다. 미리보기로 확인하세요.")
            return
    res.warnings.append(f"'{sec_name}' 구역: 설교 소제목 {count}개가 목차 글자 크기를 {round(FIT_MIN_SCALE * 100)}%로 "
                        "줄여도 상자를 넘칩니다. 소제목을 줄이거나 슬라이드를 직접 고치세요.")


def _do_outline(d: _Deck, cfg: dict[str, Any], step: dict[str, Any], inp: DeckInputs, res: DeckResult) -> None:
    secs = d.find(step["section"])
    if not secs:
        _missing(res, step, "설교목차")
        return
    sec, name = secs[0], d.names[secs[0] - 1]
    title = title_one_line(inp.fields.get(step["title_field"], ""))  # 목차 머리는 한 줄('^' → 띄어쓰기)
    series = inp.fields.get(step.get("series_field", ""), "").strip()
    if inp.outline is None:
        res.warnings.append("설교 소제목이 없어 설교목차는 지난번 그대로 두었습니다.")
        res.kept_sections.add(name)
        return
    if not inp.outline:
        raise WorshipPptError("설교 소제목 목록이 비어 있습니다.")
    visible = d.visible(sec)
    sermon = next((s for s in cfg["steps"] if s["type"] == "sermon"), None)
    if sermon is not None:  # 설교 제목과 같은 구역이면 제목 슬라이드 뒤만 목차다
        lay = _sermon_layout(d, sermon)
        if lay and lay["title"] is not None and sec in (lay["rsec"], lay["tsec"]):
            visible = [i for i in visible if i > lay["title"]]
    if not visible:
        res.warnings.append(f"'{name}' 구역에 보이는 목차 슬라이드가 없어(본보기 필요) 설교목차는 건너뛰었습니다.")
        return
    tpl = visible[0]
    ttr = _title_shape(d.slide(tpl)).TextFrame.TextRange
    old_title = ttr.Text.strip()
    pm = re.match(r"\s*(강해\s*\(\s*(\d+)\s*\))\s*", ttr.Text)
    old_main = ttr.Text[pm.end():] if pm else old_title
    if _norm(old_main) != _norm(title):
        res.old_values.append((name, _norm(old_main)))
    # 본보기에만 번호가 빠진 덱이 있다(2025 덱) — 같은 구역 다른 목차 슬라이드에 "1. " 글자 번호가 있으면 따른다
    others_numbered = False
    for i in d.slides(sec):
        if i == tpl:
            continue
        try:
            otext = _body_shape(d.slide(i)).TextFrame.TextRange.Text
        except Exception:
            continue
        ounits = _units(otext)
        if len(ounits) >= 2 and all(NUM_PREFIX_RE.match(otext[s:s + n]) for s, n in ounits):
            others_numbered = True
            break
    for i in reversed(visible[1:]):
        d.slide(i).Delete()
    slide = d.slide(tpl)
    ttr = _title_shape(slide).TextFrame.TextRange
    if pm:  # "강해 (14) 제목" — 강해 부분과 제목 부분을 따로 바꿔 글자 서식을 살린다
        spans = [(pm.end(), len(ttr.Text) - pm.end(), title)]
        sm = SERIES_RE.search(series)
        if not series:
            spans.append((0, pm.end(), ""))
        elif sm:
            spans.append((pm.start(2), len(pm.group(2)), sm.group(1)))
        else:
            spans.append((pm.start(1), len(pm.group(1)), series))
        _replace_spans(ttr, spans)
        want_title = _norm(f"{series}{title}")
    else:
        ttr.Text = title
        want_title = _norm(title)
    tr = _body_shape(slide).TextFrame.TextRange

    def style(rng: Any) -> dict[str, Any]:
        f = rng.Font
        return {"name": f.Name, "name_fe": f.NameFarEast, "bold": f.Bold, "rgb": f.Color.RGB,
                "theme": f.Color.ObjectThemeColor, "bright": f.Color.Brightness}

    text = tr.Text
    spans = _units(text)
    styles = [style(tr.Characters(s + 1, n)) for s, n in spans]
    keys = [(st["rgb"], st["theme"]) for st in styles]
    normal_key = max(set(keys), key=keys.count)
    normal = next(st for st in styles if (st["rgb"], st["theme"]) == normal_key)
    strong = next((st for st in styles if (st["rgb"], st["theme"]) != normal_key), None)
    if strong is None:
        strong = dict(normal, bold=True)
        res.warnings.append("목차 본보기 슬라이드에 강조 서식이 없어 굵게만 강조했습니다.")
    # 소제목이 한 문단 안 줄바꿈이면 줄바꿈으로, 문단마다면 문단으로. "1. " 번호가 글자로 있으면 붙인다.
    sep = CR if CR in text.strip() else LINE_BREAK
    numbering = step.get("numbering", "auto")  # auto | literal | none
    if numbering == "literal":
        numbered = not _is_numbered(tr)
    elif numbering == "none":
        numbered = False
    else:
        numbered = (bool(spans) and all(NUM_PREFIX_RE.match(text[s:s + n]) for s, n in spans)) or (
            others_numbered and not _is_numbered(tr))
    points = [f"{k + 1}. {p}" if numbered else p for k, p in enumerate(inp.outline)]
    tr.Text = sep.join(points)

    def apply(rng: Any, st: dict[str, Any]) -> None:
        f = rng.Font
        f.Name, f.NameFarEast, f.Bold = st["name"], st["name_fe"], st["bold"]
        if st["theme"] > 0:
            f.Color.ObjectThemeColor = st["theme"]
            f.Color.Brightness = st["bright"]
        else:
            f.Color.RGB = st["rgb"]

    for _ in range(len(points) - 1):
        slide.Duplicate()  # 바로 뒤에 붙어 같은 구역에 남는다
    new_spans = _units(sep.join(points))
    for k in range(len(points)):
        body = _body_shape(d.slide(tpl + k)).TextFrame.TextRange
        for n_, (s, ln) in enumerate(new_spans):  # 뒤 줄바꿈 글자도 그 줄 서식으로
            apply(body.Characters(s + 1, ln + (n_ < len(new_spans) - 1)), strong if n_ == k else normal)
    _fit_outline([_body_shape(d.slide(tpl + k)) for k in range(len(points))], res, name, len(points))
    rgb = strong["rgb"] if strong["theme"] <= 0 else None
    res.expect.append({"type": "outline", "section": name, "title": want_title, "points": points,
                       "strong_hex": f"{rgb & 0xFF:02X}{(rgb >> 8) & 0xFF:02X}{(rgb >> 16) & 0xFF:02X}"
                       if rgb is not None else None})


def _do_references(d: _Deck, cfg: dict[str, Any], step: dict[str, Any], inp: DeckInputs, res: DeckResult) -> None:
    secs = d.find(step["section"])
    if not secs:
        _missing(res, step, "참조 구절")
        return
    sec, name = secs[0], d.names[secs[0] - 1]
    if inp.references is None:
        res.warnings.append(f"참조 구절 목록이 없어 '{name}' 구역은 지난번 참조 구절이 그대로 남아 있습니다. 확인하세요.")
        res.kept_sections.add(name)
        return
    idx = d.slides(sec)
    if not idx:
        res.warnings.append(f"'{name}' 구역이 비어 있어(본보기 슬라이드 필요) 참조 구절을 넣지 못했습니다.")
        return
    vis = [i for i in idx if not _hidden(d.slide(i))]
    tpl = vis[0] if vis else idx[0]
    olds = [_norm(_title_text(d.slide(i))) for i in vis]
    for i in reversed(idx):
        if i != tpl:
            d.slide(i).Delete()
    tpl = d.slides(sec)[0]
    if not inp.references:
        d.slide(tpl).SlideShowTransition.Hidden = -1
        res.warnings.append(f"참조 구절이 없어 '{name}' 구역 슬라이드를 숨겼습니다.")
        res.expect.append({"type": "references", "section": name, "items": []})
        return
    _ensure_bible(inp)
    # "책 N장 M절 :: 보일 글" — 원고에서 인용한 부분만 보이게 할 때(줄바꿈은 문단). 글이 없으면 절 전체.
    found = []
    for r in inp.references:
        ref, _, shown = r.partition("::")
        lines = [ln.strip() for ln in shown.strip().splitlines() if ln.strip()] or None
        found.append((_lookup(ref.strip()), lines))
    d.slide(tpl).SlideShowTransition.Hidden = 0
    for _ in range(len(found) - 1):
        d.slide(tpl).Duplicate()
    items = []
    for k, (verses, lines) in enumerate(found):
        slide = d.slide(tpl + k)
        label = scripture_engine.format_reference_label(verses)
        _title_shape(slide).TextFrame.TextRange.Text = label
        numbered = _set_verses(slide, verses, lines)
        shown = [(verses[0].verse, ln) for ln in lines] if lines else [(v.verse, v.text) for v in verses]
        items.append({"title": _norm(label), "verses": shown, "numbered": numbered})
    new_titles = {it["title"] for it in items}
    for o in olds:
        if o and o not in new_titles:
            res.old_values.append((name, o))
    res.expect.append({"type": "references", "section": name, "items": items})


def _do_ads(d: _Deck, cfg: dict[str, Any], step: dict[str, Any], inp: DeckInputs, res: DeckResult) -> None:
    secs = d.find(step["section"])
    if not secs:
        _missing(res, step, "광고")
        return
    sec, name = secs[0], d.names[secs[0] - 1]
    if inp.skip_ads:
        res.warnings.append("광고는 지난번 그대로 두었습니다(--skip-ads).")
        res.kept_sections.add(name)
        return
    if inp.ads_deck is None or not inp.ads_deck.exists():
        raise WorshipPptError(f"광고를 가져올 낮예배 덱이 없습니다: {inp.ads_deck}")
    day_slides, day_sections = read_deck(inp.ads_deck)
    names = list(day_sections)
    found = match_sections(names, step["day_section"])
    idx = day_sections[names[found[0] - 1]] if found else []
    if not idx:
        raise WorshipPptError(f"낮예배 덱({inp.ads_deck.name})에 '{step['day_section']}' 구역이 없거나 비어 있습니다.")
    if idx != list(range(idx[0], idx[-1] + 1)):
        raise WorshipPptError(f"낮예배 덱의 '{step['day_section']}' 구역 슬라이드가 연속되지 않습니다: {idx}")
    if inp.ads_check_date:
        want = DATE_RE.search(_norm(inp.fields.get(cfg["date_field"], "")))
        got = deck_date(inp.ads_deck)
        if not want or got != tuple(int(g) for g in want.groups()):
            raise WorshipPptError(f"낮예배 덱({inp.ads_deck.name})이 이번 주 것이 아닙니다(덱 날짜 {got}). "
                                  "낮예배 PPT를 먼저 만들거나 --skip-ads로 광고를 건너뛰세요.")
    old_ids = d.ids(d.slides(sec))
    d.insert(sec, inp.ads_deck, first=idx[0], last=idx[-1])
    d.delete_ids(old_ids)
    res.expect.append({"type": "ads", "section": name, "media": [day_slides[i - 1].media for i in idx]})


def _do_glory_check(d: _Deck, cfg: dict[str, Any], step: dict[str, Any], inp: DeckInputs, res: DeckResult) -> None:
    raw = inp.fields.get(step["field"], "")
    nums = split_hymns(raw)
    if not nums:
        return
    secs = d.find(step["section"], many=True)
    names = [d.names[s - 1] for s in secs]
    if not any(re.search(rf"\b{nums[0]}\s*장", n) for n in names):
        res.warnings.append(f"영광찬송 {nums[0]}장 구역이 덱에 없습니다(있는 구역: {', '.join(names) or '없음'}). "
                            "영광찬송은 자동으로 바꾸지 않으니 직접 확인하세요.")


STEPS = {"main": _do_main, "hymn": _do_hymn, "responsive": _do_responsive, "prayer": _do_prayer,
         "sermon": _do_sermon, "outline": _do_outline, "references": _do_references, "ads": _do_ads,
         "glory_check": _do_glory_check}


NO_SECTION = ""  # old_values의 구역 이름 — 원본 덱에서 어느 구역에도 들지 않았던 슬라이드


def _orphan_hymns(base: Path, cfg: dict[str, Any], inp: DeckInputs, res: DeckResult) -> None:
    """구역이 깨진 덱: 구역 목록(zip)에 없는 보이는 찬송 슬라이드는 PowerPoint가 앞 구역에 붙여 보여 주므로,
    찬송 구역이 비어 보이고 지난번 찬송이 다른 구역에 그대로 남는다. 그 번호가 이번 주 찬송이 아니면
    지난번 값으로 적어 검증(덱 전체 보이는 슬라이드)에서 잡히게 한다."""
    try:
        slides, sections = read_deck(base)
    except Exception:
        return
    if not any(sections.values()):
        return
    owned = {i for idx in sections.values() for i in idx}
    week = _week_hymns(cfg, inp)
    for i, s in enumerate(slides, 1):
        m = re.match(r"찬송가(\d+)장", _norm(s.text))
        if i in owned or s.hidden or not m or str(int(m.group(1))) in week:
            continue
        old = (NO_SECTION, f"찬송가{m.group(1)}장")
        if old not in res.old_values:
            res.old_values.append(old)


def build_deck(kind: str, base: Path, output: Path, inp: DeckInputs, res: DeckResult | None = None) -> DeckResult:
    """base 덱을 읽기 전용으로 열어 바꾼 뒤 output으로 저장한다. base는 건드리지 않는다.
    res를 넘기면 거기에 쌓는다 — 중간에 오류가 나도 그때까지의 경고를 호출한 쪽에서 볼 수 있다."""
    import pythoncom

    from app.engines.ppt_com import acquire_powerpoint, release_powerpoint

    cfg = load_config(kind)
    res = DeckResult() if res is None else res
    res.warnings += cfg.get("notes", [])
    _orphan_hymns(base, cfg, inp, res)
    pythoncom.CoInitialize()
    session = pres = None
    try:
        session = acquire_powerpoint()
        pres = session.app.Presentations.Open(str(base), True, False, False)
        d = _Deck(pres)
        # 아래 구역부터 바꿔야 위 구역 슬라이드 번호가 덜 흔들린다(구역은 매번 다시 찾음)
        for step in reversed(cfg["steps"]):
            STEPS[step["type"]](d, cfg, step, inp, res)
        pres.SaveAs(str(output))
    finally:
        release_powerpoint(session, pres)
        pythoncom.CoUninitialize()
    return res


# ──────────────────────────────────────────────────────────────
# 검증 (zip, COM 없음)
# ──────────────────────────────────────────────────────────────

def verify_deck(path: Path, res: DeckResult) -> list[str]:
    slides, sections = read_deck(path)
    errs: list[str] = []

    def sec_slides(name: str | None) -> list[ZipSlide]:
        idx = sections.get(name or "") or []
        if not idx:
            errs.append(f"'{name}' 구역이 비어 있습니다.")
        return [slides[i - 1] for i in idx]

    def same(got: list[ZipSlide], src: list[ZipSlide]) -> bool:
        return [s.media for s in got] == [s.media for s in src] and [s.text for s in got] == [s.text for s in src]

    for e in res.expect:
        t = e["type"]
        if t == "main":
            got = sec_slides(e["section"])
            if got and e["date"] not in _norm(got[0].text):
                errs.append(f"메인 슬라이드에 날짜 {e['date']}가 없습니다.")
        elif t == "hymn":
            src, _ = read_deck(Path(e["file"]))
            if e["skip_title"]:
                src = src[1:]
            all_ = sec_slides(e["section"])
            got = [s for s in all_ if _norm(s.text).startswith("찬송가")]
            if not same(got, src):
                errs.append(f"'{e['section']}' 구역 찬송 슬라이드가 {Path(e['file']).name}와 다릅니다 "
                            f"({len(got)}장 / 원본 {len(src)}장).")
            for s in all_:
                if s not in got:
                    for m in HYMN_RE.finditer(s.text):
                        if m.group(1) != e["number"]:
                            errs.append(f"'{e['section']}' 구역 라벨 슬라이드에 '찬송가 {m.group(1)}장'이 남아 있습니다.")
        elif t == "responsive":
            src, _ = read_deck(Path(e["file"]))
            got = sec_slides(e["section"])
            if not same(got, src):
                errs.append(f"'{e['section']}' 구역이 {Path(e['file']).name}와 다릅니다 ({len(got)}장 / 원본 {len(src)}장).")
        elif t == "ads":
            got = sec_slides(e["section"])
            if [s.media for s in got] != e["media"]:
                errs.append(f"'{e['section']}' 구역 그림이 낮예배 광고와 다릅니다.")
        elif t == "prayer":
            all_ = sec_slides(e["section"])
            if e["mode"] == "rename":
                if not any(e["text"] in _norm(s.text) for s in all_ if not s.hidden):
                    errs.append(f"대표기도 슬라이드에 '{e['text']}'가 없습니다.")
            else:
                shown = [s for s in all_ if not s.hidden and _norm(s.text)[:4] in ("대표기도", "목양기도")]
                if len(shown) != 1:
                    errs.append(f"'{e['section']}' 구역에 보이는 기도 슬라이드가 {len(shown)}장입니다(기대 1장).")
                elif e["text"] not in _norm(shown[0].text):
                    errs.append(f"'{e['section']}' 구역 보이는 기도 슬라이드에 '{e['text']}'가 없습니다.")
        elif t == "sermon":
            rvis = [s for s in sec_slides(e["reading_section"]) if not s.hidden]
            reading = next((s for s in rvis if _norm(s.text).startswith("성경봉독")), None)
            if reading is None or e["reference"] not in _norm(reading.text):
                errs.append(f"성경 봉독 슬라이드에 '{e['reference']}'가 없습니다.")
            elif e["page"] and _norm(e["page"]) not in _norm(reading.text):
                errs.append(f"성경 봉독 슬라이드에 쪽수 '{e['page']}'가 없습니다.")
            if e["verses"] is not None and reading is not None:
                start = rvis.index(reading) + 1
                verse_slides = []
                for s in rvis[start:]:
                    if not REF_RE.search(s.title):
                        break
                    verse_slides.append(s)
                chunks = [e["verses"][k:k + e["per"]] for k in range(0, len(e["verses"]), e["per"])]
                if len(verse_slides) != len(chunks):
                    errs.append(f"본문 슬라이드 {len(verse_slides)}장 (기대 {len(chunks)}장)")
                for k, (s, chunk) in enumerate(zip(verse_slides, chunks)):
                    if e["reference"] not in _norm(s.title):
                        errs.append(f"본문 {k+1}번째 슬라이드 제목에 '{e['reference']}'가 없습니다.")
                    if [t_ for t_, _ in s.body] != [t_ for _, t_ in chunk]:
                        errs.append(f"본문 {k+1}번째 슬라이드 내용이 {chunk[0][0]}~{chunk[-1][0]}절과 다릅니다.")
                    if e["numbered"][k] and set(s.starts) != {chunk[0][0]}:
                        errs.append(f"본문 {k+1}번째 슬라이드 절 번호가 {s.starts}부터입니다(기대 {chunk[0][0]}).")
            if e["title"]:
                tvis = [s for s in sec_slides(e["title_section"]) if not s.hidden]
                hit = [s for s in tvis if _norm(s.title) == _norm(e["title"])]
                if not hit:
                    errs.append(f"설교 제목 슬라이드에 '{e['title']}'가 없습니다.")
                elif e["series"] and e["series"] not in _norm(hit[0].text):
                    errs.append(f"설교 제목 슬라이드 부제에 '{e['series']}'가 없습니다.")
        elif t == "outline":
            vis = [s for s in sec_slides(e["section"]) if not s.hidden]
            want = [_norm(p) for p in e["points"]]
            got = [s for s in vis if [_norm(u) for u, _ in s.units] == want]
            if len(got) != len(e["points"]):
                errs.append(f"설교목차 슬라이드 {len(got)}장 (기대 {len(e['points'])}장)")
            for k, s in enumerate(got):
                if _norm(s.title) != e["title"]:
                    errs.append(f"설교목차 {k+1}번째 슬라이드 제목이 '{s.title}'입니다(기대 '{e['title']}').")
                if e["strong_hex"]:
                    marks = [e["strong_hex"] in xml for _, xml in s.units]
                    if marks != [n == k for n in range(len(e["points"]))]:
                        errs.append(f"설교목차 {k+1}번째 슬라이드 강조 위치가 {k+1}번 소제목이 아닙니다: {marks}")
        elif t == "references":
            vis = [s for s in sec_slides(e["section"]) if not s.hidden]
            if len(vis) != len(e["items"]):
                errs.append(f"'{e['section']}' 구역 보이는 슬라이드 {len(vis)}장 (기대 {len(e['items'])}장)")
            for k, (s, it) in enumerate(zip(vis, e["items"])):
                if _norm(s.title) != it["title"]:
                    errs.append(f"참조 {k+1}번째 슬라이드 제목이 '{s.title}'입니다(기대 '{it['title']}').")
                if [t_ for t_, _ in s.body] != [t_ for _, t_ in it["verses"]]:
                    errs.append(f"참조 {k+1}번째 슬라이드 본문이 구절과 다릅니다.")
                if it["numbered"] and set(s.starts) != {it["verses"][0][0]}:
                    errs.append(f"참조 {k+1}번째 슬라이드 절 번호가 {s.starts}부터입니다(기대 {it['verses'][0][0]}).")
    owner = {i: n for n, idx in sections.items() for i in idx}  # 슬라이드 번호 → 구역 이름
    for sec, old in sorted({(s, v) for s, v in res.old_values if v}):
        own = sections.get(sec, [])
        visible = "".join(_norm(s.text) for s in (slides[i - 1] for i in own) if not s.hidden)
        if old in visible:
            errs.append(f"'{sec}' 구역 보이는 슬라이드에 지난번 값 '{old}'가 남아 있습니다.")
        if old in res.local_only:
            continue
        # 구역이 깨진 덱이면 지난번 슬라이드가 다른 구역에 남아 보일 수 있다 — 덱 전체 보이는 슬라이드를 본다
        stray = [i for i, s in enumerate(slides, 1)
                 if i not in own and not s.hidden and old in _norm(s.text)]
        kept = sorted({owner[i] for i in stray if owner.get(i) in res.kept_sections})
        if kept:  # 일부러 그대로 둔 구역 — 오류가 아니라 2차 반영 때 바뀔 곳이다
            stray = [i for i in stray if owner.get(i) not in res.kept_sections]
            note = (f"지난번 값 '{old}'가 그대로 둔 구역({', '.join(kept)})에 남아 있습니다. "
                    "소제목·참조 구절을 넣어 다시 만들면 바뀝니다.")
            if note not in res.warnings:
                res.warnings.append(note)
        if stray:
            runs: list[list[int]] = []  # 연속이고 같은 구역인 슬라이드끼리 묶는다
            for i in stray:
                if runs and i == runs[-1][-1] + 1 and owner.get(i) == owner.get(runs[-1][0]):
                    runs[-1].append(i)
                else:
                    runs.append([i])
            where = ", ".join((f"{r[0]}~{r[-1]}번" if len(r) > 1 else f"{r[0]}번") + f"('{owner.get(r[0], '구역 없음')}')"
                              for r in runs)
            src = "원본 덱에서 구역 밖에 있던" if sec == NO_SECTION else f"'{sec}' 구역의"
            errs.append(f"{src} 지난번 값 '{old}'가 보이는 슬라이드 {where}에 남아 있습니다"
                        "(구역이 깨진 덱일 수 있습니다).")
    return errs
