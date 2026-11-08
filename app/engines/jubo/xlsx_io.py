"""주보_메일머지필드.xlsx 읽기/쓰기.

한글 "메일머지 만들기"가 데이터 원본으로 읽는 파일이라 **첫 시트는
1행=필드명, 2행=값 두 줄만** 있어야 한다. 안내문이나 예시 행을 데이터 시트에
끼워 넣으면 한글이 레코드 2건으로 읽는다. 설명은 별도 '안내' 시트에 둔다.
"""

from __future__ import annotations

from pathlib import Path

from openpyxl import Workbook, load_workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter

from .fields import BY_NAME, FIELD_NAMES, GROUPS, normalize

DATA_SHEET = "주보"
HELP_SHEET = "안내"

_HEADER_FONT = Font(name="Arial", bold=True, size=10)
_BODY_FONT = Font(name="Arial", size=10)
_FILL = {
    "기본": "FFF2CC", "인용글": "FCE4D6", "주일낮예배": "DDEBF7",
    "주일찬양예배": "E2EFDA", "수요예배": "EDEDED", "성경문제": "FFF2CC",
    "1분묵상": "E4DFEC", "월행사": "DEEAF6",
}


def write(path: str | Path, values: dict[str, str],
          fields: tuple[str, ...] = FIELD_NAMES) -> Path:
    """필드값을 한글 메일머지용 xlsx로 저장한다 (덮어쓰기)."""
    path = Path(path)
    v = normalize(values)

    wb = Workbook()
    ws = wb.active
    ws.title = DATA_SHEET

    for col, name in enumerate(fields, start=1):
        spec = BY_NAME.get(name)
        head = ws.cell(row=1, column=col, value=name)
        head.font = _HEADER_FONT
        head.alignment = Alignment(horizontal="center", vertical="center")
        if spec:
            head.fill = PatternFill("solid", fgColor=_FILL.get(spec.group, "FFFFFF"))
            head.comment = None
        body = ws.cell(row=2, column=col, value=v.get(name, ""))
        body.font = _BODY_FONT
        body.alignment = Alignment(vertical="top", wrap_text=True)
        ws.column_dimensions[get_column_letter(col)].width = 22
    ws.freeze_panes = "A2"
    ws.row_dimensions[2].height = 90

    help_ws = wb.create_sheet(HELP_SHEET)
    help_ws["A1"] = "이 파일은 한글 '메일머지 만들기'의 데이터 원본입니다"
    help_ws["A1"].font = Font(name="Arial", bold=True, size=12)
    rows = [
        ("", ""),
        ("규칙", "'주보' 시트는 1행=필드명, 2행=값 두 줄만 유지하세요. "
                 "행을 더 넣으면 한글이 주보를 여러 장 만듭니다."),
        ("^ (캐럿)", "같은 문단 안에서 줄만 바꿉니다. 한글 찾아바꾸기의 ^l 에 해당."),
        ("\\ (역슬래시)", "문단 자체를 나눕니다. 한글 찾아바꾸기의 ^n 에 해당. "
                          "F_인용글_내용에서만 씁니다."),
        ("", ""),
        ("필드 그룹", "색상"),
    ]
    for i, (a, b) in enumerate(rows, start=2):
        help_ws.cell(row=i, column=1, value=a).font = Font(name="Arial", bold=bool(a), size=10)
        help_ws.cell(row=i, column=2, value=b).font = _BODY_FONT
        help_ws.cell(row=i, column=2).alignment = Alignment(wrap_text=True, vertical="top")
    r = 2 + len(rows)
    for group in GROUPS:
        c = help_ws.cell(row=r, column=1, value=group)
        c.font = _BODY_FONT
        c.fill = PatternFill("solid", fgColor=_FILL.get(group, "FFFFFF"))
        names = [f.name for f in BY_NAME.values() if f.group == group]
        help_ws.cell(row=r, column=2, value=", ".join(names)).font = _BODY_FONT
        help_ws.cell(row=r, column=2).alignment = Alignment(wrap_text=True, vertical="top")
        r += 1
    help_ws.column_dimensions["A"].width = 16
    help_ws.column_dimensions["B"].width = 100

    path.parent.mkdir(parents=True, exist_ok=True)
    wb.save(path)
    return path


def read(path: str | Path) -> dict[str, str]:
    """xlsx에서 필드값을 읽는다 (1행 헤더 / 2행 값)."""
    wb = load_workbook(Path(path), data_only=True)
    ws = wb[DATA_SHEET] if DATA_SHEET in wb.sheetnames else wb.worksheets[0]
    header = [c.value for c in ws[1]]
    row = [c.value for c in ws[2]] if ws.max_row >= 2 else []
    out: dict[str, str] = {}
    for i, name in enumerate(header):
        if not name:
            continue
        val = row[i] if i < len(row) else ""
        out[str(name).strip()] = "" if val is None else str(val)
    return normalize(out)
