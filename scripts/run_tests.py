"""자동 테스트 — 경로·API·파일 매칭·(가능 시) COM 환경."""

from __future__ import annotations

import json
import os
import sys
import tempfile
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass, field
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from app.config import settings  # noqa: E402
from app.engines.file_matcher import (  # noqa: E402
    FileMatchError,
    find_hymn_file,
    find_hymn_slideshow_file,
    find_responsive_file,
    resolve_chosen_file,
)
from app.engines.scripture import (  # noqa: E402
    build_slides,
    get_loaded_verse_count,
    load_bible_index,
    lookup_verses,
    parse_reference,
)
from app.path_settings import get_resolved_path  # noqa: E402


@dataclass
class TestResult:
    name: str
    passed: bool
    detail: str = ""


@dataclass
class TestReport:
    results: list[TestResult] = field(default_factory=list)

    def add(self, name: str, passed: bool, detail: str = "") -> None:
        self.results.append(TestResult(name, passed, detail))

    @property
    def passed(self) -> int:
        return sum(1 for r in self.results if r.passed)

    @property
    def failed(self) -> int:
        return sum(1 for r in self.results if not r.passed)

    def to_dict(self) -> dict:
        return {
            "summary": {"passed": self.passed, "failed": self.failed, "total": len(self.results)},
            "results": [{"name": r.name, "passed": r.passed, "detail": r.detail} for r in self.results],
        }


def test_paths(report: TestReport) -> None:
    checks = [
        ("주보 hwpx 템플릿", settings.hwp_template_path, settings.hwp_template_path.is_file()),
        ("낮예배 pptx 템플릿", settings.day_ppt_template_path, settings.day_ppt_template_path.is_file()),
        ("찬송가 PPT 폴더", settings.hymn_ppt_dir, settings.hymn_ppt_dir.is_dir()),
        ("교독문 PPT 폴더", settings.responsive_ppt_dir, settings.responsive_ppt_dir.is_dir()),
    ]
    for label, path, ok in checks:
        report.add(f"경로: {label}", ok, str(path))


def test_file_matcher(report: TestReport) -> None:
    try:
        hymn = find_hymn_file(settings.hymn_ppt_dir, "1장")
        report.add("찬송가 매칭 (1장)", hymn.name.startswith("찬001_"), hymn.name)
    except Exception as exc:
        report.add("찬송가 매칭 (1장)", False, str(exc))

    try:
        resp = find_responsive_file(settings.responsive_ppt_dir, "1번")
        report.add("교독문 매칭 (1번)", resp.name.startswith("교독문001_"), resp.name)
    except Exception as exc:
        report.add("교독문 매칭 (1번)", False, str(exc))

    try:
        resp35 = find_responsive_file(settings.responsive_ppt_dir, "35번")
        report.add("교독문 매칭 (35번)", "035" in resp35.name or "35" in resp35.name, resp35.name)
    except Exception as exc:
        report.add("교독문 매칭 (35번)", False, str(exc))


def test_file_matcher_priority(report: TestReport) -> None:
    """임시 폴더로 PPT 생성용 확장자 우선순위·다중 후보 확인."""
    with tempfile.TemporaryDirectory() as tmp:
        d = Path(tmp)
        for name in (
            "찬001_만복의근원.ppsx",
            "찬001_만복의근원.pptx",
            "찬001_만복의근원.ppt",
            "찬002_찬양성부.pps",
            "찬002_찬양성부.ppsx",
            "찬003_다른제목A.pptx",
            "찬003_다른제목B.pptx",
            "찬003_다른제목B.ppsx",
            "찬004_문서.pdf",
            "교독문005_시편.ppsx",
            "교독문005_시편.pptx",
            "교독문006_가.pptx",
            "교006_나.pptx",
        ):
            (d / name).write_bytes(b"")

        hymn = find_hymn_file(d, "1장")
        report.add("매칭 우선순위: pptx > ppt > ppsx", hymn.name == "찬001_만복의근원.pptx", hymn.name)

        hymn2 = find_hymn_file(d, "2")
        report.add("매칭 우선순위: ppsx > pps", hymn2.name == "찬002_찬양성부.ppsx", hymn2.name)

        try:
            find_hymn_file(d, "3")
            report.add("매칭: 제목이 다르면 후보 반환", False, "예외가 나지 않음")
        except FileMatchError as exc:
            ok = exc.candidates == ["찬003_다른제목A.pptx", "찬003_다른제목B.pptx"]
            report.add("매칭: 제목이 다르면 후보 반환", ok, ", ".join(exc.candidates))

        try:
            find_hymn_file(d, "4")
            report.add("매칭: PPT가 아닌 파일 제외", False, "예외가 나지 않음")
        except FileMatchError as exc:
            report.add("매칭: PPT가 아닌 파일 제외", not exc.candidates, str(exc))

        resp = find_responsive_file(d, "5번")
        report.add("교독문 매칭 우선순위 pptx", resp.name == "교독문005_시편.pptx", resp.name)

        try:
            find_responsive_file(d, "6")
            report.add("교독문 매칭: 다른 파일 후보 반환", False, "예외가 나지 않음")
        except FileMatchError as exc:
            report.add("교독문 매칭: 다른 파일 후보 반환", len(exc.candidates) == 2, ", ".join(exc.candidates))

        show = find_hymn_slideshow_file(d, "1")
        report.add("슬라이드쇼 매칭은 ppsx 우선 유지", show.suffix == ".ppsx", show.name)

        chosen = resolve_chosen_file(d, "찬003_다른제목B.pptx", label="찬송가 PPT")
        report.add("후보 선택 파일 확인", chosen.name == "찬003_다른제목B.pptx", chosen.name)
        try:
            resolve_chosen_file(d, "..\\run_tests.py", label="찬송가 PPT")
            report.add("후보 선택: 폴더 밖 경로 차단", False, "예외가 나지 않음")
        except FileMatchError as exc:
            report.add("후보 선택: 폴더 밖 경로 차단", True, str(exc))


def test_mail_merge_fields(report: TestReport) -> None:
    path = ROOT / "app" / "data" / "mail_merge_fields.json"
    if not path.is_file():
        report.add("메일머지 필드 JSON", False, "파일 없음")
        return
    data = json.loads(path.read_text(encoding="utf-8"))
    ok = len(data) >= 60
    report.add("메일머지 필드 JSON", ok, f"{len(data)}개 필드")


def test_section_config(report: TestReport) -> None:
    path = ROOT / "app" / "section_config" / "sunday_day.json"
    data = json.loads(path.read_text(encoding="utf-8"))
    sections = data.get("sections", [])
    report.add("sunday_day.json 구역 정의", len(sections) == 8, f"{len(sections)}개 구역")


def test_scripture(report: TestReport) -> None:
    csv_path = get_resolved_path("bible_nkrv_csv")
    if not csv_path.is_file():
        report.add("성경 CSV", False, str(csv_path))
        return

    try:
        count = load_bible_index(csv_path)
        report.add("성경 CSV 로드", count > 30000, f"{count}절")
    except Exception as exc:
        report.add("성경 CSV 로드", False, str(exc))
        return

    try:
        verses = lookup_verses("시 1:1")
        ok = len(verses) == 1 and "복 있는 사람" in verses[0].text
        report.add("성경 조회 시 1:1", ok, verses[0].text[:40])
    except Exception as exc:
        report.add("성경 조회 시 1:1", False, str(exc))

    try:
        parsed = parse_reference("시편 1:1-3")
        ok = parsed.verse_start == 1 and parsed.verse_end == 3
        report.add("성경 참조 파싱 시편 1:1-3", ok, f"{parsed.verse_start}~{parsed.verse_end}")
    except Exception as exc:
        report.add("성경 참조 파싱 시편 1:1-3", False, str(exc))

    try:
        slides = build_slides("시 1:1-6")
        report.add("성경 슬라이드 분할", len(slides) == 2, f"{len(slides)}장")
    except Exception as exc:
        report.add("성경 슬라이드 분할", False, str(exc))

    try:
        slides = build_slides("마태복음 6장 9~13절")
        ok = len(slides) == 1 and len(slides[0].verses) == 5
        report.add("성경 목차 형식 '마태복음 6장 9~13절'", ok, slides[0].reference_label)
    except Exception as exc:
        report.add("성경 목차 형식 '마태복음 6장 9~13절'", False, str(exc))

    report.add("성경 로드 상태", get_loaded_verse_count() > 0, f"{get_loaded_verse_count()}절")

    try:
        from app.engines.scripture_ppt import get_scripture_template_path

        configured = get_resolved_path("scripture_ppt_template")
        template = get_scripture_template_path()
        expected = configured if configured.is_file() else ROOT / "docs" / "성경구절-템플릿.pptx"
        report.add("성경 PPT 템플릿 설정 사용", template == expected and template.is_file(), str(template))
    except Exception as exc:
        report.add("성경 PPT 템플릿 설정 사용", False, str(exc))


def test_api(base_url: str, report: TestReport) -> None:
    def get(path: str) -> tuple[int, dict | str]:
        req = urllib.request.Request(base_url + path)
        with urllib.request.urlopen(req, timeout=10) as res:
            body = res.read().decode("utf-8")
            try:
                return res.status, json.loads(body)
            except json.JSONDecodeError:
                return res.status, body

    try:
        status, body = get("/health")
        report.add("API /health", status == 200 and body.get("status") == "ok", str(body))
    except urllib.error.URLError as exc:
        report.add("API /health", False, f"서버 미실행: {exc}")
        return

    try:
        status, body = get("/api/bulletin/fields")
        count = len(body.get("fields", [])) if isinstance(body, dict) else 0
        report.add("API /api/bulletin/fields", status == 200 and count == 65, f"{count}개")
    except Exception as exc:
        report.add("API /api/bulletin/fields", False, str(exc))

    try:
        status, body = get("/api/settings/paths")
        paths = body.get("paths", []) if isinstance(body, dict) else []
        # 기본값 없는 선택 항목(Snaz 등)이 미설정이면 존재 검사에서 제외
        paths = [p for p in paths if not (p.get("optional") and not p.get("path"))]
        all_ok = all(p.get("exists") for p in paths)
        report.add("API /api/settings/paths", status == 200 and all_ok, f"{sum(p.get('exists') for p in paths)}/{len(paths)} OK")
    except Exception as exc:
        report.add("API /api/settings/paths", False, str(exc))

    try:
        status, body = get("/api/settings/runtime")
        report.add(
            "API /api/settings/runtime",
            status == 200 and body.get("run_mode") in ("development", "production"),
            body.get("mode_label", ""),
        )
    except Exception as exc:
        report.add("API /api/settings/runtime", False, str(exc))

    try:
        status, body = get("/api/server/status")
        report.add(
            "API /api/server/status",
            status == 200 and body.get("status") == "running",
            f"uptime={body.get('uptime_seconds', 0)}s",
        )
    except Exception as exc:
        report.add("API /api/server/status", False, str(exc))

    try:
        status, body = get("/api/outlines/schema")
        count = len(body.get("fields", [])) if isinstance(body, dict) else 0
        report.add("API /api/outlines/schema", status == 200 and count > 0, f"{count}개")
    except Exception as exc:
        report.add("API /api/outlines/schema", False, str(exc))

    try:
        status, body = get("/api/favorites")
        count = len(body.get("items", [])) if isinstance(body, dict) else 0
        report.add("API /api/favorites", status == 200 and count > 0, f"{count}개")
    except Exception as exc:
        report.add("API /api/favorites", False, str(exc))

    try:
        status, body = get("/api/scripture/status")
        ok = status == 200 and body.get("loaded") and body.get("verse_count", 0) > 30000
        report.add("API /api/scripture/status", ok, str(body))
    except Exception as exc:
        report.add("API /api/scripture/status", False, str(exc))

    try:
        status, body = get("/api/scripture?ref=" + urllib.parse.quote("시 1:1"))
        ok = status == 200 and body.get("verse_start") == 1
        report.add("API /api/scripture 조회", ok, body.get("reference_label", ""))
    except Exception as exc:
        report.add("API /api/scripture 조회", False, str(exc))


def test_jubo_build(report: TestReport) -> None:
    """jubo 엔진 주보 생성 — 출력 루트는 임시 폴더, 실제 템플릿은 읽기만 한다."""
    from app.engines.hwp_engine import (
        BulletinPathError,
        build_bulletin_jubo,
        issue_output_path,
        next_free_variant,
    )
    from app.engines.jubo import fields as F

    template = settings.hwp_template_path
    if not template.is_file():
        report.add("jubo 주보 생성", False, f"템플릿 없음: {template}")
        return

    values = {spec.name: spec.sample for spec in F.FIELDS}
    values.update({"F_날짜": "2026년 11월 15일", "F_호수": "1305", "F_생일자": ""})
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp) / "issues"
        out = issue_output_path(root, values)
        report.add(
            "jubo 출력 경로 YYYY/YYYYMMDD-호수.hwpx",
            out.relative_to(root).as_posix() == "2026/20261115-1305.hwpx",
            out.relative_to(root).as_posix(),
        )
        try:
            issue_output_path(root, {**values, "F_날짜": "11/15"})
            report.add("jubo 날짜 형식 오류 거부", False, "예외가 나지 않음")
        except BulletinPathError as exc:
            report.add("jubo 날짜 형식 오류 거부", True, str(exc))
        try:
            issue_output_path(root, {**values, "F_호수": "1305호"})
            report.add("jubo 호수 형식 오류 거부", False, "예외가 나지 않음")
        except BulletinPathError as exc:
            report.add("jubo 호수 형식 오류 거부", True, str(exc))

        try:
            result = build_bulletin_jubo(template, out, values)
            ok = out.is_file() and out.stat().st_size > 1000
            report.add("jubo 주보 생성", ok, f"{out.name}, 남은 플레이스홀더 {len(result.unresolved)}개")
            leftovers = [p.name for p in out.parent.iterdir() if p.name.startswith("~$")]
            report.add("jubo 임시 파일 정리", not leftovers, ", ".join(leftovers))
        except Exception as exc:
            report.add("jubo 주보 생성", False, str(exc))
            return

        before = out.read_bytes()
        try:
            build_bulletin_jubo(template, out, {**values, "F_호수": "9999"})
            report.add("jubo 기존 완성본 덮어쓰지 않음", False, "예외가 나지 않음")
        except FileExistsError:
            report.add("jubo 기존 완성본 덮어쓰지 않음", out.read_bytes() == before, out.name)

        variant = next_free_variant(out)
        report.add("jubo 다른 이름 -v2", variant.name == "20261115-1305-v2.hwpx", variant.name)

        backup_dir = Path(tmp) / "backup"
        result = build_bulletin_jubo(template, out, values, overwrite=True, backup_dir=backup_dir)
        backups = list(backup_dir.glob("20261115-1305_*.hwpx"))
        report.add(
            "jubo 덮어쓰기 전 백업",
            result.backup is not None and len(backups) == 1 and backups[0].read_bytes() == before,
            str(result.backup.name if result.backup else ""),
        )


def test_hwp_install(report: TestReport) -> None:
    hwp = Path(r"C:\Program Files (x86)\HNC\Office 2024\HOffice130\Bin\Hwp.exe")
    report.add("한글(Hwp.exe) 설치", hwp.is_file(), str(hwp))


def test_com(report: TestReport) -> None:
    try:
        import win32com.client as win32
    except ImportError:
        report.add("pywin32 설치", False, "pip install pywin32 필요")
        return
    report.add("pywin32 설치", True, "")

    try:
        from app.engines.ppt_com import acquire_powerpoint, release_powerpoint

        session = acquire_powerpoint()
        ver = session.app.Version
        release_powerpoint(session, None)
        report.add("PowerPoint COM", True, f"버전 {ver}")
    except Exception as exc:
        report.add("PowerPoint COM", False, str(exc))

    try:
        # Quit하지 않는다 — 사용자가 열어 둔 한글 문서까지 닫힐 수 있다
        hwp = win32.gencache.EnsureDispatch("HWPFrame.HwpObject")
        del hwp
        report.add("한글 COM", True, "")
    except Exception as exc:
        report.add("한글 COM", False, str(exc))


def main() -> int:
    # --skip-com: 예배 중처럼 PowerPoint·한글을 건드리면 안 될 때 COM 테스트 생략
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    skip_com = "--skip-com" in sys.argv or os.environ.get("WORSHIP_TEST_SKIP_COM") == "1"
    base_url = args[0] if args else "http://127.0.0.1:8000"
    report = TestReport()
    test_paths(report)
    test_file_matcher(report)
    test_file_matcher_priority(report)
    test_mail_merge_fields(report)
    test_section_config(report)
    test_scripture(report)
    test_jubo_build(report)
    test_hwp_install(report)
    if skip_com:
        report.add("COM 테스트", True, "--skip-com: 생략")
    else:
        test_com(report)
    test_api(base_url, report)

    out_path = ROOT / "app" / "data" / "test_report.json"
    out_path.write_text(json.dumps(report.to_dict(), ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(report.to_dict(), ensure_ascii=False, indent=2))
    return 0 if report.failed == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
