import json
import threading
from collections.abc import Iterator
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest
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


def test_models_are_listed_without_sending_the_key(server: FakeServer) -> None:
    server.body = {
        "data": [
            {"id": "b/two", "name": "Two", "pricing": {"prompt": "-1", "completion": "-1"}},
            {"id": "a/free", "name": "Free", "pricing": {"prompt": "0", "completion": "0"}},
            {"id": "c/one", "name": "One", "pricing": {"prompt": "2.5e-6", "completion": "1e-5"}},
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
        (401, {"error": {"code": 401, "message": "bad"}}, "API key ไม่ถูกต้อง"),
        (402, {"error": {"code": 402, "message": "credits"}}, "เครดิต"),
        (500, b"<html>", "ทำคำขอไม่สำเร็จ"),
        (200, {"error": {"code": 502, "message": "down"}}, "โมเดลขัดข้อง"),
        (200, {"choices": [{"error": {"code": 429, "message": "slow"}}]}, "ถี่เกินไป"),
        (200, {"choices": []}, "อ่านไม่ได้"),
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
    assert KEY not in str(caught.value)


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
