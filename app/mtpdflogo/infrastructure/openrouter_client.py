"""Minimal OpenRouter client; it only runs when a caller explicitly asks for it."""

from __future__ import annotations

import http.client
import json
import socket
import urllib.error
import urllib.request
from dataclasses import dataclass
from typing import Any

BASE_URL = "https://openrouter.ai/api/v1"
_MAX_RESPONSE_BYTES = 32 * 1024 * 1024
_MAX_OUTPUT_TOKENS = 8000
_CONNECT_SECONDS = 10.0  # For each address of the server.

_STATUS_MESSAGES = {
    400: "โมเดลนี้ไม่รับคำขอแบบที่โปรแกรมใช้ ลองเลือกโมเดลอื่น",
    401: "API key ไม่ถูกต้องหรือถูกปิดใช้งาน",
    402: "เครดิต OpenRouter ไม่พอ",
    403: "OpenRouter ไม่อนุญาตคำขอนี้ (สิทธิ์หรือวงเงินของ key)",
    404: "ไม่พบโมเดลนี้ หรือไม่มีผู้ให้บริการที่ตรงเงื่อนไขความเป็นส่วนตัว ลองเลือกโมเดลอื่น",
    408: "โมเดลตอบช้าเกินไป ลองใหม่อีกครั้ง",
    429: "มีการใช้งานถี่เกินไป รอสักครู่แล้วลองใหม่",
    502: "โมเดลขัดข้องชั่วคราว ลองใหม่หรือเลือกโมเดลอื่น",
    503: "ไม่มีผู้ให้บริการที่พร้อมสำหรับโมเดลนี้ ลองเลือกโมเดลอื่น",
    504: "โมเดลตอบช้าเกินไป ลองใหม่อีกครั้ง",
}


class OpenRouterError(RuntimeError):
    """A failure whose text can be shown to the user as is."""


@dataclass(frozen=True, slots=True)
class ModelInfo:
    id: str
    name: str
    input_price: float | None
    output_price: float | None

    @property
    def price_text(self) -> str:
        if self.input_price is None or self.output_price is None:
            return "ไม่ทราบราคา"
        if self.input_price == 0 and self.output_price == 0:
            return "ฟรี"
        return f"${self.input_price:g} / ${self.output_price:g} ต่อล้าน token (เข้า/ออก)"


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    """urllib would repeat the Authorization header to the redirect target."""

    def redirect_request(self, *_args: Any, **_kwargs: Any) -> None:
        return None


def _connect(
    address: tuple[str, int], timeout: float, source_address: Any = None
) -> socket.socket:
    """Connect over IPv4 first.

    Windows waits 21 seconds for each IPv6 address when the network only pretends to have IPv6.
    """
    host, port = address
    found = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
    found.sort(key=lambda entry: entry[0] != socket.AF_INET)
    failure: OSError = OSError(f"ไม่พบที่อยู่ของ {host}")
    for *_, target in found:
        try:
            connection = socket.create_connection(
                target[:2], min(timeout, _CONNECT_SECONDS), source_address
            )
        except OSError as error:
            failure = error
            continue
        connection.settimeout(timeout)
        return connection
    raise failure


class _QuickHTTPSConnection(http.client.HTTPSConnection):
    def __init__(self, *args: Any, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        self._create_connection = _connect


class _QuickHTTPSHandler(urllib.request.HTTPSHandler):
    def https_open(self, req: urllib.request.Request) -> http.client.HTTPResponse:
        return self.do_open(_QuickHTTPSConnection, req, context=self._context)


class OpenRouterClient:
    def __init__(self, api_key: str = "", *, base_url: str = BASE_URL, timeout: float = 90) -> None:
        self._api_key = api_key.strip()
        if any(not 33 <= ord(character) <= 126 for character in self._api_key):
            raise OpenRouterError("API key มีช่องว่างหรืออักขระที่ไม่ถูกต้อง")
        self._base_url = base_url.rstrip("/")
        self._timeout = timeout
        self._opener = urllib.request.build_opener(_NoRedirect, _QuickHTTPSHandler)

    def list_models(self) -> list[ModelInfo]:
        """Return text models able to answer in a fixed structure. Sends no API key."""
        data = self._request(
            "/models?supported_parameters=structured_outputs&endpoints=/api/v1/chat/completions",
            auth=False,
        )
        models = []
        for item in data.get("data") or []:
            if isinstance(item, dict) and item.get("id"):
                pricing = item.get("pricing") or {}
                models.append(
                    ModelInfo(
                        id=str(item["id"]),
                        name=str(item.get("name") or item["id"]),
                        input_price=_per_million(pricing.get("prompt")),
                        output_price=_per_million(pricing.get("completion")),
                    )
                )
        if not models:
            raise OpenRouterError("OpenRouter ไม่ได้ส่งรายชื่อโมเดลกลับมา")
        return sorted(models, key=lambda model: model.name.casefold())

    def check_key(self) -> None:
        self._request("/key")

    def complete_json(
        self,
        *,
        model: str,
        system: str,
        user: str,
        schema_name: str,
        schema: dict[str, Any],
    ) -> dict[str, Any]:
        """Ask one question and return the JSON object the model answered with."""
        response = self._request(
            "/chat/completions",
            {
                "model": model,
                "messages": [
                    {"role": "system", "content": system},
                    {"role": "user", "content": user},
                ],
                "response_format": {
                    "type": "json_schema",
                    "json_schema": {"name": schema_name, "strict": True, "schema": schema},
                },
                # Never route to providers that keep or train on what the user typed.
                "provider": {"require_parameters": True, "data_collection": "deny"},
                "max_tokens": _MAX_OUTPUT_TOKENS,
                "stream": False,
            },
        )
        try:
            choice = response["choices"][0]
            content = choice["message"]["content"]
        except (KeyError, IndexError, TypeError) as error:
            raise OpenRouterError("โมเดลตอบกลับมาในรูปแบบที่อ่านไม่ได้") from error
        if choice.get("finish_reason") == "length":
            raise OpenRouterError("โมเดลตอบไม่จบ ลองเลือกโมเดลอื่น")
        try:
            answer = json.loads(content)
        except (TypeError, ValueError) as error:
            raise OpenRouterError("โมเดลตอบไม่ตรงรูปแบบ ลองใหม่หรือเลือกโมเดลอื่น") from error
        if not isinstance(answer, dict):
            raise OpenRouterError("โมเดลตอบไม่ตรงรูปแบบ ลองใหม่หรือเลือกโมเดลอื่น")
        return answer

    def _request(
        self, path: str, payload: dict[str, Any] | None = None, *, auth: bool = True
    ) -> dict[str, Any]:
        headers = {"Accept": "application/json", "User-Agent": "pdf-overlay-client"}
        if auth:
            if not self._api_key:
                raise OpenRouterError("ยังไม่ได้ใส่ API key")
            headers["Authorization"] = f"Bearer {self._api_key}"
        body = None
        if payload is not None:
            body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
            headers["Content-Type"] = "application/json"
        request = urllib.request.Request(self._base_url + path, data=body, headers=headers)
        try:
            with self._opener.open(request, timeout=self._timeout) as response:
                data = _decode(response.read(_MAX_RESPONSE_BYTES))
        except urllib.error.HTTPError as error:
            try:
                detail = _decode(error.read(_MAX_RESPONSE_BYTES)).get("error")
            except (OSError, http.client.HTTPException, OpenRouterError):
                detail = None
            raise _api_error(error.code, detail) from error
        except TimeoutError as error:
            raise OpenRouterError(_STATUS_MESSAGES[408]) from error
        except (OSError, http.client.HTTPException) as error:
            raise OpenRouterError(
                f"เชื่อมต่อ OpenRouter ไม่ได้ ตรวจอินเทอร์เน็ตแล้วลองใหม่ ({error})"
            ) from error
        # Failures after a provider accepted the request arrive with HTTP 200.
        choices = data.get("choices")
        first = choices[0] if isinstance(choices, list) and choices else None
        detail = data.get("error") or (first.get("error") if isinstance(first, dict) else None)
        if detail:
            code = detail.get("code") if isinstance(detail, dict) else None
            raise _api_error(code, detail)
        return data


def _decode(raw: bytes) -> dict[str, Any]:
    try:
        data = json.loads(raw)
    except ValueError as error:
        raise OpenRouterError("OpenRouter ตอบกลับมาในรูปแบบที่อ่านไม่ได้") from error
    if not isinstance(data, dict):
        raise OpenRouterError("OpenRouter ตอบกลับมาในรูปแบบที่อ่านไม่ได้")
    return data


def _api_error(code: Any, detail: Any) -> OpenRouterError:
    message = _STATUS_MESSAGES.get(code) if isinstance(code, int) else None
    message = message or "OpenRouter ทำคำขอไม่สำเร็จ"
    original = str(detail.get("message") or "") if isinstance(detail, dict) else ""
    suffix = f"\n\nรายละเอียด ({code}): {original[:300]}" if original else f" ({code})"
    return OpenRouterError(message + suffix)


def _per_million(value: Any) -> float | None:
    try:
        price = float(value)
    except (TypeError, ValueError):
        return None
    # Router entries report a negative price because the real one varies.
    return round(price * 1_000_000, 4) if price >= 0 else None
