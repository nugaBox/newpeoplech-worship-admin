"""주보 PDF → 홈페이지 게시용 PNG 추출.

교회 홈페이지 주보 게시물은 PDF 1개 + 페이지별 PNG 2개를 첨부한다.
PNG는 낮은 해상도(120dpi)로 뽑는다.
"""

from __future__ import annotations

import re
import shutil
import subprocess
from pathlib import Path

DEFAULT_DPI = 120


def _have(cmd: str) -> bool:
    return shutil.which(cmd) is not None


def to_png(pdf_path: str | Path,
           out_dir: str | Path | None = None,
           dpi: int = DEFAULT_DPI,
           stem: str | None = None) -> list[Path]:
    """PDF의 각 페이지를 `{stem}_1.png`, `{stem}_2.png` … 로 저장한다.

    pdftoppm(poppler)이 있으면 그것을, 없으면 PyMuPDF를 쓴다.
    """
    pdf_path = Path(pdf_path)
    out_dir = Path(out_dir) if out_dir else pdf_path.parent
    out_dir.mkdir(parents=True, exist_ok=True)
    stem = stem or pdf_path.stem

    if _have("pdftoppm"):
        prefix = out_dir / stem
        subprocess.run(
            ["pdftoppm", "-png", "-r", str(dpi), str(pdf_path), str(prefix)],
            check=True, capture_output=True,
        )
        made = sorted(out_dir.glob(f"{stem}-*.png"))
        result = []
        for p in made:
            m = re.search(r"-(\d+)\.png$", p.name)
            page = int(m.group(1)) if m else 1
            target = out_dir / f"{stem}_{page}.png"
            if target.exists():
                target.unlink()
            p.rename(target)
            result.append(target)
        return result

    try:
        import fitz  # PyMuPDF
    except ImportError as exc:  # pragma: no cover
        raise RuntimeError(
            "PDF→PNG 변환 도구가 없습니다. poppler(pdftoppm)를 설치하거나 "
            "`pip install pymupdf` 하세요."
        ) from exc

    result = []
    with fitz.open(pdf_path) as doc:
        for i, page in enumerate(doc, start=1):
            pix = page.get_pixmap(dpi=dpi)
            target = out_dir / f"{stem}_{i}.png"
            pix.save(target)
            result.append(target)
    return result


def issue_stem(date_yyyymmdd: str, issue_no: str) -> str:
    """`20260816`, `1292` → `20260816-1292`"""
    return f"{date_yyyymmdd}-{str(issue_no).strip().rstrip('호')}"


def check_pages(pdf_path: str | Path, expected: int = 2) -> tuple[bool, int]:
    import pypdf
    n = len(pypdf.PdfReader(str(pdf_path)).pages)
    return n == expected, n
