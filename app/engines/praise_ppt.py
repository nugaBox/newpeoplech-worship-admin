"""주일찬양예배 PPT — 지난주 덱을 이번 주 목차 값으로 바꾼다.

낮예배처럼 `[[마커]]` 템플릿을 쓰지 않고, 사람이 매주 쓰던 작업 덱(`주일찬양예배-YYYY.pptx`)의
PPT 구역(섹션)을 이름으로 찾아 그 안만 바꾼다. 구역 구성은 `section_config/sunday_praise.json`.

- 찬송1·찬송2: 구역 안 슬라이드를 찬송가 PPT 파일 전체(제목 포함)로 바꾼다.
- 대표기도: 이름·직분을 바꾼다.
- 성경봉독/설교: 본문·쪽수, 본문 슬라이드(절 수에 맞춰 늘리고 줄임), 설교 제목.
- 설교목차: 소제목 수만큼 슬라이드를 만들고 n번째 슬라이드에서 n번째 소제목을 강조한다.
- 광고: 이번 주 낮예배 덱의 광고 구역을 그대로 가져온다.

구역에 슬라이드를 넣을 때는 기존 구간 마지막 뒤에 먼저 넣고 기존 것을 지운다. 먼저 지우면 빈 구역이
되어 새 슬라이드가 앞 구역으로 들어간다. 성경 본문은 결과 PPT에만 남기고 따로 저장하지 않는다 (AGENTS §3).
"""

from __future__ import annotations

import hashlib
import json
import math
import re
import zipfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from app.engines import scripture as scripture_engine
from app.engines.file_matcher import find_hymn_file

CONFIG_PATH = Path(__file__).resolve().parent.parent / "section_config" / "sunday_praise.json"
CR = "\r"
LINE_BREAK = "\v"  # PowerPoint 줄바꿈(같은 문단)

DATE_RE = re.compile(r"(\d{4})\s*년\s*(\d{1,2})\s*월\s*(\d{1,2})\s*일")
REF_RE = re.compile(r"([가-힣]+)\s*(\d+)\s*장\s*([\d~\-,]+)\s*절")
PAGE_RE = re.compile(r"([신구])\s*약\s*(\d+)\s*쪽")
HYMN_RE = re.compile(r"찬송가\s*(\d+)\s*장")


class PraisePptError(RuntimeError):
    """사용자에게 그대로 보여줄 수 있는 오류."""


@dataclass
class PraiseInputs:
    fields: dict[str, str]
    outline: list[str] | None  # None이면 설교목차 구역을 건드리지 않는다(경고)
    hymn_dir: Path
    day_deck: Path
    bible_csv: Path | None = None
    skip_ads: bool = False


@dataclass
class PraiseResult:
    warnings: list[str] = field(default_factory=list)
    old_values: list[str] = field(default_factory=list)  # 보이는 슬라이드에 남으면 안 되는 지난주 값
    expect: dict[str, Any] = field(default_factory=dict)  # 검증용


def worship_ppt_dir() -> Path:
    """작업 덱이 있는 ■ PPT 폴더. 찬송가 PPT 폴더(■ PPT/찬송가 PPT)의 상위로 정한다.
    ■ PPT 맨 위에는 작업 덱(주일낮예배·주일찬양예배)만 두고 나머지는 하위 폴더에 둔다."""
    from app.config import settings

    return Path(settings.hymn_ppt_dir).parent


def load_config() -> dict[str, Any]:
    return json.loads(CONFIG_PATH.read_text(encoding="utf-8"))


def _norm(text: str) -> str:
    return re.sub(r"\s+", "", text)


def split_hymns(value: str) -> list[str]:
    return re.findall(r"\d+", value or "")


def break_title(title: str, max_chars: int) -> str:
    """긴 설교 제목을 단어 단위로 두 줄로 나눈다(첫 줄을 max_chars 안에서 최대한 채움)."""
    if len(title) <= max_chars or " " not in title:
        return title
    words, first = title.split(" "), []
    for w in words:
        if first and len(" ".join(first + [w])) > max_chars:
            break
        first.append(w)
    rest = words[len(first):]
    return " ".join(first) + (LINE_BREAK + " ".join(rest) if rest else "")


# ──────────────────────────────────────────────────────────────
# pptx 읽기 (zip) — COM 없이 구역·텍스트·그림을 본다. 검증에도 쓴다.
# ──────────────────────────────────────────────────────────────

@dataclass
class ZipSlide:
    text: str
    hidden: bool
    media: list[str]
    body: list[tuple[str, str]]  # (문단 텍스트, 문단 XML) — 제목 제외
    starts: list[int]
    xml: str


def read_deck(path: Path) -> tuple[list[ZipSlide], dict[str, list[int]]]:
    with zipfile.ZipFile(path) as z:
        pres = z.read("ppt/presentation.xml").decode("utf-8")
        rels = z.read("ppt/_rels/presentation.xml.rels").decode("utf-8")
        target = {re.search(r'Id="([^"]+)"', t).group(1): re.search(r'Target="([^"]+)"', t).group(1)
                  for t in re.findall(r"<Relationship [^>]*/>", rels)}
        order = re.findall(r'<p:sldId id="(\d+)" r:id="(rId\d+)"', pres)
        slides: list[ZipSlide] = []
        for _, rid in order:
            name = "ppt/" + target[rid].lstrip("/").removeprefix("ppt/")
            x = z.read(name).decode("utf-8", "ignore")
            rel = name.replace("slides/", "slides/_rels/") + ".rels"
            media = re.findall(r'Target="\.\./media/([^"]+)"', z.read(rel).decode()) if rel in z.namelist() else []
            hashes = [hashlib.md5(z.read("ppt/media/" + f)).hexdigest() for f in media]
            body: list[tuple[str, str]] = []
            for sp in re.findall(r"<p:sp>.*?</p:sp>", x, re.S):
                if re.search(r'<p:ph [^>]*type="(title|ctrTitle)"', sp):
                    continue
                for pp in re.findall(r"<a:p>.*?</a:p>", sp, re.S):
                    t = "".join(re.findall(r"<a:t>([^<]*)</a:t>", pp))
                    if t.strip():
                        body.append((t, pp))
            slides.append(ZipSlide(
                text="".join(re.findall(r"<a:t>([^<]*)</a:t>", x)),
                hidden='show="0"' in x[:600],
                media=sorted(hashes), body=body,
                starts=[int(n) for n in re.findall(r'buAutoNum[^>]*startAt="(\d+)"', x)], xml=x))
    pos = {sid: i + 1 for i, (sid, _) in enumerate(order)}
    sections = {n: [pos[s] for s in re.findall(r'<p14:sldId id="(\d+)"', b)]
                for n, b in re.findall(r'<p14:section name="([^"]*)"[^>]*>(.*?)</p14:section>', pres, re.S)}
    return slides, sections


def deck_date(path: Path, cfg: dict[str, Any]) -> tuple[int, int, int] | None:
    slides, sections = read_deck(path)
    idx = sections.get(cfg["sections"]["main"]["section"]) or [1]
    m = DATE_RE.search(_norm(slides[idx[0] - 1].text))
    return tuple(int(g) for g in m.groups()) if m else None  # type: ignore[return-value]


# ──────────────────────────────────────────────────────────────
# COM 도우미
# ──────────────────────────────────────────────────────────────

def _section(pres: Any, name: str) -> tuple[int, int]:
    """(첫 슬라이드 번호, 슬라이드 수). 구역이 없거나 비어 있으면 오류."""
    sp = pres.SectionProperties
    for i in range(1, sp.Count + 1):
        if sp.Name(i) == name:
            count = sp.SlidesCount(i)
            if count == 0:
                raise PraisePptError(f"덱의 '{name}' 구역이 비어 있습니다. 슬라이드를 한 장 이상 두세요.")
            return sp.FirstSlide(i), count
    raise PraisePptError(f"덱에 '{name}' 구역이 없습니다. PowerPoint [구역] 이름을 확인하세요.")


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
    raise PraisePptError(f"{slide.SlideIndex}번 슬라이드에 제목 상자가 없습니다.")


def _body_shape(slide: Any) -> Any:
    shapes = [sh for sh in _text_shapes(slide) if not _is_title(sh)]
    if not shapes:
        raise PraisePptError(f"{slide.SlideIndex}번 슬라이드에 본문 상자가 없습니다.")
    return max(shapes, key=lambda sh: sh.Width * sh.Height)


def _replace_spans(tr: Any, spans: list[tuple[int, int, str]]) -> None:
    """(0-기준 시작, 길이, 새 글자) — 뒤에서부터 바꿔 앞 위치가 밀리지 않게 한다. 글자 서식은 유지된다."""
    for start, length, new in sorted(spans, reverse=True):
        tr.Characters(start + 1, length).Text = new


def _swap_section(pres: Any, name: str, source: Path, first: int = 1, last: int = -1) -> None:
    s, n = _section(pres, name)
    end = s + n - 1
    pres.Slides.InsertFromFile(str(source), end, first, last)
    for i in range(end, s - 1, -1):
        pres.Slides(i).Delete()


# ──────────────────────────────────────────────────────────────
# 구역별 처리
# ──────────────────────────────────────────────────────────────

def _do_hymn(pres: Any, cfg: dict[str, Any], inp: PraiseInputs, res: PraiseResult, key: str) -> None:
    sec = cfg["sections"][key]
    numbers = split_hymns(inp.fields.get(sec["field"], ""))
    if len(numbers) <= sec["index"]:
        raise PraisePptError(f"{sec['field']} 값 '{inp.fields.get(sec['field'], '')}'에 "
                             f"{sec['index'] + 1}번째 찬송 번호가 없습니다.")
    path = find_hymn_file(inp.hymn_dir, numbers[sec["index"]])
    s, n = _section(pres, sec["section"])
    for i in range(s, s + n):
        m = HYMN_RE.search(_text_of(pres.Slides(i)))
        if m and m.group(1) != numbers[sec["index"]]:
            res.old_values.append(f"찬송가{m.group(1)}장")
            break
    _swap_section(pres, sec["section"], path)
    res.expect[key] = {"section": sec["section"], "file": str(path)}


def _text_of(slide: Any) -> str:
    out = []
    for sh in _text_shapes(slide):
        try:
            out.append(sh.TextFrame.TextRange.Text)
        except Exception:
            continue
    return "".join(out)


def _do_ads(pres: Any, cfg: dict[str, Any], inp: PraiseInputs, res: PraiseResult) -> None:
    sec = cfg["sections"]["ads"]
    if inp.skip_ads:
        res.warnings.append("광고는 지난주 그대로 두었습니다(--skip-ads).")
        return
    day_slides, day_sections = read_deck(inp.day_deck)
    idx = day_sections.get(sec["day_section"])
    if not idx:
        raise PraisePptError(f"낮예배 덱({inp.day_deck.name})에 '{sec['day_section']}' 구역이 없거나 비어 있습니다.")
    if idx != list(range(idx[0], idx[-1] + 1)):
        raise PraisePptError(f"낮예배 덱의 '{sec['day_section']}' 구역 슬라이드가 연속되지 않습니다: {idx}")
    want = DATE_RE.search(_norm(inp.fields.get(cfg["date_field"], "")))
    got = deck_date(inp.day_deck, cfg)
    if not want or got != tuple(int(g) for g in want.groups()):
        raise PraisePptError(f"낮예배 덱({inp.day_deck.name})이 이번 주 것이 아닙니다(덱 날짜 {got}). "
                             "낮예배 PPT를 먼저 만들거나 --skip-ads로 광고를 건너뛰세요.")
    _swap_section(pres, sec["section"], inp.day_deck, idx[0], idx[-1])
    res.expect["ads"] = {"section": sec["section"], "media": [day_slides[i - 1].media for i in idx]}


def _do_outline(pres: Any, cfg: dict[str, Any], inp: PraiseInputs, res: PraiseResult) -> None:
    sec = cfg["sections"]["outline"]
    title = inp.fields.get(cfg["sections"]["sermon"]["title_field"], "").strip()
    if inp.outline is None:
        res.warnings.append("설교 소제목이 없어 설교목차 구역은 지난주 그대로 두었습니다.")
        return
    if not inp.outline:
        raise PraisePptError("설교 소제목 목록이 비어 있습니다.")
    s, n = _section(pres, sec["section"])
    visible = [i for i in range(s, s + n) if not _hidden(pres.Slides(i))]
    if not visible:
        raise PraisePptError(f"'{sec['section']}' 구역에 보이는 목차 슬라이드가 없습니다(본보기로 쓸 슬라이드가 필요).")
    tpl = visible[0]
    old_title = _title_shape(pres.Slides(tpl)).TextFrame.TextRange.Text.strip()
    if _norm(old_title) != _norm(title):
        res.old_values.append(_norm(old_title))
    for i in reversed(visible[1:]):
        pres.Slides(i).Delete()
    slide = pres.Slides(tpl)
    _title_shape(slide).TextFrame.TextRange.Text = title
    tr = _body_shape(slide).TextFrame.TextRange

    def style(para: Any) -> dict[str, Any]:
        f = para.Font
        return {"name": f.Name, "name_fe": f.NameFarEast, "bold": f.Bold, "rgb": f.Color.RGB,
                "theme": f.Color.ObjectThemeColor, "bright": f.Color.Brightness}

    paras = [tr.Paragraphs(i) for i in range(1, tr.Paragraphs().Count + 1) if tr.Paragraphs(i).Text.strip()]
    styles = [style(p) for p in paras]
    rgbs = [st["rgb"] for st in styles]
    normal_rgb = max(set(rgbs), key=rgbs.count)
    normal = next(st for st in styles if st["rgb"] == normal_rgb)
    strong = next((st for st in styles if st["rgb"] != normal_rgb), None)
    if strong is None:
        strong = dict(normal, bold=True)
        res.warnings.append("목차 본보기 슬라이드에 강조 서식이 없어 굵게만 강조했습니다.")

    tr.Text = CR.join(inp.outline)

    def apply(para: Any, st: dict[str, Any]) -> None:
        f = para.Font
        f.Name, f.NameFarEast, f.Bold = st["name"], st["name_fe"], st["bold"]
        if st["theme"] > 0:
            f.Color.ObjectThemeColor = st["theme"]
            f.Color.Brightness = st["bright"]
        else:
            f.Color.RGB = st["rgb"]

    for _ in range(len(inp.outline) - 1):
        slide.Duplicate()  # 바로 뒤에 붙어 같은 구역에 남는다
    for k in range(len(inp.outline)):
        body = _body_shape(pres.Slides(tpl + k)).TextFrame.TextRange
        for n_ in range(len(inp.outline)):
            apply(body.Paragraphs(n_ + 1), strong if n_ == k else normal)
    rgb = strong["rgb"] if strong["theme"] <= 0 else None
    res.expect["outline"] = {"section": sec["section"], "title": title, "points": inp.outline,
                             "strong_hex": f"{rgb & 0xFF:02X}{(rgb >> 8) & 0xFF:02X}{(rgb >> 16) & 0xFF:02X}" if rgb is not None else None}


def _ref_spans(text: str, book: str, ch: str, vs: str) -> tuple[list[tuple[int, int, str]], str] | None:
    m = REF_RE.search(text)
    if not m:
        return None
    spans = [(m.start(1), len(m.group(1)), book), (m.start(2), len(m.group(2)), ch), (m.start(3), len(m.group(3)), vs)]
    return spans, m.group(0)


def _do_sermon(pres: Any, cfg: dict[str, Any], inp: PraiseInputs, res: PraiseResult) -> None:
    sec = cfg["sections"]["sermon"]
    f = inp.fields
    reference = f.get(sec["reference_field"], "").strip()
    rm = REF_RE.search(reference)
    if not rm:
        raise PraisePptError(f"성경 본문 '{reference}'을 '책 N장 M~K절' 형식으로 읽지 못했습니다.")
    book, ch, vs = rm.group(1), rm.group(2), rm.group(3)
    page = PAGE_RE.search(f.get(sec["page_field"], "").replace(" ", ""))
    title = f.get(sec["title_field"], "").strip()
    if not title:
        raise PraisePptError(f"{sec['title_field']}(설교 제목)이 비어 있습니다.")
    if f.get(sec["series_field"], "").strip():
        res.warnings.append(f"강해 표시 '{f[sec['series_field']]}'가 있지만 설교 제목 슬라이드에는 넣지 않았습니다. 확인하세요.")

    if inp.bible_csv is not None and scripture_engine._bible_index is None:
        scripture_engine.load_bible_index(inp.bible_csv)
    verses = scripture_engine.lookup_verses(reference)

    s, n = _section(pres, sec["section"])
    vis = [i for i in range(s, s + n) if not _hidden(pres.Slides(i))]
    reading = next((i for i in vis if _norm(_text_of(pres.Slides(i))).startswith("성경봉독")), None)
    if reading is None:
        raise PraisePptError(f"'{sec['section']}' 구역에서 '성경 봉독' 슬라이드를 찾지 못했습니다.")
    title_idx = vis[-1]
    verse_idx = [i for i in vis if reading < i < title_idx]
    if not verse_idx or verse_idx != list(range(verse_idx[0], verse_idx[-1] + 1)):
        raise PraisePptError(f"'{sec['section']}' 구역에서 본문 슬라이드(성경 봉독 다음, 설교 제목 전)를 찾지 못했습니다.")

    # 설교 제목 (아래부터 바꿔야 위 번호가 안 밀린다)
    tshape = _title_shape(pres.Slides(title_idx))
    old_title = tshape.TextFrame.TextRange.Text.replace(LINE_BREAK, " ").strip()
    if _norm(old_title) != _norm(title):
        res.old_values.append(_norm(old_title))
    tshape.TextFrame.TextRange.Text = break_title(title, cfg["title_line_chars"])
    leader = f.get(sec["leader_field"], "").strip()
    if leader and _norm(leader) not in _norm(_text_of(pres.Slides(title_idx))):
        res.warnings.append(f"설교 제목 슬라이드의 설교자가 인도자 '{leader}'와 다릅니다. 직접 확인하세요.")

    # 본문 슬라이드 수 맞추기
    per = cfg["verses_per_slide"]
    need = math.ceil(len(verses) / per)
    while len(verse_idx) < need:
        pres.Slides(verse_idx[-1]).Duplicate()
        verse_idx.append(verse_idx[-1] + 1)
    while len(verse_idx) > need:
        pres.Slides(verse_idx.pop()).Delete()
    for k, idx in enumerate(verse_idx):
        slide = pres.Slides(idx)
        ttr = _title_shape(slide).TextFrame.TextRange
        got = _ref_spans(ttr.Text, book, ch, vs)
        if got is None:
            raise PraisePptError(f"{idx}번 본문 슬라이드 제목에서 '책 N장 M절'을 찾지 못했습니다: {ttr.Text!r}")
        spans, old_ref = got
        old_book = REF_RE.search(old_ref).group(1)  # type: ignore[union-attr]
        if old_book != book:
            res.old_values.append(old_book)
        _replace_spans(ttr, spans)
        chunk = verses[k * per:(k + 1) * per]
        btr = _body_shape(slide).TextFrame.TextRange
        btr.Text = CR.join(v.text for v in chunk)
        btr.ParagraphFormat.Bullet.StartValue = chunk[0].verse  # 자동 번호 = 절 번호

    # 성경 봉독 슬라이드
    for sh in _text_shapes(pres.Slides(reading)):
        tr = sh.TextFrame.TextRange
        got = _ref_spans(tr.Text, book, ch, vs)
        if got is None:
            continue
        spans, _ = got
        pm = PAGE_RE.search(tr.Text)
        if page and pm:
            spans += [(pm.start(1), 1, page.group(1)), (pm.start(2), len(pm.group(2)), page.group(2))]
        elif not page:
            res.warnings.append(f"{sec['page_field']} 값을 '신약 N쪽' 형식으로 읽지 못해 쪽수는 그대로 두었습니다.")
        _replace_spans(tr, spans)
    res.expect["sermon"] = {"section": sec["section"], "reference": f"{book}{ch}장{vs}절",
                            "page": page.group(0) if page else None, "title": title,
                            "verses": [(v.verse, v.text) for v in verses], "per": per}


def _do_prayer(pres: Any, cfg: dict[str, Any], inp: PraiseInputs, res: PraiseResult) -> None:
    sec = cfg["sections"]["prayer"]
    new = inp.fields.get(sec["field"], "").strip()
    if not new:
        res.warnings.append(f"{sec['field']}(대표기도)가 비어 있어 지난주 그대로 두었습니다.")
        return
    s, n = _section(pres, sec["section"])
    for i in range(s, s + n):
        slide = pres.Slides(i)
        if _hidden(slide) or not _norm(_text_of(slide)).startswith("대표기도"):
            continue
        for sh in _text_shapes(slide):
            if _is_title(sh):
                continue
            tr = sh.TextFrame.TextRange
            old_tokens = list(re.finditer(r"\S+", tr.Text))
            new_tokens = new.split()
            if not old_tokens:
                continue
            if old_tokens[0].group(0) != new_tokens[0]:
                res.old_values.append(old_tokens[0].group(0))
            if len(old_tokens) == len(new_tokens):
                _replace_spans(tr, [(m.start(), len(m.group(0)), t) for m, t in zip(old_tokens, new_tokens)])
            else:
                tr.Text = new
            res.expect["prayer"] = {"section": sec["section"], "text": _norm(new)}
            return
    raise PraisePptError(f"'{sec['section']}' 구역에서 보이는 '대표 기도' 슬라이드를 찾지 못했습니다.")


def _do_main(pres: Any, cfg: dict[str, Any], inp: PraiseInputs, res: PraiseResult) -> None:
    sec = cfg["sections"]["main"]
    want = DATE_RE.search(inp.fields.get(cfg["date_field"], ""))
    if not want:
        raise PraisePptError(f"{cfg['date_field']} 값 '{inp.fields.get(cfg['date_field'], '')}'을 날짜로 읽지 못했습니다.")
    s, _ = _section(pres, sec["section"])
    for sh in _text_shapes(pres.Slides(s)):
        tr = sh.TextFrame.TextRange
        m = DATE_RE.search(tr.Text)
        if not m:
            continue
        if m.group(0) != want.group(0):
            res.old_values.append(_norm(m.group(0)))
        _replace_spans(tr, [(m.start(k), len(m.group(k)), str(int(want.group(k)))) for k in (1, 2, 3)])
        res.expect["main"] = {"section": sec["section"], "date": _norm(want.group(0))}
        return
    raise PraisePptError(f"'{sec['section']}' 구역 첫 슬라이드에서 'YYYY년 M월 D일'을 찾지 못했습니다.")


def build_praise_ppt(base: Path, output: Path, inp: PraiseInputs) -> PraiseResult:
    """base 덱을 읽기 전용으로 열어 바꾼 뒤 output으로 저장한다. base는 건드리지 않는다."""
    import pythoncom

    from app.engines.ppt_com import acquire_powerpoint, release_powerpoint

    cfg = load_config()
    res = PraiseResult()
    pythoncom.CoInitialize()
    session = pres = None
    try:
        session = acquire_powerpoint()
        pres = session.app.Presentations.Open(str(base), True, False, False)
        # 아래 구역부터 바꿔야 위 구역 슬라이드 번호가 덜 흔들린다(구역 이름으로 매번 다시 찾기는 함)
        _do_hymn(pres, cfg, inp, res, "hymn_close")
        _do_ads(pres, cfg, inp, res)
        _do_outline(pres, cfg, inp, res)
        _do_sermon(pres, cfg, inp, res)
        _do_prayer(pres, cfg, inp, res)
        _do_hymn(pres, cfg, inp, res, "hymn_open")
        _do_main(pres, cfg, inp, res)
        pres.SaveAs(str(output))
    finally:
        release_powerpoint(session, pres)
        pythoncom.CoUninitialize()
    return res


# ──────────────────────────────────────────────────────────────
# 검증 (zip, COM 없음)
# ──────────────────────────────────────────────────────────────

def verify_praise_ppt(path: Path, res: PraiseResult, hymn_dir: Path) -> list[str]:
    slides, sections = read_deck(path)
    errs: list[str] = []
    ex = res.expect

    def sec_slides(name: str) -> list[ZipSlide]:
        idx = sections.get(name) or []
        if not idx:
            errs.append(f"'{name}' 구역이 비어 있습니다.")
        return [slides[i - 1] for i in idx]

    for key in ("hymn_open", "hymn_close"):
        if key in ex:
            src, _ = read_deck(Path(ex[key]["file"]))
            got = sec_slides(ex[key]["section"])
            if [s.media for s in got] != [s.media for s in src] or [s.text for s in got] != [s.text for s in src]:
                errs.append(f"'{ex[key]['section']}' 구역이 {Path(ex[key]['file']).name}와 다릅니다 "
                            f"({len(got)}장 / 원본 {len(src)}장).")
    if "ads" in ex:
        got = sec_slides(ex["ads"]["section"])
        if [s.media for s in got] != ex["ads"]["media"]:
            errs.append(f"'{ex['ads']['section']}' 구역 그림이 낮예배 광고와 다릅니다.")
    if "main" in ex:
        got = sec_slides(ex["main"]["section"])
        if got and ex["main"]["date"] not in _norm(got[0].text):
            errs.append(f"메인 슬라이드에 날짜 {ex['main']['date']}가 없습니다.")
    if "prayer" in ex:
        got = [s for s in sec_slides(ex["prayer"]["section"]) if not s.hidden]
        if not any(ex["prayer"]["text"] in _norm(s.text) for s in got):
            errs.append(f"대표기도 슬라이드에 '{ex['prayer']['text']}'가 없습니다.")
    if "sermon" in ex:
        e = ex["sermon"]
        vis = [s for s in sec_slides(e["section"]) if not s.hidden]
        if not vis or not _norm(vis[0].text).startswith("성경봉독") or e["reference"] not in _norm(vis[0].text):
            errs.append(f"성경 봉독 슬라이드에 '{e['reference']}'가 없습니다.")
        if e["page"] and vis and _norm(e["page"]) not in _norm(vis[0].text):
            errs.append(f"성경 봉독 슬라이드에 쪽수 '{e['page']}'가 없습니다.")
        verse_slides = vis[1:-1]
        chunks = [e["verses"][k:k + e["per"]] for k in range(0, len(e["verses"]), e["per"])]
        if len(verse_slides) != len(chunks):
            errs.append(f"본문 슬라이드 {len(verse_slides)}장 (기대 {len(chunks)}장)")
        for k, (s, chunk) in enumerate(zip(verse_slides, chunks)):
            if e["reference"] not in _norm(s.text):
                errs.append(f"본문 {k+1}번째 슬라이드 제목에 '{e['reference']}'가 없습니다.")
            if [t for t, _ in s.body] != [t for _, t in chunk]:
                errs.append(f"본문 {k+1}번째 슬라이드 내용이 {chunk[0][0]}~{chunk[-1][0]}절과 다릅니다.")
            if set(s.starts) != {chunk[0][0]}:
                errs.append(f"본문 {k+1}번째 슬라이드 절 번호가 {s.starts}부터입니다(기대 {chunk[0][0]}).")
        if vis and _norm(e["title"]) not in _norm(vis[-1].text):
            errs.append(f"설교 제목 슬라이드에 '{e['title']}'가 없습니다.")
    if "outline" in ex:
        e = ex["outline"]
        vis = [s for s in sec_slides(e["section"]) if not s.hidden]
        if len(vis) != len(e["points"]):
            errs.append(f"설교목차 슬라이드 {len(vis)}장 (기대 {len(e['points'])}장)")
        for k, s in enumerate(vis):
            if _norm(e["title"]) not in _norm(s.text):
                errs.append(f"설교목차 {k+1}번째 슬라이드에 제목이 없습니다.")
            if [t for t, _ in s.body] != e["points"]:
                errs.append(f"설교목차 {k+1}번째 슬라이드 소제목: {[t for t, _ in s.body]}")
            if e["strong_hex"]:
                marks = [e["strong_hex"] in xml for _, xml in s.body]
                if marks != [n == k for n in range(len(e["points"]))]:
                    errs.append(f"설교목차 {k+1}번째 슬라이드 강조 위치가 {k+1}번 소제목이 아닙니다: {marks}")
    visible = "".join(_norm(s.text) for s in slides if not s.hidden)
    for old in {v for v in res.old_values if v}:
        if old in visible:
            errs.append(f"보이는 슬라이드에 지난주 값 '{old}'가 남아 있습니다.")
    return errs
