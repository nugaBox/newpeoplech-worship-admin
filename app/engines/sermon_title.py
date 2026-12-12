"""설교 영상 타이틀 그림(JPG) — Photoshop 템플릿 PSD의 글자만 바꿔 그 주 설교 영상 폴더에 저장한다.

템플릿: SERMON_TITLE_PSD (기본 D:\\설교 영상\\(Footage)\\{year}\\{year}-주일낮예배 설교-Title.psd, 그 해 파일이 없으면
가장 최근 연도). 2026-12-06 확인한 레이어 구성:

    제목 1줄 (그룹)  ─ 제목 / 주일낮예배 설교 / 특별예배 설교 / <절기> …
    제목 2줄 (그룹)  ─ 제목(두 줄) / 주일낮예배 설교 / 특별예배 설교 / <절기> …
    강해내용 | 설교본문  ─ "에스더 9장 18~32절"

- 제목이 SERMON_TITLE_LINE_CHARS(기본 14자, 공백 포함) 이하면 "제목 1줄", 넘으면 "제목 2줄"(단어 단위로 나눔)을 보인다.
- 주일낮예배면 "주일낮예배 설교" 레이어를, 절기예배면 그 절기 레이어(없으면 첫 "특별예배 설교" 레이어 글자를 바꿔서)를 보인다.
- 글꼴·크기·자간·위치·효과는 PSD 그대로다(Photoshop이 직접 그린다). 글자 내용과 레이어 보이기만 바꾼다.
- JPG(품질 12)로 <SERMON_VIDEO_ROOT>\\YYYY\\YYYYMMDD\\YYYYMMDD-주일낮예배 설교-Title.jpg 에 저장하고, PSD는 저장하지 않고 닫는다.
- 같은 이름의 JPG가 이미 있으면, 이 프로그램이 만든 것(.title-auto.json 기록과 수정 시각이 같음)일 때만 덮어쓴다.
  사람이 만든 파일은 그대로 두고 경고한다.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path
from typing import Any

from app.engines.obs_text import REF_RE
from app.engines.worship_ppt import break_title

LINE_BREAK_PS = "\r"
MARKER = ".title-auto.json"
DAY_LABEL = "주일낮예배 설교"
SPECIAL_PREFIX = "특별예배 설교"
GROUP_1 = "제목 1줄"
GROUP_2 = "제목 2줄"
TITLE_LAYER = "제목"
REF_LAYER = "강해내용 | 설교본문"

# Photoshop 상수
PS_DISPLAY_NO_DIALOGS = 3
PS_DO_NOT_SAVE = 2
PS_STANDARD_BASELINE = 1
PS_LOWERCASE = 2


class SermonTitleError(RuntimeError):
    pass


@dataclass
class SermonTitleResult:
    path: str = ""
    lines: int = 0
    label: str = ""
    skipped: str = ""
    warnings: list[str] = field(default_factory=list)


def find_template(pattern: str, year: int) -> Path:
    """'{year}'가 든 경로 틀에서 그 해 PSD, 없으면 가장 최근 연도 PSD."""
    want = Path(pattern.format(year=year))
    if want.is_file():
        return want
    for y in range(year - 1, year - 6, -1):
        p = Path(pattern.format(year=y))
        if p.is_file():
            return p
    raise SermonTitleError(f"설교 타이틀 PSD가 없습니다: {want}")


def title_text(title: str, max_chars: int) -> tuple[str, int]:
    """(Photoshop용 글자, 줄 수). 줄바꿈은 \\r."""
    t = re.sub(r"\s+", " ", title.strip())
    broken = break_title(t, max_chars)
    lines = [ln.strip() for ln in re.split(r"[\r\n\x0b]", broken) if ln.strip()]
    return LINE_BREAK_PS.join(lines), len(lines)


def reference_text(raw: str) -> str:
    m = REF_RE.search(raw or "")
    return f"{m.group(1)} {m.group(2)}장 {m.group(3)}절" if m else (raw or "").strip()


def feast_label(name: str) -> str:
    n = re.sub(r"\s+", " ", (name or "").strip())
    return n if n.endswith("설교") else f"{n} 설교"


def output_path(root: Path, sunday: date) -> Path:
    return root / f"{sunday:%Y}" / f"{sunday:%Y%m%d}" / f"{sunday:%Y%m%d}-주일낮예배 설교-Title.jpg"


def _owned(out: Path) -> bool:
    marker = out.parent / MARKER
    if not out.exists():
        return True
    try:
        rec = json.loads(marker.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return False
    return rec.get("file") == out.name and abs(float(rec.get("mtime", -1)) - out.stat().st_mtime) < 2


def _mark(out: Path) -> None:
    (out.parent / MARKER).write_text(json.dumps({"file": out.name, "mtime": out.stat().st_mtime}), encoding="utf-8")


def _by_name(coll: Any, name: str, what: str) -> Any:
    for i in range(1, coll.Count + 1):
        item = coll.Item(i)
        if item.Name == name:
            return item
    raise SermonTitleError(f"PSD에 '{name}' {what}이(가) 없습니다.")


def _layers(container: Any) -> list[Any]:
    return [container.ArtLayers.Item(i) for i in range(1, container.ArtLayers.Count + 1)]


def _set_labels(group: Any, kind: str, name: str, res: SermonTitleResult) -> None:
    """예배 이름 레이어 하나만 보이게 한다. 주일낮예배면 '주일낮예배 설교', 절기면 그 절기 레이어."""
    layers = _layers(group)
    idx = [i for i, ly in enumerate(layers) if ly.Name == DAY_LABEL or ly.Name.startswith(SPECIAL_PREFIX)]
    day = next((i for i in idx if layers[i].Name == DAY_LABEL), None)
    specials = [i for i in idx if layers[i].Name.startswith(SPECIAL_PREFIX)]
    pick = day
    if kind == "feast_day":
        want = feast_label(name)
        key = re.sub(r"\s|예배|설교|감사", "", want)
        pick = next((i for i in specials if re.sub(r"\s|예배|설교|감사", "", layers[i].TextItem.Contents) == key), None)
        if pick is None and specials:
            pick = specials[0]
            layers[pick].TextItem.Contents = want
        if pick is None:
            res.warnings.append(f"'{group.Name}'에 특별예배 설교 레이어가 없어 '{DAY_LABEL}'로 두었습니다.")
            pick = day
    if pick is None:
        raise SermonTitleError(f"'{group.Name}'에 '{DAY_LABEL}' 레이어가 없습니다.")
    for i in idx:
        layers[i].Visible = i == pick
    res.label = layers[pick].TextItem.Contents


def make_title_image(psd: Path, out: Path, kind: str, fields: dict[str, str], line_chars: int,
                     force: bool = False) -> SermonTitleResult:
    """Photoshop으로 PSD 글자를 바꿔 out(JPG)에 저장한다."""
    res = SermonTitleResult(str(out))
    title = (fields.get("R_A_설교제목") or "").strip()
    if not title:
        raise SermonTitleError("R_A_설교제목(설교 제목)이 비어 있습니다.")
    ref = reference_text(fields.get("R_A_본문") or "")
    if not ref:
        res.warnings.append("R_A_본문이 비어 있어 본문 글자는 PSD 그대로 두었습니다.")
    if not force and not _owned(out):
        res.skipped = f"{out.name}이 이미 있고 직접 만든 파일이라 덮어쓰지 않았습니다."
        return res
    text, nlines = title_text(title, line_chars)
    res.lines = nlines

    import pythoncom
    import win32com.client as win32

    pythoncom.CoInitialize()
    doc = None
    try:
        app = win32.Dispatch("Photoshop.Application")
        old_dialogs = app.DisplayDialogs
        app.DisplayDialogs = PS_DISPLAY_NO_DIALOGS
        try:
            doc = app.Open(str(psd))
            g1, g2 = _by_name(doc.LayerSets, GROUP_1, "그룹"), _by_name(doc.LayerSets, GROUP_2, "그룹")
            use, other = (g1, g2) if nlines == 1 else (g2, g1)
            use.Visible, other.Visible = True, False
            _by_name(use.ArtLayers, TITLE_LAYER, "레이어").TextItem.Contents = text
            _set_labels(use, kind, fields.get("R_A_예배명") or "", res)
            if ref:
                _by_name(doc.ArtLayers, REF_LAYER, "레이어").TextItem.Contents = ref
            opts = win32.Dispatch("Photoshop.JPEGSaveOptions")
            opts.Quality = 12
            opts.FormatOptions = PS_STANDARD_BASELINE
            opts.EmbedColorProfile = True
            out.parent.mkdir(parents=True, exist_ok=True)
            doc.SaveAs(str(out), opts, True, PS_LOWERCASE)
        finally:
            if doc is not None:
                try:
                    doc.Close(PS_DO_NOT_SAVE)
                except Exception:
                    pass
            app.DisplayDialogs = old_dialogs
    except SermonTitleError:
        raise
    except Exception as exc:
        raise SermonTitleError(f"Photoshop 작업 실패: {exc}") from exc
    finally:
        pythoncom.CoUninitialize()
    if not out.is_file() or out.stat().st_size < 10_000:
        raise SermonTitleError(f"JPG가 저장되지 않았습니다: {out}")
    _mark(out)
    return res
