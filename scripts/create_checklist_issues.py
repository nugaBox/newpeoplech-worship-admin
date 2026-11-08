"""docs/CHECKLIST.md의 큰 항목(## N. ...)마다 GitHub 이슈를 하나씩 만든다.

세부 항목(- [ ] ...)은 이슈 본문의 체크박스가 되어, 끝날 때마다 이슈에서 체크하고
모두 끝나면 이슈를 닫는다. 같은 제목의 이슈가 이미 있으면 건너뛴다.

사전 준비: GitHub CLI 설치 후 로그인
    winget install GitHub.cli
    gh auth login

실행:
    python scripts/create_checklist_issues.py           # 실제 생성
    python scripts/create_checklist_issues.py --dry-run # 만들 내용만 출력
"""

from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CHECKLIST = ROOT / "docs" / "CHECKLIST.md"
SECTION_RE = re.compile(r"^## (\d+)\. (.+)$")


def parse_sections(text: str) -> list[tuple[str, str]]:
    """(제목, 본문) 목록을 돌려준다. 번호 없는 '## 변경 기록' 등은 제외한다."""
    sections: list[tuple[str, str]] = []
    title: str | None = None
    lines: list[str] = []
    for line in text.splitlines():
        if line.startswith("## ") or line.strip() == "---":
            if title is not None:
                sections.append((title, "\n".join(lines).strip()))
            title, lines = None, []
            m = SECTION_RE.match(line)
            if m:
                title = f"[{m.group(1)}] {m.group(2)}"
            continue
        if title is not None:
            lines.append(line)
    if title is not None:
        sections.append((title, "\n".join(lines).strip()))
    return sections


def existing_titles() -> set[str]:
    out = subprocess.run(
        ["gh", "issue", "list", "--state", "all", "--limit", "200", "--json", "title"],
        cwd=ROOT, capture_output=True, text=True, encoding="utf-8", check=True,
    ).stdout
    return {item["title"] for item in json.loads(out)}


def create_issue(title: str, body: str) -> str:
    with tempfile.NamedTemporaryFile("w", suffix=".md", delete=False, encoding="utf-8") as f:
        f.write(body)
        body_path = f.name
    try:
        out = subprocess.run(
            ["gh", "issue", "create", "--title", title, "--body-file", body_path],
            cwd=ROOT, capture_output=True, text=True, encoding="utf-8", check=True,
        ).stdout
        return out.strip()
    finally:
        Path(body_path).unlink(missing_ok=True)


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()

    sections = parse_sections(CHECKLIST.read_text(encoding="utf-8"))
    if not sections:
        print(f"{CHECKLIST}에서 '## N. 제목' 형식의 항목을 찾지 못했습니다.")
        return 1

    footer = (
        "\n\n---\n원본: `docs/CHECKLIST.md`. 세부 항목이 끝날 때마다 체크하고, "
        "모두 끝나면 이 이슈를 닫는다."
    )

    if args.dry_run:
        for title, body in sections:
            print(f"=== {title} ===\n{body}{footer}\n")
        return 0

    try:
        done = existing_titles()
    except FileNotFoundError:
        print("gh 명령을 찾을 수 없습니다. 'winget install GitHub.cli' 후 'gh auth login'을 실행하세요.")
        return 1

    for title, body in sections:
        if title in done:
            print(f"건너뜀 (이미 있음): {title}")
            continue
        print(f"생성: {title} -> {create_issue(title, body + footer)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
