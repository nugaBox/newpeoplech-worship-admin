"""홈페이지 공동체 앨범(PHOTO) 외부 게시글 API 클라이언트.

규격: web-app-newpeoplech/docs/api/bb-board-reg.md
"""

from __future__ import annotations

import json
import threading
import time
import unicodedata
import urllib.error
import urllib.parse
import urllib.request
import uuid
from dataclasses import dataclass
from pathlib import PurePath
from typing import Any

BOARD_ID = "PHOTO"
PAGE_ID = "www37"
MAX_FILE_COUNT = 80
MAX_FILE_BYTES = 20 * 1024 * 1024
MAX_REQUEST_BYTES = 120 * 1024 * 1024

_MIN_CALL_INTERVAL_SECONDS = 2.1  # 키별 분당 30회 한도
_RATE_LIMIT_WAIT_SECONDS = 60
_TIMEOUT_SECONDS = 300

_call_lock = threading.Lock()
_last_call_at = 0.0


class AlbumApiError(Exception):
    def __init__(
        self,
        message: str,
        status: int | None = None,
        code: str | None = None,
        existing_seq: str | None = None,
    ) -> None:
        super().__init__(message)
        self.status = status
        self.code = code
        self.existing_seq = existing_seq


@dataclass(frozen=True)
class ExistingPost:
    seq: str
    public_url: str


@dataclass(frozen=True)
class UploadImage:
    name: str
    data: bytes


def _describe_error(status: int, payload: dict[str, Any]) -> str:
    server_message = str(payload.get("message") or "").strip()
    field_errors = payload.get("fieldErrors")
    if field_errors:
        server_message = f"{server_message} {json.dumps(field_errors, ensure_ascii=False)}".strip()
    hints = {
        401: "API 키가 맞지 않거나 중지·만료되었습니다. SIIRU_API_KEY를 확인해 주세요.",
        403: "이 PC의 IP 또는 PHOTO 게시판이 API 키에 허용되어 있지 않습니다.",
        413: "업로드 용량이 서버 한도를 넘었습니다. 선택한 사진 수를 줄여 주세요.",
        429: "호출 한도를 넘었습니다. 잠시 후 다시 시도해 주세요.",
    }
    hint = hints.get(status)
    if not hint:
        return f"홈페이지 API 오류 {status}: {server_message or '응답 내용 없음'}"
    return f"{hint} ({server_message})" if server_message else hint


class AlbumApi:
    def __init__(self, base_url: str, api_key: str) -> None:
        if not api_key:
            raise AlbumApiError(
                "홈페이지 API 키가 없습니다. 환경변수 또는 .env에 SIIRU_API_KEY를 설정해 주세요."
            )
        self._base_url = base_url.rstrip("/")
        self._api_key = api_key

    def public_url(self, seq: str) -> str:
        query = urllib.parse.urlencode({"pageId": PAGE_ID, "boardId": BOARD_ID, "seq": seq})
        return f"{self._base_url}/boardView.do?{query}"

    def _send_once(self, request: urllib.request.Request) -> tuple[int, dict[str, Any]]:
        global _last_call_at
        with _call_lock:
            wait = _last_call_at + _MIN_CALL_INTERVAL_SECONDS - time.monotonic()
            if wait > 0:
                time.sleep(wait)
            _last_call_at = time.monotonic()
        try:
            with urllib.request.urlopen(request, timeout=_TIMEOUT_SECONDS) as response:
                status, body = response.status, response.read()
        except urllib.error.HTTPError as exc:
            status, body = exc.code, exc.read()
        except OSError as exc:
            raise AlbumApiError(f"홈페이지에 연결하지 못했습니다: {exc}") from exc
        try:
            return status, json.loads(body.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError):
            preview = body[:200].decode("utf-8", "replace")
            return status, {"error": "Y", "message": preview}

    def _call(self, request: urllib.request.Request) -> tuple[int, dict[str, Any]]:
        status, payload = self._send_once(request)
        if status == 429:
            time.sleep(_RATE_LIMIT_WAIT_SECONDS)
            status, payload = self._send_once(request)
        return status, payload

    def find_existing(self, title: str, event_date: str) -> ExistingPost | None:
        query = urllib.parse.urlencode({"boardId": BOARD_ID, "boardSj": title, "etc1": event_date})
        request = urllib.request.Request(
            f"{self._base_url}/api/bb/boardExists.do?{query}",
            headers={"X-SIIRU-API-KEY": self._api_key},
        )
        status, payload = self._call(request)
        if status != 200 or payload.get("error") != "N":
            raise AlbumApiError(_describe_error(status, payload), status, payload.get("code"))
        data = payload.get("data") or {}
        posts = data.get("list") or []
        if not data.get("exists") or not posts:
            return None
        seq = str(posts[0].get("seq"))
        return ExistingPost(seq, self.public_url(seq))

    def register(self, title: str, event_date: str, images: list[UploadImage]) -> ExistingPost:
        """게시글을 등록한다. 첫 번째 사진이 목록 썸네일이 된다. PHOTO는 분류를 쓰지 않는다."""
        fields = [("boardId", BOARD_ID), ("boardSj", title), ("etc1", event_date)]
        fields += [("insrtAt", "Y")] * len(images)
        fields += [("thumbAt", "Y" if index == 0 else "N") for index in range(len(images))]
        body, content_type = _build_multipart(fields, images)
        # bytes 본문이라 Content-Length가 붙는다(서버는 chunked 전송을 411로 거부).
        request = urllib.request.Request(
            f"{self._base_url}/api/bb/boardReg.do",
            data=body,
            method="POST",
            headers={"X-SIIRU-API-KEY": self._api_key, "Content-Type": content_type},
        )
        status, payload = self._call(request)
        if status == 200 and payload.get("error") == "N":
            data = payload.get("data") or {}
            seq = str(data.get("seq"))
            return ExistingPost(seq, str(data.get("publicUrl") or self.public_url(seq)))
        existing = (payload.get("fieldErrors") or {}).get("seq") if status == 409 else None
        raise AlbumApiError(
            _describe_error(status, payload),
            status,
            payload.get("code"),
            str(existing) if existing else None,
        )


def _build_multipart(
    fields: list[tuple[str, str]], images: list[UploadImage]
) -> tuple[bytes, str]:
    boundary = f"----npcAlbum{uuid.uuid4().hex}"

    def escape(value: str) -> str:
        return value.replace('"', "%22").replace("\r", " ").replace("\n", " ")

    parts: list[bytes] = []
    for name, value in fields:
        parts.append(
            f'--{boundary}\r\nContent-Disposition: form-data; name="{name}"\r\n\r\n{value}\r\n'.encode()
        )
    for image in images:
        file_name = f"{PurePath(unicodedata.normalize('NFC', image.name)).stem}.jpg"
        parts.append(
            (
                f'--{boundary}\r\nContent-Disposition: form-data; name="files"; '
                f'filename="{escape(file_name)}"\r\nContent-Type: image/jpeg\r\n\r\n'
            ).encode()
        )
        parts.append(image.data)
        parts.append(b"\r\n")
    parts.append(f"--{boundary}--\r\n".encode())
    return b"".join(parts), f"multipart/form-data; boundary={boundary}"
