"""hwpx 템플릿 직접 편집 — 메일머지 치환 + 콰이어트툰 이미지 삽입.

한컴오피스 없이 동작한다. hwpx는 zip + XML이고, 템플릿의 메일머지 필드는
`<hp:t>{{필드명}}</hp:t>` 형태의 평문으로 들어있기 때문이다.

치환 규칙 (지난주 실제 산출물을 역분석해 확인함):
  '^'  → <hp:lineBreak/>   같은 문단 안에서 줄만 바꿈
  '\\'  → 새 <hp:p>         문단 자체를 나눔 (문단 속성/글자 속성 상속)

텍스트를 수정한 <hp:p>에서는 직계 <hp:linesegarray>를 반드시 지운다.
linesegarray는 원본 편집기가 저장한 줄 배치 캐시라, 남겨두면 새 텍스트가
옛 줄 배치에 맞춰 잘리거나 겹쳐 보인다. 한글이 파일을 열 때 다시 계산한다.
"""

from __future__ import annotations

import re
import shutil
import zipfile
from dataclasses import dataclass, field as dc_field
from pathlib import Path

from lxml import etree

from .fields import LINE_BREAK, PARA_BREAK, normalize

HP = "http://www.hancom.co.kr/hwpml/2011/paragraph"
HC = "http://www.hancom.co.kr/hwpml/2011/core"
OPF = "http://www.idpf.org/2007/opf/"
NS = {"hp": HP, "hc": HC, "opf": OPF}

PLACEHOLDER_RE = re.compile(r"\{\{([^{}]{1,40})\}\}")

# 그림 표시 폭 (HWPUNIT). 1분 묵상 칸 폭 — 지난주 산출물 실측값.
PIC_WIDTH = 11195
# 96dpi 기준 1px = 75 HWPUNIT
HWPUNIT_PER_PX = 75


def q(ns: str, tag: str) -> str:
    return f"{{{ns}}}{tag}"


@dataclass
class MergeReport:
    output: Path
    replaced: dict[str, int] = dc_field(default_factory=dict)
    unresolved: list[str] = dc_field(default_factory=list)
    image_inserted: bool = False
    image_note: str = ""

    @property
    def ok(self) -> bool:
        return not self.unresolved

    def summary(self) -> str:
        lines = [f"출력: {self.output}"]
        lines.append(f"치환한 필드: {len(self.replaced)}개 "
                     f"(총 {sum(self.replaced.values())}곳)")
        if self.image_inserted:
            lines.append(f"1분 묵상 그림: 삽입됨 — {self.image_note}")
        elif self.image_note:
            lines.append(f"1분 묵상 그림: {self.image_note}")
        if self.unresolved:
            lines.append(f"✗ 치환되지 않은 플레이스홀더 {len(self.unresolved)}개: "
                         + ", ".join(sorted(set(self.unresolved))))
        else:
            lines.append("✓ 남은 플레이스홀더 없음")
        return "\n".join(lines)


# ──────────────────────────────────────────────────────────────
# zip 입출력
# ──────────────────────────────────────────────────────────────

def _read_zip(path: Path) -> tuple[list[str], dict[str, bytes]]:
    with zipfile.ZipFile(path) as z:
        names = z.namelist()
        return names, {n: z.read(n) for n in names}


def _write_zip(path: Path, names: list[str], blobs: dict[str, bytes]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    with zipfile.ZipFile(tmp, "w", zipfile.ZIP_DEFLATED) as z:
        # mimetype은 hwpx 규약상 맨 앞에 무압축으로 들어간다.
        if "mimetype" in blobs:
            z.writestr(zipfile.ZipInfo("mimetype"), blobs["mimetype"],
                       compress_type=zipfile.ZIP_STORED)
        for n in names:
            if n == "mimetype":
                continue
            z.writestr(n, blobs[n])
        for n in blobs:
            if n not in names and n != "mimetype":
                z.writestr(n, blobs[n])
    shutil.move(str(tmp), str(path))


def _parse(blob: bytes) -> etree._ElementTree:
    return etree.fromstring(blob).getroottree()


def _serialize(tree: etree._ElementTree) -> bytes:
    return etree.tostring(tree, xml_declaration=True, encoding="UTF-8",
                          standalone=True)


# ──────────────────────────────────────────────────────────────
# 문단 조작
# ──────────────────────────────────────────────────────────────

def _drop_own_lineseg(p: etree._Element) -> None:
    """해당 문단의 '직계' linesegarray만 지운다. 하위 표 내부는 건드리지 않는다."""
    for child in list(p):
        if etree.QName(child).localname == "linesegarray":
            p.remove(child)


def _set_t_content(t: etree._Element, text: str) -> None:
    """<hp:t> 안을 text로 채운다. '^'는 <hp:lineBreak/>로 바꾼다."""
    for child in list(t):
        t.remove(child)
    parts = text.split(LINE_BREAK)
    t.text = parts[0]
    for part in parts[1:]:
        br = etree.SubElement(t, q(HP, "lineBreak"))
        br.tail = part


def _ancestor(el: etree._Element, localname: str) -> etree._Element | None:
    node = el.getparent()
    while node is not None:
        if etree.QName(node).localname == localname:
            return node
        node = node.getparent()
    return None


def _split_paragraph(t: etree._Element, parts: list[str]) -> None:
    """<hp:t>가 속한 문단을 parts 개수만큼의 문단으로 쪼갠다.

    첫 문단은 원본을 재사용하고(메일머지 fieldBegin 유지), 마지막 문단으로
    fieldEnd 같은 꼬리 요소를 옮긴다. 지난주 산출물과 동일한 구조가 된다.
    """
    run = _ancestor(t, "run")
    para = _ancestor(t, "p")
    if run is None or para is None:
        _set_t_content(t, LINE_BREAK.join(parts))
        return

    parent = para.getparent()
    idx = parent.index(para)

    # t 뒤에 남은 형제(fieldEnd ctrl, 빈 t 등)를 떼어낸다.
    siblings = list(run)
    tail_nodes = siblings[siblings.index(t) + 1:]
    for node in tail_nodes:
        run.remove(node)

    _set_t_content(t, parts[0])
    _drop_own_lineseg(para)

    new_paras: list[etree._Element] = []
    for part in parts[1:]:
        p2 = etree.Element(q(HP, "p"), attrib=dict(para.attrib))
        p2.set("id", "0")
        r2 = etree.SubElement(p2, q(HP, "run"), attrib=dict(run.attrib))
        t2 = etree.SubElement(r2, q(HP, "t"))
        _set_t_content(t2, part)
        new_paras.append(p2)

    for offset, p2 in enumerate(new_paras, start=1):
        parent.insert(idx + offset, p2)

    last_run = new_paras[-1][0] if new_paras else run
    for node in tail_nodes:
        last_run.append(node)


# ──────────────────────────────────────────────────────────────
# 치환
# ──────────────────────────────────────────────────────────────

def _iter_t(tree: etree._ElementTree):
    return tree.getroot().iter(q(HP, "t"))


def _full_text(t: etree._Element) -> str:
    out = [t.text or ""]
    for child in t:
        out.append(child.tail or "")
    return "".join(out)


def _replace_in_tree(tree: etree._ElementTree,
                     values: dict[str, str],
                     counter: dict[str, int]) -> None:
    # 1차: 문단 분리가 없는 값 (in-place)
    for t in list(_iter_t(tree)):
        text = _full_text(t)
        if "{{" not in text:
            continue
        matches = PLACEHOLDER_RE.findall(text)
        if not matches:
            continue
        if any(PARA_BREAK in values.get(m, "") for m in matches if m in values):
            continue
        new = text
        for name in matches:
            if name not in values:
                continue
            new = new.replace("{{%s}}" % name, values[name])
            counter[name] = counter.get(name, 0) + 1
        if new != text:
            _set_t_content(t, new)
            para = _ancestor(t, "p")
            if para is not None:
                _drop_own_lineseg(para)

    # 2차: 문단 분리가 있는 값 (하나씩, 매번 다시 훑는다)
    while True:
        target = None
        for t in _iter_t(tree):
            text = _full_text(t)
            for name in PLACEHOLDER_RE.findall(text):
                if name in values and PARA_BREAK in values[name]:
                    target = (t, text, name)
                    break
            if target:
                break
        if not target:
            break
        t, text, name = target
        filled = text.replace("{{%s}}" % name, values[name])
        parts = filled.split(PARA_BREAK)
        _split_paragraph(t, parts)
        counter[name] = counter.get(name, 0) + 1


def _remaining(tree: etree._ElementTree) -> list[str]:
    found = []
    for t in _iter_t(tree):
        found.extend(PLACEHOLDER_RE.findall(_full_text(t)))
    return found


# ──────────────────────────────────────────────────────────────
# 그림 삽입
# ──────────────────────────────────────────────────────────────

_PIC_XML = """<hp:pic xmlns:hp="{hp}" xmlns:hc="{hc}" id="{pid}" zOrder="29" numberingType="PICTURE" \
textWrap="SQUARE" textFlow="BOTH_SIDES" lock="0" dropcapstyle="None" href="" groupLevel="0" \
instid="{pid}" reverse="0">\
<hp:offset x="0" y="0"/><hp:orgSz width="{w}" height="{h}"/><hp:curSz width="0" height="0"/>\
<hp:flip horizontal="0" vertical="0"/>\
<hp:rotationInfo angle="0" centerX="{cx}" centerY="{cy}" rotateimage="1"/>\
<hp:renderingInfo><hc:transMatrix e1="1" e2="0" e3="0" e4="0" e5="1" e6="0"/>\
<hc:scaMatrix e1="1" e2="0" e3="0" e4="0" e5="1" e6="0"/>\
<hc:rotMatrix e1="1" e2="0" e3="0" e4="0" e5="1" e6="0"/></hp:renderingInfo>\
<hc:img binaryItemIDRef="{img}" bright="0" contrast="0" effect="REAL_PIC" alpha="0"/>\
<hp:imgRect><hc:pt0 x="0" y="0"/><hc:pt1 x="{w}" y="0"/><hc:pt2 x="{w}" y="{h}"/>\
<hc:pt3 x="0" y="{h}"/></hp:imgRect>\
<hp:imgClip left="0" right="{dw}" top="0" bottom="{dh}"/>\
<hp:inMargin left="0" right="0" top="0" bottom="0"/>\
<hp:imgDim dimwidth="{dw}" dimheight="{dh}"/><hp:effects/>\
<hp:sz width="{w}" widthRelTo="ABSOLUTE" height="{h}" heightRelTo="ABSOLUTE" protect="0"/>\
<hp:pos treatAsChar="0" affectLSpacing="0" flowWithText="1" allowOverlap="0" holdAnchorAndSO="0" \
vertRelTo="PARA" horzRelTo="COLUMN" vertAlign="TOP" horzAlign="LEFT" vertOffset="1119" horzOffset="616"/>\
<hp:outMargin left="0" right="0" top="0" bottom="0"/>\
<hp:shapeComment>그림입니다.
원본 그림의 이름: {fname}
원본 그림의 크기: 가로 {px}pixel, 세로 {py}pixel</hp:shapeComment></hp:pic>"""


def _image_size(path: Path) -> tuple[int, int]:
    from PIL import Image
    with Image.open(path) as im:
        return im.size


def _next_image_id(blobs: dict[str, bytes]) -> int:
    used = {int(m.group(1)) for n in blobs
            if (m := re.match(r"BinData/image(\d+)\.", n, re.I))}
    return (max(used) + 1) if used else 1


def _register_manifest(blobs: dict[str, bytes], img_id: str, href: str,
                       media_type: str) -> None:
    hpf = blobs["Contents/content.hpf"].decode("utf-8")
    if f'id="{img_id}"' in hpf:
        return
    entry = (f'<opf:item id="{img_id}" href="{href}" '
             f'media-type="{media_type}" isEmbeded="1"/>')
    anchor = '<opf:item id="section1"'
    if anchor in hpf:
        hpf = hpf.replace(anchor, entry + anchor, 1)
    else:
        hpf = hpf.replace("</opf:manifest>", entry + "</opf:manifest>", 1)
    blobs["Contents/content.hpf"] = hpf.encode("utf-8")


def _find_image_slot(tree: etree._ElementTree,
                     anchor_field: str = "R_묵상본문") -> etree._Element | None:
    """`{{R_묵상본문}}` 문단 바로 뒤의 빈 문단을 그림 자리로 본다."""
    root = tree.getroot()
    anchor_para = None
    for t in root.iter(q(HP, "t")):
        if "{{%s}}" % anchor_field in _full_text(t) or anchor_field in (t.text or ""):
            anchor_para = _ancestor(t, "p")
            break
    if anchor_para is None:
        return None
    parent = anchor_para.getparent()
    for sib in parent[parent.index(anchor_para) + 1:]:
        if etree.QName(sib).localname != "p":
            continue
        if not "".join(_full_text(t) for t in sib.iter(q(HP, "t"))).strip():
            return sib
        return None
    return None


def _insert_image(tree: etree._ElementTree, blobs: dict[str, bytes],
                  names: list[str], image_path: Path,
                  anchor_field: str) -> str:
    slot = _find_image_slot(tree, anchor_field)
    if slot is None:
        return f"자리를 찾지 못했습니다 ({{{{{anchor_field}}}}} 다음 빈 문단 없음)"

    px, py = _image_size(image_path)
    ext = image_path.suffix.lstrip(".").upper()
    ext = "PNG" if ext not in ("PNG", "JPG", "JPEG", "GIF", "BMP") else ext
    media = {"PNG": "image/png", "JPG": "image/jpg", "JPEG": "image/jpg",
             "GIF": "image/gif", "BMP": "image/bmp"}[ext]

    n = _next_image_id(blobs)
    img_id = f"image{n}"
    href = f"BinData/{img_id}.{ext}"
    blobs[href] = image_path.read_bytes()
    names.append(href)
    _register_manifest(blobs, img_id, href, media)

    w = PIC_WIDTH
    h = max(1, round(w * py / px))
    pic_xml = _PIC_XML.format(
        hp=HP, hc=HC, pid=1162545769 + n, w=w, h=h, cx=w // 2, cy=h // 2,
        img=img_id, dw=px * HWPUNIT_PER_PX, dh=py * HWPUNIT_PER_PX,
        fname=image_path.name, px=px, py=py,
    )
    pic = etree.fromstring(pic_xml)

    run = slot.find(q(HP, "run"))
    if run is None:
        run = etree.SubElement(slot, q(HP, "run"))
    for child in list(run):
        run.remove(child)
    run.append(pic)
    etree.SubElement(run, q(HP, "t"))
    _drop_own_lineseg(slot)
    return f"{image_path.name} ({px}×{py}px → {w}×{h} HWPUNIT)"


# ──────────────────────────────────────────────────────────────
# 진입점
# ──────────────────────────────────────────────────────────────

def merge(template_path: str | Path,
          output_path: str | Path,
          values: dict[str, str],
          image_path: str | Path | None = None,
          image_anchor: str = "R_묵상본문") -> MergeReport:
    """템플릿 hwpx에 값을 채우고 그림을 넣어 완성본을 저장한다."""
    template_path = Path(template_path)
    output_path = Path(output_path)
    values = normalize(values)

    names, blobs = _read_zip(template_path)
    counter: dict[str, int] = {}
    unresolved: list[str] = []
    image_note = "이미지를 지정하지 않았습니다"
    image_inserted = False

    section_names = sorted(n for n in names
                           if re.fullmatch(r"Contents/section\d+\.xml", n))
    trees = {n: _parse(blobs[n]) for n in section_names}

    # 그림을 먼저 넣는다 — 자리를 {{R_묵상본문}} 플레이스홀더로 찾기 때문에
    # 텍스트 치환보다 앞서야 한다.
    if image_path:
        image_path = Path(image_path)
        if not image_path.is_file():
            image_note = f"파일이 없습니다: {image_path}"
        else:
            for name in section_names:
                note = _insert_image(trees[name], blobs, names,
                                     image_path, image_anchor)
                if not note.startswith("자리를"):
                    image_note, image_inserted = note, True
                    break
            else:
                image_note = f"자리를 찾지 못했습니다 (앵커: {image_anchor})"

    for name, tree in trees.items():
        _replace_in_tree(tree, values, counter)

    for name, tree in trees.items():
        unresolved.extend(_remaining(tree))
        blobs[name] = _serialize(tree)

    # 미리보기 텍스트는 옛 내용이 남으므로 비운다 (한글이 다시 만든다).
    if "Preview/PrvText.txt" in blobs:
        blobs["Preview/PrvText.txt"] = b""

    _write_zip(output_path, names, blobs)
    return MergeReport(output=output_path, replaced=counter,
                       unresolved=unresolved, image_inserted=image_inserted,
                       image_note=image_note)


def extract_text(hwpx_path: str | Path) -> str:
    """검증용 — hwpx 본문 텍스트를 문단 단위로 뽑는다."""
    names, blobs = _read_zip(Path(hwpx_path))
    out: list[str] = []
    for name in sorted(n for n in names
                       if re.fullmatch(r"Contents/section\d+\.xml", n)):
        tree = _parse(blobs[name])
        for p in tree.getroot().iter(q(HP, "p")):
            buf = []
            for t in p.iter(q(HP, "t")):
                buf.append(t.text or "")
                for child in t:
                    if etree.QName(child).localname == "lineBreak":
                        buf.append("\n")
                    buf.append(child.tail or "")
            line = "".join(buf).strip()
            if line:
                out.append(line)
    return "\n".join(out)


def placeholders(hwpx_path: str | Path) -> list[str]:
    """템플릿에 들어있는 플레이스홀더 목록."""
    names, blobs = _read_zip(Path(hwpx_path))
    found: list[str] = []
    for name in sorted(n for n in names
                       if re.fullmatch(r"Contents/section\d+\.xml", n)):
        found.extend(PLACEHOLDER_RE.findall(blobs[name].decode("utf-8", "ignore")))
    return sorted(set(found))
