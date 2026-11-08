"""주보 hwpx 생성.

기본은 jubo 라이브러리(hwpx 직접 편집, 한글 불필요)로 만든다 — `build_bulletin_jubo`.
한글 COM 메일머지(`generate_bulletin_hwp`)는 예비 엔진으로 남겨 둔다.

한글 COM(HWPFrame.HwpObject)이 새 Hwp.exe를 띄우는지, 사용자가 연 한글에 붙는지는
설치 환경에 따라 다를 수 있다. Dispatch 전후 Hwp.exe PID를 비교해서 새로 생긴 프로세스면
우리 인스턴스로 보고 끝에 Quit하고, 그렇지 않으면 사용자 한글로 보고 우리가 연 문서만 닫는다.
"""

from __future__ import annotations

import logging
import os
import re
import shutil
import tempfile
import threading
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any

from app.engines.ppt_com import ComRetryProxy, retry_busy, com_call, list_process_ids

logger = logging.getLogger(__name__)

# 같은 출력 파일을 지우고 쓰는 작업, Quit 판단이 겹치지 않도록 직렬화
HWP_LOCK = threading.RLock()

HWP_IMAGE = "Hwp.exe"


def _get_hwp() -> Any:
    import win32com.client as win32

    hwp = ComRetryProxy(retry_busy(win32.gencache.EnsureDispatch, "HWPFrame.HwpObject"))
    try:
        hwp.RegisterModule("FilePathCheckDLL", "SecurityModule")
    except Exception:
        pass
    return hwp


def _format_hwp_value(value: str) -> str:
    """한글 줄바꿈: ^ → \\n (엔터)."""
    return (value or "").replace("^", "\n")


def _is_own_instance(before: set[int] | None, after: set[int] | None) -> bool:
    """Dispatch 뒤 새 Hwp.exe가 생겼으면 우리가 띄운 인스턴스. 확인 못 하면 아니라고 본다."""
    if before is None or after is None:
        return False
    return bool(after - before)


def _fill_fields(hwp: Any, fields: dict[str, str]) -> list[str]:
    empty_fields: list[str] = []
    for field_name, raw_value in fields.items():
        value = _format_hwp_value(raw_value)
        if not value.strip():
            empty_fields.append(field_name)

        replaced = False
        try:
            hwp.PutFieldText(field_name, value)
            replaced = True
        except Exception:
            logger.debug("PutFieldText 실패, AllReplace 시도: %s", field_name)

        if not replaced:
            try:
                hwp.HAction.GetDefault("AllReplace", hwp.HParameterSet.HFindReplace.HSet)
                opts = hwp.HParameterSet.HFindReplace
                opts.FindString = f"{{{{{field_name}}}}}"
                opts.ReplaceString = value
                opts.IgnoreMessage = 1
                hwp.HAction.Execute("AllReplace", opts.HSet)
            except Exception as exc:
                logger.warning("필드 치환 실패 (%s): %s", field_name, exc)
    return empty_fields


def _locked_message(output_path: Path) -> str:
    return (
        f"같은 이름의 주보 파일이 다른 프로그램(한글 등)에서 열려 있어 덮어쓸 수 없습니다. "
        f"파일을 닫고 다시 시도하세요: {output_path}"
    )


def _check_output_writable(output_path: Path) -> None:
    """한글을 띄우기 전에 출력 파일이 잠겨 있는지 확인한다."""
    if not output_path.exists():
        return
    try:
        with output_path.open("r+b"):
            pass
    except PermissionError as exc:
        raise RuntimeError(_locked_message(output_path)) from exc


def _remove_old_output(output_path: Path) -> None:
    if not output_path.exists():
        return
    try:
        output_path.unlink()
    except PermissionError as exc:
        raise RuntimeError(_locked_message(output_path)) from exc


def _generate_bulletin_hwp(
    template_path: Path,
    output_path: Path,
    fields: dict[str, str],
) -> list[str]:
    _check_output_writable(output_path)
    hwp = None
    document = None
    own_instance = False
    try:
        before = list_process_ids(HWP_IMAGE)
        hwp = _get_hwp()
        own_instance = _is_own_instance(before, list_process_ids(HWP_IMAGE))

        if own_instance:
            try:
                hwp.XHwpWindows.Item(0).Visible = False
            except Exception:
                pass
        else:
            # 사용자 한글에 붙었을 수 있음 — 창은 그대로 두고 새 문서 탭에 템플릿을 연다
            try:
                document = hwp.XHwpDocuments.Add(True)
            except Exception as exc:
                raise RuntimeError(
                    "실행 중인 한글에 새 문서를 만들지 못했습니다. "
                    "열려 있는 한글 문서를 저장한 뒤 한글을 닫고 다시 시도하세요."
                ) from exc

        if not hwp.Open(str(template_path)):
            raise RuntimeError(f"한글 템플릿을 열 수 없습니다: {template_path}")

        empty_fields = _fill_fields(hwp, fields)

        output_path.parent.mkdir(parents=True, exist_ok=True)
        _remove_old_output(output_path)
        hwp.SaveAs(str(output_path.resolve()), "HWPX")
        if not output_path.is_file():
            raise RuntimeError(f"주보 파일 저장에 실패했습니다: {output_path}")
        return empty_fields
    finally:
        if hwp is not None:
            if own_instance:
                try:
                    hwp.Clear(1)
                    hwp.Quit()
                except Exception:
                    pass
            elif document is not None:
                # 우리가 만든 문서만 저장하지 않고 닫는다 — 사용자 문서와 한글 창은 건드리지 않음
                try:
                    document.Close(False)
                except Exception:
                    logger.warning("주보 문서 닫기 실패 — 한글에 문서 탭이 남았을 수 있습니다", exc_info=True)
        hwp = document = None


def generate_bulletin_hwp(
    template_path: Path,
    output_path: Path,
    fields: dict[str, str],
) -> list[str]:
    """
    hwpx 템플릿에 메일머지 필드를 치환해 저장한다.
    빈 필드명 목록을 반환한다. 스레드 풀에서 불러도 된다 (COM 초기화 포함).
    """
    with HWP_LOCK:
        return com_call(_generate_bulletin_hwp, template_path, output_path, fields)


# ──────────────────────────────────────────────────────────────
# jubo 엔진 (기본) — SKILL §7: ■ 새백성교회보/YYYY/YYYYMMDD-<호수>.hwpx
# ──────────────────────────────────────────────────────────────

VARIANT_RE = re.compile(r"-v(\d+)$")


class BulletinPathError(ValueError):
    """F_날짜·F_호수로 완성본 경로를 만들 수 없음."""


@dataclass
class JuboBuildResult:
    output: Path
    template: Path
    unresolved: list[str] = field(default_factory=list)
    empty_fields: list[str] = field(default_factory=list)
    image_inserted: bool = False
    image_note: str = ""
    backup: Path | None = None


def issue_output_path(issues_root: Path, values: dict[str, str]) -> Path:
    """완성본 경로 `<루트>/YYYY/YYYYMMDD-<호수>.hwpx`."""
    from app.engines.bulletin_intake import parse_korean_date

    date_text = (values.get("F_날짜") or "").strip()
    sunday = parse_korean_date(date_text)
    if sunday is None:
        raise BulletinPathError(
            f"F_날짜 '{date_text}'를 날짜로 읽지 못했습니다. 'YYYY년 M월 D일' 형식으로 입력해 주세요. "
            f"(예: 2026년 11월 15일)"
        )
    issue_no = (values.get("F_호수") or "").strip()
    if not re.fullmatch(r"[0-9]+", issue_no):
        raise BulletinPathError(f"F_호수는 숫자만 넣어 주세요 (현재: '{issue_no}'). 예: 1305")
    return issues_root / f"{sunday.year:04d}" / f"{sunday:%Y%m%d}-{int(issue_no)}.hwpx"


def next_free_variant(path: Path) -> Path:
    """`20261115-1305.hwpx`가 있으면 `20261115-1305-v2.hwpx`, 그것도 있으면 -v3 …"""
    base = VARIANT_RE.sub("", path.stem)
    n = 2
    while True:
        candidate = path.with_name(f"{base}-v{n}{path.suffix}")
        if not candidate.exists():
            return candidate
        n += 1


def birthday_template_for(template: Path) -> Path:
    """생일 주보 템플릿 (SKILL §7: `..._메일머지_생일.hwpx`)."""
    return template.with_name(f"{template.stem}_생일{template.suffix}")


def empty_template_fields(values: dict[str, str], birthday: bool) -> list[str]:
    from app.engines.jubo import fields as F

    normalized = F.normalize(values)
    return [
        spec.name
        for spec in F.FIELDS
        if (spec.in_template or (birthday and spec.birthday_only))
        and not normalized.get(spec.name)
    ]


def _backup_existing(path: Path, backup_dir: Path) -> Path:
    backup_dir.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    dest = backup_dir / f"{path.stem}_{stamp}{path.suffix}"
    # 같은 초에 두 번 덮어써도 앞선 백업(한글에서 고친 원본일 수 있음)을 지우지 않는다
    n = 2
    while dest.exists():
        dest = backup_dir / f"{path.stem}_{stamp}_{n}{path.suffix}"
        n += 1
    shutil.copy2(path, dest)
    return dest


def _build_bulletin_jubo(
    template_path: Path,
    output_path: Path,
    values: dict[str, str],
    image_path: Path | None,
    overwrite: bool,
    backup_dir: Path | None,
) -> JuboBuildResult:
    from app.engines.jubo.hwpx_merge import merge

    if output_path.exists() and not overwrite:
        # 사용자가 한글에서 손본 완성본일 수 있다 — 기본은 덮어쓰지 않음
        raise FileExistsError(f"이미 같은 이름의 주보가 있습니다: {output_path}")
    if output_path.exists():
        _check_output_writable(output_path)

    output_path.parent.mkdir(parents=True, exist_ok=True)
    # 같은 폴더 임시 파일에 쓴 뒤 교체 — 중간에 실패해도 기존 완성본이 깨지지 않음
    fd, tmp_name = tempfile.mkstemp(prefix="~$", suffix=".hwpx.tmp", dir=output_path.parent)
    os.close(fd)
    tmp_path = Path(tmp_name)
    backup: Path | None = None
    try:
        report = merge(template_path, tmp_path, values, image_path=image_path)
        if output_path.exists():
            backup = _backup_existing(output_path, backup_dir or output_path.parent / "backup")
        try:
            os.replace(tmp_path, output_path)
        except PermissionError as exc:
            raise RuntimeError(_locked_message(output_path)) from exc
    finally:
        tmp_path.unlink(missing_ok=True)

    birthday = bool((values.get("F_생일자") or "").strip())
    return JuboBuildResult(
        output=output_path,
        template=template_path,
        unresolved=sorted(set(report.unresolved)),
        empty_fields=empty_template_fields(values, birthday),
        image_inserted=report.image_inserted,
        image_note=report.image_note,
        backup=backup,
    )


def build_bulletin_jubo(
    template_path: Path,
    output_path: Path,
    values: dict[str, str],
    image_path: Path | None = None,
    *,
    overwrite: bool = False,
    backup_dir: Path | None = None,
) -> JuboBuildResult:
    """jubo 라이브러리로 주보 완성본을 만든다. 한글이 필요 없다.
    overwrite=False(기본)면 같은 이름 파일이 있을 때 FileExistsError.
    overwrite=True면 기존 파일을 backup_dir에 복사한 뒤 바꾼다."""
    with HWP_LOCK:
        return _build_bulletin_jubo(
            template_path, output_path, values, image_path, overwrite, backup_dir
        )
