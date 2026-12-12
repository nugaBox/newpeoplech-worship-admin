"""방송용 설교목차 PPT(06 방송\\설교목차\\설교목차-주일낮예배.pptx·설교목차-주일찬양예배.pptx)를 이번 주 소제목으로 바꾼다.

파일 모양(2026-12-06 확인): 슬라이드마다 제목 상자 하나, 문단 하나에 소제목을 줄바꿈(<a:br>)으로 잇고
"1. " 번호 글자와 소제목 글자를 따로 run으로 둔다. n번째 슬라이드는 n번째 줄만 강조색(흰색), 나머지는 회색.
소제목 수만큼 슬라이드를 둔다.

PowerPoint(COM)를 쓰지 않고 zip 안의 XML만 고친다. 날짜 복사본은 만들지 않고 파일을 그 자리에서 덮어쓴다.
첫 슬라이드를 본보기로 써서(서식·전환 효과 그대로) 소제목 수만큼 슬라이드를 다시 만든다.
"""

from __future__ import annotations

import math
import os
import random
import re
import uuid
import zipfile
from dataclasses import dataclass, field
from pathlib import Path

NUM_RE = re.compile(r"^\s*\d+\.\s*")
SLIDE_CT = "application/vnd.openxmlformats-officedocument.presentationml.slide+xml"
SLIDE_REL = "http://schemas.openxmlformats.org/officeDocument/2006/relationships/slide"

# 글자 크기 맞추기(어림): 한글 폭 ≈ 글자 크기 × 0.93, 숫자·공백·문장부호 ≈ 0.3배. 줄 높이 = 크기 × 줄 간격 × 1.2.
# 크기는 2pt씩 줄인다. 사람이 맞춘 실제 파일(12/6 낮 소제목 4개 66pt, 11/29 찬양 5개 60pt)이 이 어림으로 그대로 나온다.
WIDE_RATIO, NARROW_RATIO, LINE_RATIO, FIT_STEP_PT = 0.93, 0.3, 1.2, 2
EMU_PER_PT = 12700


class BroadcastOutlineError(RuntimeError):
    pass


@dataclass
class OutlineFileResult:
    path: str
    slides: int = 0
    size_pt: float | None = None
    warnings: list[str] = field(default_factory=list)


def _xml_escape(s: str) -> str:
    return s.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def _slide_order(z: zipfile.ZipFile) -> list[tuple[str, str, str]]:
    """[(sldId id, rId, 'ppt/slides/slideN.xml')] — 보이는 순서."""
    pres = z.read("ppt/presentation.xml").decode("utf-8")
    rels = z.read("ppt/_rels/presentation.xml.rels").decode("utf-8")
    target = {m.group(1): m.group(2) for m in re.finditer(r'<Relationship [^>]*?Id="([^"]+)"[^>]*?Target="([^"]+)"', rels)}
    target.update({m.group(2): m.group(1) for m in re.finditer(r'<Relationship [^>]*?Target="([^"]+)"[^>]*?Id="([^"]+)"', rels)})
    out = []
    for m in re.finditer(r'<p:sldId id="(\d+)" r:id="([^"]+)"/>', pres):
        out.append((m.group(1), m.group(2), "ppt/" + target[m.group(2)].lstrip("/").removeprefix("ppt/")))
    return out


def _groups(par: str) -> tuple[str, list[list[str]], list[str]]:
    """문단 XML → (pPr, 줄마다 run 목록, 줄바꿈 <a:br> 목록)."""
    body = re.match(r"<a:p>(.*)</a:p>$", par, re.S)
    if not body:
        raise BroadcastOutlineError("목차 문단을 읽지 못했습니다.")
    inner = body.group(1)
    ppr = (re.match(r"<a:pPr(?:\s[^>]*)?/>|<a:pPr(?:\s[^>]*)?>.*?</a:pPr>", inner, re.S) or [""])[0]
    lines: list[list[str]] = [[]]
    brs: list[str] = []
    for m in re.finditer(r"<a:r>.*?</a:r>|<a:br>.*?</a:br>|<a:br/>", inner, re.S):
        tok = m.group(0)
        if tok.startswith("<a:br"):
            brs.append(tok)
            lines.append([])
        else:
            lines[-1].append(tok)
    lines = [ln for ln in lines if ln]
    return ppr, lines, brs


def _rpr(run: str) -> str:
    m = re.search(r"<a:rPr(?:\s[^>]*)?/>|<a:rPr(?:\s[^>]*)?>.*?</a:rPr>", run, re.S)
    return m.group(0) if m else "<a:rPr/>"


def _color_key(rpr: str) -> str:
    m = re.search(r"<a:solidFill>.*?</a:solidFill>", rpr, re.S)
    return m.group(0) if m else ""


def _text(run: str) -> str:
    return "".join(re.findall(r"<a:t>(.*?)</a:t>", run, re.S))


def _run(rpr: str, text: str) -> str:
    return f"<a:r>{rpr}<a:t>{_xml_escape(text)}</a:t></a:r>"


def _set_size(rpr: str, size100: int) -> str:
    if ' sz="' in rpr:
        return re.sub(r' sz="\d+"', f' sz="{size100}"', rpr, count=1)
    return rpr.replace("<a:rPr", f'<a:rPr sz="{size100}"', 1)


def _line_width_pt(text: str, size: float, spc_pt: float) -> float:
    w = 0.0
    for ch in text:
        wide = ord(ch) >= 0x1100 and not ch.isspace()
        w += size * (WIDE_RATIO if wide else NARROW_RATIO) + spc_pt
    return w


def fit_size(lines: list[str], start_pt: float, min_pt: float, box_w_pt: float, box_h_pt: float,
             line_spacing: float, spc_pt: float) -> tuple[float, bool]:
    """줄(소제목)들이 상자에 들어가는 가장 큰 글자 크기(start_pt부터 FIT_STEP_PT씩 아래로). (크기, 들어감)"""
    size = start_pt
    while True:
        rows = sum(max(1, math.ceil(_line_width_pt(t, size, spc_pt) / box_w_pt)) for t in lines)
        if rows * size * line_spacing * LINE_RATIO <= box_h_pt:
            return size, True
        if size - FIT_STEP_PT < min_pt:
            return size, False
        size -= FIT_STEP_PT


def update_outline_file(path: Path, outline: list[str], max_pt: float, min_ratio: float = 0.7) -> OutlineFileResult:
    """path(방송용 설교목차 pptx)를 outline으로 바꿔 그 자리에 저장한다."""
    res = OutlineFileResult(str(path))
    items = [NUM_RE.sub("", s).strip() for s in outline if s and s.strip()]
    if not items:
        raise BroadcastOutlineError("설교 소제목 목록이 비어 있습니다.")
    if not path.is_file():
        raise BroadcastOutlineError(f"설교목차 파일이 없습니다: {path}")
    if (path.parent / f"~${path.name}").exists():
        raise BroadcastOutlineError(f"{path.name}이 PowerPoint에 열려 있습니다. 닫은 뒤 다시 요청하세요.")

    with zipfile.ZipFile(path) as z:
        infos = z.infolist()
        data = {i.filename: z.read(i.filename) for i in infos}
        order = _slide_order(z)
    if not order:
        raise BroadcastOutlineError(f"{path.name}에 슬라이드가 없습니다.")
    tpl_name = order[0][2]
    tpl_rels_name = re.sub(r"slides/(slide\d+\.xml)$", r"slides/_rels/\1.rels", tpl_name)
    tpl = data[tpl_name].decode("utf-8")
    tpl_rels = data.get(tpl_rels_name, b"").decode("utf-8")
    for _, _, name in order:
        rels_name = re.sub(r"slides/(slide\d+\.xml)$", r"slides/_rels/\1.rels", name)
        rels = data.get(rels_name, b"").decode("utf-8")
        if re.search(r'Type="[^"]*/(notesSlide|comments|image|chart|oleObject)"', rels):
            raise BroadcastOutlineError(f"{path.name}의 슬라이드에 메모·그림 등이 있어 자동으로 바꾸지 않았습니다.")

    # 본보기: 글이 있는 첫 도형의 첫 문단
    sp = next((m for m in re.finditer(r"<p:sp>.*?</p:sp>", tpl, re.S) if "<a:t>" in m.group(0)), None)
    if sp is None:
        raise BroadcastOutlineError(f"{path.name} 첫 슬라이드에 목차 글 상자가 없습니다.")
    sp_xml = sp.group(0)
    paras = re.findall(r"<a:p>.*?</a:p>", sp_xml, re.S)
    par = next(p for p in paras if "<a:t>" in p)
    ppr, lines, brs = _groups(par)
    if len(lines) < 2:
        raise BroadcastOutlineError(f"{path.name} 본보기 목차가 2줄 미만이라 강조 서식을 알 수 없습니다.")
    numbered = all(NUM_RE.match(_text(ln[0])) for ln in lines)
    keys = [_color_key(_rpr(ln[-1])) for ln in lines]
    normal_key = max(set(keys), key=keys.count)
    strong_idx = next((i for i, k in enumerate(keys) if k != normal_key), None)
    normal_i = keys.index(normal_key)
    if strong_idx is None:
        res.warnings.append(f"{path.name} 본보기에 강조색이 없어 굵게만 강조했습니다.")

    def style(i: int) -> tuple[str, str, str]:
        ln = lines[i]
        num = _rpr(ln[0])
        txt = _rpr(ln[-1])
        br = _rpr(brs[i]) if i < len(brs) else (_rpr(brs[-1]) if brs else txt)
        return num, txt, br

    normal = style(normal_i)
    if strong_idx is not None:
        strong = style(strong_idx)
    else:
        strong = tuple(r.replace("<a:rPr", '<a:rPr b="1"', 1) if ' b="' not in r else r for r in normal)  # type: ignore[assignment]

    # 글자 크기
    sz_m = re.search(r' sz="(\d+)"', normal[1])
    cur_pt = int(sz_m.group(1)) / 100 if sz_m else max_pt
    start_pt = max(cur_pt, max_pt)
    spc_m = re.search(r' spc="(-?\d+)"', normal[1])
    spc_pt = int(spc_m.group(1)) / 100 if spc_m else 0.0
    xf = re.search(r'<a:ext cx="(\d+)" cy="(\d+)"/>', sp_xml)
    body_pr = (re.search(r"<a:bodyPr\b[^>]*>", sp_xml) or [""])[0]

    def ins(name: str, default: int) -> int:
        m = re.search(fr' {name}="(\d+)"', body_pr)
        return int(m.group(1)) if m else default

    box_w = (int(xf.group(1)) - ins("lIns", 91440) - ins("rIns", 91440)) / EMU_PER_PT if xf else 700.0
    box_h = (int(xf.group(2)) - ins("tIns", 45720) - ins("bIns", 45720)) / EMU_PER_PT if xf else 520.0
    ls_m = re.search(r'<a:lnSpc><a:spcPct val="(\d+)"/>', ppr)
    line_spacing = int(ls_m.group(1)) / 100000 if ls_m else 1.0
    shown = [f"{k + 1}. {t}" if numbered else t for k, t in enumerate(items)]
    size, ok = fit_size(shown, start_pt, start_pt * min_ratio, box_w, box_h, line_spacing, spc_pt)
    if not ok:
        res.warnings.append(f"{path.name}: 소제목 {len(items)}개가 글자를 {size:g}pt까지 줄여도 넘칠 수 있습니다. "
                            "슬라이드 쇼로 확인하세요.")
    res.size_pt = float(size)
    s100 = int(round(size * 100))

    def build_par(k: int) -> str:
        parts = [ppr]
        for i, t in enumerate(items):
            num, txt, br = strong if i == k else normal
            if numbered:
                parts.append(_run(_set_size(num, s100), f"{i + 1}. "))
            parts.append(_run(_set_size(txt, s100), t))
            if i < len(items) - 1:
                parts.append(f"<a:br>{_set_size(br, s100)}</a:br>")
        return "<a:p>" + "".join(parts) + "</a:p>"

    def build_slide(k: int) -> bytes:
        new_sp = sp_xml.replace(par, build_par(k), 1)
        x = tpl.replace(sp_xml, new_sp, 1)
        x = re.sub(r'(<p14:creationId [^>]*val=")\d+(")', lambda m: f"{m.group(1)}{random.randint(10**8, 4 * 10**9)}{m.group(2)}", x)
        return x.encode("utf-8")

    # 슬라이드 다시 만들기 — 기존 슬라이드 부분을 모두 빼고 slide1..N을 새로 쓴다
    old_parts = {name for _, _, name in order}
    old_parts |= {re.sub(r"slides/(slide\d+\.xml)$", r"slides/_rels/\1.rels", n) for n in old_parts}
    pres = data["ppt/presentation.xml"].decode("utf-8")
    prels = data["ppt/_rels/presentation.xml.rels"].decode("utf-8")
    ct = data["[Content_Types].xml"].decode("utf-8")

    prels = re.sub(r'<Relationship [^>]*Type="' + re.escape(SLIDE_REL) + r'"[^>]*/>', "", prels)
    used = {int(m) for m in re.findall(r'Id="rId(\d+)"', prels)} | {0}
    first_id = int(order[0][0])
    max_id = max(int(i) for i, _, _ in order)
    new_ids: list[tuple[int, str]] = []
    rels_add = []
    next_rid = max(used) + 1
    for k in range(len(items)):
        rid = f"rId{next_rid}"
        next_rid += 1
        sid = first_id if k == 0 else max_id + k
        new_ids.append((sid, rid))
        rels_add.append(f'<Relationship Id="{rid}" Type="{SLIDE_REL}" Target="slides/slide{k + 1}.xml"/>')
    prels = prels.replace("</Relationships>", "".join(rels_add) + "</Relationships>", 1)
    sld = "".join(f'<p:sldId id="{sid}" r:id="{rid}"/>' for sid, rid in new_ids)
    pres = re.sub(r"<p:sldIdLst>.*?</p:sldIdLst>", f"<p:sldIdLst>{sld}</p:sldIdLst>", pres, count=1, flags=re.S)
    # 구역(section)이 있으면 슬라이드 id 목록을 모두 첫 구역에 둔다
    pres = re.sub(r"(<p14:sldIdLst>).*?(</p14:sldIdLst>)",
                  lambda m: m.group(1) + "".join(f'<p14:sldId id="{sid}"/>' for sid, _ in new_ids) + m.group(2),
                  pres, count=1, flags=re.S)
    if len(re.findall(r"<p14:sldIdLst>", pres)) > 1:
        raise BroadcastOutlineError(f"{path.name}에 구역이 여러 개라 자동으로 바꾸지 않았습니다.")

    ct = re.sub(r'<Override PartName="/ppt/slides/slide\d+\.xml"[^>]*/>', "", ct)
    ct = ct.replace("</Types>", "".join(
        f'<Override PartName="/ppt/slides/slide{k + 1}.xml" ContentType="{SLIDE_CT}"/>' for k in range(len(items)))
        + "</Types>", 1)

    new_data: dict[str, bytes] = {}
    for n, b in data.items():
        if n in old_parts:
            continue
        new_data[n] = b
    new_data["ppt/presentation.xml"] = pres.encode("utf-8")
    new_data["ppt/_rels/presentation.xml.rels"] = prels.encode("utf-8")
    new_data["[Content_Types].xml"] = ct.encode("utf-8")
    for k in range(len(items)):
        new_data[f"ppt/slides/slide{k + 1}.xml"] = build_slide(k)
        new_data[f"ppt/slides/_rels/slide{k + 1}.xml.rels"] = tpl_rels.encode("utf-8")
    if "docProps/app.xml" in new_data:
        new_data["docProps/app.xml"] = _fix_app(new_data["docProps/app.xml"].decode("utf-8"), len(items),
                                                " ".join(shown)).encode("utf-8")

    # 원래 zip 순서·압축 방식을 따르고, 새 슬라이드는 맨 뒤에
    tmp = path.with_name(f"~tmp-{uuid.uuid4().hex[:8]}-{path.name}")
    seen = set()
    with zipfile.ZipFile(tmp, "w", zipfile.ZIP_DEFLATED) as zo:
        for i in infos:
            if i.filename in new_data:
                zi = zipfile.ZipInfo(i.filename, i.date_time)
                zi.compress_type, zi.external_attr = i.compress_type, i.external_attr
                zo.writestr(zi, new_data[i.filename])
                seen.add(i.filename)
        for n, b in new_data.items():
            if n not in seen:
                zo.writestr(n, b)
    try:
        verify_outline_file(tmp, shown)
        os.replace(tmp, path)
    except PermissionError as exc:
        tmp.unlink(missing_ok=True)
        raise BroadcastOutlineError(f"{path.name}이 다른 프로그램에서 열려 있어 저장하지 못했습니다.") from exc
    finally:
        tmp.unlink(missing_ok=True)
    res.slides = len(items)
    return res


def _fix_app(app: str, n: int, title: str) -> str:
    """docProps/app.xml의 슬라이드 수와 '슬라이드 제목' 목록을 새 슬라이드 수에 맞춘다(모양이 다르면 그대로)."""
    try:
        app = re.sub(r"<Slides>\d+</Slides>", f"<Slides>{n}</Slides>", app, count=1)
        hp = re.search(r"<HeadingPairs><vt:vector size=\"\d+\"[^>]*>(.*?)</vt:vector></HeadingPairs>", app, re.S)
        tp = re.search(r"<TitlesOfParts><vt:vector size=\"(\d+)\"([^>]*)>(.*?)</vt:vector></TitlesOfParts>", app, re.S)
        if not hp or not tp:
            return app
        pairs = re.findall(r"<vt:variant><vt:lpstr>([^<]*)</vt:lpstr></vt:variant><vt:variant><vt:i4>(\d+)</vt:i4></vt:variant>",
                           hp.group(1))
        idx = next((i for i, (name, _) in enumerate(pairs) if "슬라이드" in name or "Slide" in name), None)
        entries = re.findall(r"<vt:lpstr>[^<]*</vt:lpstr>", tp.group(3))
        if idx is None or sum(int(c) for _, c in pairs) != len(entries):
            return app
        off, old = sum(int(c) for _, c in pairs[:idx]), int(pairs[idx][1])
        entries[off:off + old] = [f"<vt:lpstr>{_xml_escape(title)}</vt:lpstr>"] * n
        name = pairs[idx][0]
        hp_new = hp.group(0).replace(
            f"<vt:lpstr>{name}</vt:lpstr></vt:variant><vt:variant><vt:i4>{old}</vt:i4>",
            f"<vt:lpstr>{name}</vt:lpstr></vt:variant><vt:variant><vt:i4>{n}</vt:i4>", 1)
        tp_new = f'<TitlesOfParts><vt:vector size="{len(entries)}"{tp.group(2)}>{"".join(entries)}</vt:vector></TitlesOfParts>'
        return app.replace(hp.group(0), hp_new, 1).replace(tp.group(0), tp_new, 1)
    except Exception:
        return app


def verify_outline_file(path: Path, shown: list[str]) -> None:
    """저장 전 검사: zip·XML이 열리고, 슬라이드 수 = 소제목 수, n번째 슬라이드 글 = 소제목 전체, 강조가 한 줄."""
    from xml.dom import minidom

    with zipfile.ZipFile(path) as z:
        if z.testzip() is not None:
            raise BroadcastOutlineError("만든 파일의 zip이 깨졌습니다.")
        for n in z.namelist():
            if n.endswith(".xml") or n.endswith(".rels"):
                minidom.parseString(z.read(n))
        order = _slide_order(z)
        if len(order) != len(shown):
            raise BroadcastOutlineError(f"슬라이드 수 {len(order)} ≠ 소제목 수 {len(shown)}")
        want = "".join(shown).replace(" ", "")
        for k, (_, _, name) in enumerate(order):
            x = z.read(name).decode("utf-8")
            got = "".join(re.findall(r"<a:t>(.*?)</a:t>", x, re.S)).replace(" ", "")
            if got != _xml_escape(want).replace(" ", ""):
                raise BroadcastOutlineError(f"{k + 1}번째 슬라이드 글이 소제목과 다릅니다.")
