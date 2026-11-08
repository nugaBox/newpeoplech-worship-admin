"""지난주 주보에서 값을 되읽는다.

주보를 만들 때 `광주새백성교회_주보_2026.hwpx`에는 아직 **지난주** 내용이 들어있다.
그리고 한글이 메일머지로 만든 파일은 MAILMERGE 누름틀(fieldBegin/fieldEnd)을
그대로 유지하므로, 누름틀 사이의 텍스트를 읽으면 지난주 필드값을 정확히 복원할 수 있다.
PDF를 OCR하거나 추정할 필요가 없다.

hwpx가 없을 때만 PDF에서 최소한의 정보(날짜·주차·호수)를 뽑는 보조 경로를 쓴다.
"""

from __future__ import annotations

import re
import zipfile
from pathlib import Path

from lxml import etree

from .fields import LINE_BREAK, PARA_BREAK, normalize

HP = "http://www.hancom.co.kr/hwpml/2011/paragraph"


def _q(tag: str) -> str:
    return f"{{{HP}}}{tag}"


def _render_t(t: etree._Element) -> str:
    buf = [t.text or ""]
    for child in t:
        if etree.QName(child).localname == "lineBreak":
            buf.append(LINE_BREAK)
        buf.append(child.tail or "")
    return "".join(buf)


def from_hwpx(path: str | Path) -> dict[str, str]:
    """생성된 주보 hwpx에서 메일머지 필드값을 복원한다."""
    path = Path(path)
    values: dict[str, str] = {}

    with zipfile.ZipFile(path) as z:
        sections = sorted(n for n in z.namelist()
                          if re.fullmatch(r"Contents/section\d+\.xml", n))
        for name in sections:
            root = etree.fromstring(z.read(name))
            active: str | None = None
            begin_id: str | None = None
            buf: list[str] = []
            started_para = False

            for el in root.iter():
                local = etree.QName(el).localname

                if local == "fieldBegin" and el.get("type") == "MAILMERGE":
                    cmd = None
                    for sp in el.iter(_q("stringParam")):
                        if sp.get("name") == "Command":
                            cmd = (sp.text or "").strip()
                            break
                    if cmd:
                        # 누름틀은 이미 어떤 문단 안에서 시작한다 → started_para=True
                        active, begin_id, buf, started_para = cmd, el.get("id"), [], True
                    continue

                if local == "fieldEnd" and active:
                    if el.get("beginIDRef") == begin_id:
                        text = "".join(buf).strip()
                        prev = values.get(active, "")
                        if len(text) >= len(prev):
                            values[active] = text
                        active, begin_id, buf = None, None, []
                    continue

                if not active:
                    continue

                if local == "p":
                    if started_para and buf:
                        buf.append(PARA_BREAK)
                    started_para = True
                elif local == "t":
                    buf.append(_render_t(el))

    return normalize(values)


_PDF_HEAD_RE = re.compile(
    r"(?P<y>\d{4})년\s*(?P<m>\d{1,2})월\s*(?P<d>\d{1,2})일\s*주일\s*"
    r"(?P<week>\d{1,3})주\s*제(?P<no>\d{3,5})호"
)
_PDF_QUIZ_RE = re.compile(r"성경문제\s*(?P<no>\d{3,5})호")


def from_pdf(path: str | Path) -> dict[str, str]:
    """PDF에서 최소한의 값만 뽑는다 (hwpx가 없을 때의 보조 경로)."""
    import pypdf

    reader = pypdf.PdfReader(str(path))
    text = "\n".join(page.extract_text() or "" for page in reader.pages)
    text = re.sub(r"\s+", " ", text)

    out: dict[str, str] = {}
    if m := _PDF_HEAD_RE.search(text):
        out["F_날짜"] = f"{int(m['y'])}년 {int(m['m'])}월 {int(m['d'])}일"
        out["F_주차"] = str(int(m["week"]))
        out["F_호수"] = str(int(m["no"]))
    if m := _PDF_QUIZ_RE.search(text):
        out["R_문제호수"] = f"{int(m['no'])}호"
    return out


def latest_pdf(folder: str | Path) -> Path | None:
    """`■ 새백성교회보/2026/` 에서 가장 최근 주보 PDF."""
    folder = Path(folder)
    if not folder.is_dir():
        return None
    cands = sorted(p for p in folder.glob("*.pdf")
                   if re.fullmatch(r"\d{8}-\d{3,5}", p.stem))
    return cands[-1] if cands else None


def carry_over(prev: dict[str, str], keep_prefixes: tuple[str, ...]) -> dict[str, str]:
    """'지난주 그대로' 지시가 있을 때 해당 예배 블록을 통째로 승계한다.

    keep_prefixes 예: ("R_C_",) → 수요예배 전체 승계
    """
    return {k: v for k, v in prev.items()
            if any(k.startswith(p) for p in keep_prefixes) and v}


_DATE_RE = re.compile(r"(\d{4})년\s*(\d{1,2})월\s*(\d{1,2})일")


def next_issue(prev: dict[str, str]) -> dict[str, str]:
    """지난주 값에서 이번주 날짜·주차·호수·성경문제호수를 +1 한 제안값."""
    from datetime import date, timedelta

    out: dict[str, str] = {}
    if m := _DATE_RE.search(prev.get("F_날짜", "")):
        y, mo, d = (int(x) for x in m.groups())
        nxt = date(y, mo, d) + timedelta(days=7)
        out["F_날짜"] = f"{nxt.year}년 {nxt.month}월 {nxt.day}일"
    for key in ("F_주차", "F_호수"):
        val = prev.get(key, "")
        if val.isdigit():
            out[key] = str(int(val) + 1)
    if m := re.match(r"\s*(\d+)", prev.get("R_문제호수", "")):
        out["R_문제호수"] = f"{int(m.group(1)) + 1}호"
    # 지난주 '다음주 기도자'가 이번주 기도자가 된다
    if prev.get("R_A_차주기도"):
        out["R_A_기도자"] = prev["R_A_차주기도"]
    if prev.get("R_B_차주기도"):
        out["R_B_기도자"] = prev["R_B_차주기도"]
    return out
