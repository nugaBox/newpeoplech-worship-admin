"""한글(HWP) COM 제어 — 주보 메일머지 생성.

한글 COM(HWPFrame.HwpObject)이 새 Hwp.exe를 띄우는지, 사용자가 연 한글에 붙는지는
설치 환경에 따라 다를 수 있다. Dispatch 전후 Hwp.exe PID를 비교해서 새로 생긴 프로세스면
우리 인스턴스로 보고 끝에 Quit하고, 그렇지 않으면 사용자 한글로 보고 우리가 연 문서만 닫는다.
"""

from __future__ import annotations

import logging
import threading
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


def _remove_old_output(output_path: Path) -> None:
    if not output_path.exists():
        return
    try:
        output_path.unlink()
    except PermissionError as exc:
        raise RuntimeError(
            f"같은 이름의 주보 파일이 다른 프로그램(한글 등)에서 열려 있어 덮어쓸 수 없습니다. "
            f"파일을 닫고 다시 시도하세요: {output_path}"
        ) from exc


def _generate_bulletin_hwp(
    template_path: Path,
    output_path: Path,
    fields: dict[str, str],
) -> list[str]:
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
