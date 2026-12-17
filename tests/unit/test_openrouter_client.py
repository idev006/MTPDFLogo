import json
import socket
import threading
import time
from collections.abc import Iterator
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest
from mtpdflogo.infrastructure import openrouter_client
from mtpdflogo.infrastructure.openrouter_client import OpenRouterClient, OpenRouterError

KEY = "test-key"


class FakeServer:
    def __init__(self) -> None:
        self.status = 200
        self.body: object = {}
        self.headers: dict[str, str] = {}
        self.requests: list[tuple[str, dict[str, str], object]] = []
        owner = self

        class Handler(BaseHTTPRequestHandler):
            def _answer(self) -> None:
                raw = self.rfile.read(int(self.headers.get("Content-Length") or 0))
                owner.requests.append(
                    (self.path, dict(self.headers), json.loads(raw) if raw else None)
                )
                body = owner.body
                data = body if isinstance(body, bytes) else json.dumps(body).encode()
                self.send_response(owner.status)
                for name, value in owner.headers.items():
                    self.send_header(name, value)
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

            do_GET = do_POST = _answer  # noqa: N815

            def log_message(self, *_args: object) -> None:
                pass

        self.http = HTTPServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self.http.server_port}"


@pytest.fixture
def server() -> Iterator[FakeServer]:
    fake = FakeServer()
    thread = threading.Thread(target=fake.http.serve_forever, daemon=True)
    thread.start()
    yield fake
    fake.http.shutdown()
    fake.http.server_close()


def _ask(server: FakeServer) -> dict:
    return OpenRouterClient(KEY, base_url=server.url, timeout=5).complete_json(
        model="maker/model", system="s", user="หน้าสุดท้าย", schema_name="n", schema={}
    )


def _model(name: str, title: str, prompt: str, completion: str, **changes: object) -> dict:
    return {
        "id": name,
        "name": title,
        "pricing": {"prompt": prompt, "completion": completion},
        "architecture": {"input_modalities": ["text"], "output_modalities": ["text"]},
        "expiration_date": None,
    } | changes


def test_only_current_text_models_are_listed(server: FakeServer) -> None:
    image = {"input_modalities": ["text"], "output_modalities": ["image"]}
    audio = {"input_modalities": ["audio"], "output_modalities": ["text"]}
    server.body = {
        "data": [
            _model("a/image", "A", "0", "0", architecture=image),
            _model("b/audio", "B", "0", "0", architecture=audio),
            _model("c/gone", "C", "0", "0", expiration_date="2020-01-01"),
            _model("d/leaving", "D", "0", "0", expiration_date="2999-12-31"),
        ]
    }
    (model,) = OpenRouterClient(base_url=server.url).list_models()
    assert model.id == "d/leaving"
    assert model.summary == "ฟรี — เลิกให้บริการ 2999-12-31"


def test_models_are_listed_without_sending_the_key(server: FakeServer) -> None:
    server.body = {
        "data": [
            _model("b/two", "Two", "-1", "-1"),
            _model("a/free", "Free", "0", "0"),
            _model("c/one", "One", "2.5e-6", "1e-5"),
        ]
    }
    models = OpenRouterClient(KEY, base_url=server.url).list_models()
    assert [model.id for model in models] == ["a/free", "c/one", "b/two"]
    assert [model.price_text for model in models] == [
        "ฟรี",
        "$2.5 / $10 ต่อล้าน token (เข้า/ออก)",
        "ไม่ทราบราคา",
    ]
    assert "Authorization" not in server.requests[0][1]


def test_completion_forbids_providers_that_collect_data(server: FakeServer) -> None:
    server.body = {"choices": [{"message": {"content": '{"ok": true}'}, "finish_reason": "stop"}]}
    assert _ask(server) == {"ok": True}
    path, headers, body = server.requests[0]
    assert path == "/chat/completions"
    assert headers["Authorization"] == f"Bearer {KEY}"
    assert body["provider"] == {"require_parameters": True, "data_collection": "deny"}
    assert body["messages"][1]["content"] == "หน้าสุดท้าย"


@pytest.mark.parametrize(
    ("status", "body", "expected"),
    [
        (401, {"error": {"code": 401, "message": "bad"}}, "ถูกยกเลิก ใส่ key ใหม่"),
        (401, {"error": {"code": 401, "message": f"bad {KEY} sk-or-v1-other"}}, "ใส่ key ใหม่"),
        (402, {"error": {"code": 402, "message": "credits"}}, "เติมเครดิต"),
        (404, {"error": {"code": 404, "message": "gone"}}, "เลือกโมเดลใหม่"),
        (429, {"error": {"code": 429, "message": "busy"}}, "รอสักครู่"),
        (500, b"<html>", "ทำคำขอไม่สำเร็จ"),
        (200, {"error": {"code": 502, "message": "down"}}, "โมเดลขัดข้อง"),
        (200, {"choices": [{"error": {"code": 429, "message": "slow"}}]}, "เรียกเกินจำนวน"),
        (200, {"choices": []}, "ไม่ได้ส่งคำตอบ"),
        (200, {}, "ไม่ได้ส่งคำตอบ"),
        (200, {"choices": [{"message": {"content": " "}}]}, "ไม่ได้ส่งคำตอบ"),
        (200, {"choices": [{"message": {"content": "{}"}}]}, "ไม่ได้ส่งคำตอบ"),
        (200, {"choices": ["x"]}, "อ่านไม่ได้"),
        (200, {"choices": [{"message": {"content": "hi"}}]}, "ไม่ตรงรูปแบบ"),
        (200, {"choices": [{"message": {"content": "[1]"}}]}, "ไม่ตรงรูปแบบ"),
        (200, {"choices": [{"message": {"content": None}, "finish_reason": "length"}]}, "ไม่จบ"),
        (200, b"not json", "อ่านไม่ได้"),
    ],
)
def test_failures_become_readable_messages(
    server: FakeServer, status: int, body: object, expected: str
) -> None:
    server.status, server.body = status, body
    with pytest.raises(OpenRouterError, match=expected) as caught:
        _ask(server)
    assert KEY not in str(caught.value) and "sk-or-" not in str(caught.value)
    assert len(server.requests) == 1  # A repeated request could be charged again.


def test_an_empty_key_check_is_not_a_success(server: FakeServer) -> None:
    with pytest.raises(OpenRouterError, match="ไม่ได้ส่งผลตรวจ"):
        OpenRouterClient(KEY, base_url=server.url).check_key()
    server.body = {"data": {"label": "x"}}
    OpenRouterClient(KEY, base_url=server.url).check_key()


def test_a_silent_server_times_out(server: FakeServer, monkeypatch) -> None:
    monkeypatch.setattr(server.http.RequestHandlerClass, "do_GET", lambda _self: time.sleep(1))
    with pytest.raises(OpenRouterError, match="ช้าเกินไป ลองใหม่"):
        OpenRouterClient(KEY, base_url=server.url, timeout=0.2).check_key()


def test_key_is_never_resent_to_a_redirect_target(server: FakeServer) -> None:
    server.status, server.headers = 302, {"Location": f"{server.url}/elsewhere"}
    with pytest.raises(OpenRouterError):
        OpenRouterClient(KEY, base_url=server.url).check_key()
    assert [request[0] for request in server.requests] == ["/key"]


def test_unreachable_server_and_bad_keys() -> None:
    with pytest.raises(OpenRouterError, match="เชื่อมต่อ"):
        OpenRouterClient(KEY, base_url="http://127.0.0.1:1", timeout=5).check_key()
    with pytest.raises(OpenRouterError, match="ยังไม่ได้ใส่"):
        OpenRouterClient().check_key()
    with pytest.raises(OpenRouterError, match="อักขระ"):
        OpenRouterClient("a\nb")


def test_connection_tries_ipv4_before_a_dead_ipv6(monkeypatch) -> None:
    six = (socket.AF_INET6, socket.SOCK_STREAM, 6, "", ("2001:db8::1", 443, 0, 0))
    four = (socket.AF_INET, socket.SOCK_STREAM, 6, "", ("192.0.2.1", 443))
    tried: list[str] = []
    dead = {"192.0.2.1"}

    class Connection:
        timeout: float | None = None

        def settimeout(self, value: float) -> None:
            self.timeout = value

    def connect(address, timeout, source_address=None):
        tried.append(address[0])
        assert timeout <= 10
        if address[0] in dead:
            raise TimeoutError
        return Connection()

    monkeypatch.setattr(socket, "getaddrinfo", lambda *_args, **_kwargs: [six, four])
    monkeypatch.setattr(socket, "create_connection", connect)

    assert openrouter_client._connect(("example.test", 443), 90).timeout == 90
    assert tried == ["192.0.2.1", "2001:db8::1"]  # IPv6 still works where it is the only way.

    dead.clear()
    tried.clear()
    openrouter_client._connect(("example.test", 443), 90)
    assert tried == ["192.0.2.1"]
