"""The OpenAI-compatible digitizer against a small local server that plays the API."""

import base64
import json
import socket
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import msgspec
import pytest

from thzlab_core.adapters.openai_digitizer import OpenAIDigitizer
from thzlab_core.application.errors import DigitizeError
from thzlab_core.domain.digitized import (
    DigitizeContext,
    Digitized,
    DigitizedEntry,
    DoubtNote,
)

ANSWER = Digitized(
    entries=[
        DigitizedEntry(
            title="IV",
            date="2026-12-08",
            tags=["sis"],
            summary="s",
            markdown="| Vb, mV |\n|---|\n| ⟦?2,8⟧ |\n",
            doubts=[DoubtNote(text="2,8", reason="смазано")],
        )
    ]
)


class FakeAPI:
    """Answers `chat/completions` as told; keeps what it was sent."""

    def __init__(self):
        self.requests: list[dict] = []
        self.headers: list[dict] = []
        self.replies: list[tuple[int, object]] = []
        api = self

        class Handler(BaseHTTPRequestHandler):
            def do_POST(self):
                length = int(self.headers["Content-Length"])
                api.requests.append(json.loads(self.rfile.read(length)))
                api.headers.append(dict(self.headers))
                status, body = api.replies.pop(0)
                data = (
                    body.encode()
                    if isinstance(body, str)
                    else json.dumps(body).encode()
                )
                self.send_response(status)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

            def log_message(self, *args):
                pass

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self.server.server_address[1]}/v1"
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()

    def close(self):
        self.server.shutdown()
        self.server.server_close()


@pytest.fixture
def api():
    fake = FakeAPI()
    yield fake
    fake.close()


def reply(content: str, model: str = "vision-1") -> dict:
    return {
        "model": model,
        "choices": [{"message": {"role": "assistant", "content": content}}],
        "usage": {"prompt_tokens": 1200, "completion_tokens": 300},
    }


CONTEXT = DigitizeContext(
    instructions="Vb — напряжение смещения",
    tags=("sis", "iv"),
    hint="две колонки",
)


def test_pages_go_as_images_and_the_answer_is_held_to_the_schema(api):
    api.replies.append((200, reply(msgspec.json.encode(ANSWER).decode())))
    digitizer = OpenAIDigitizer(api.url, "vision-1", "sk-test")
    result = digitizer.digitize([b"page-one", b"page-two"], CONTEXT)

    assert result.answer == ANSWER
    assert (result.model, result.server) == ("vision-1", api.url.split("/")[2])
    assert (result.tokens_in, result.tokens_out) == (1200, 300)
    assert result.raw == msgspec.json.encode(ANSWER).decode()
    assert "[photo 2: JPEG" in result.prompt and "sk-test" not in result.prompt
    (sent,) = api.requests
    assert api.headers[0]["Authorization"] == "Bearer sk-test"
    assert sent["response_format"]["type"] == "json_schema"
    assert sent["response_format"]["json_schema"]["strict"] is True
    system, user = sent["messages"]
    assert (
        "⟦?text⟧" in system["content"]
        and "Vb — напряжение смещения" in system["content"]
    )
    text, *photos = user["content"]
    assert (
        "sis, iv" in text["text"]
        and "only among" in text["text"]
        and "две колонки" in text["text"]
    )
    assert [part["text"] for part in photos[0::2]] == ["Photo 1:", "Photo 2:"]
    urls = [image["image_url"]["url"] for image in photos[1::2]]
    assert urls == [
        "data:image/jpeg;base64," + base64.b64encode(page).decode()
        for page in (b"page-one", b"page-two")
    ]


def test_a_server_without_schemas_gets_json_object_from_then_on(api):
    refusal = {"error": {"message": "response_format json_schema is not supported"}}
    api.replies += [
        (400, refusal),
        (200, reply("```json\n" + msgspec.json.encode(ANSWER).decode() + "\n```")),
        (200, reply(msgspec.json.encode(ANSWER).decode())),
    ]
    digitizer = OpenAIDigitizer(api.url, "local", None)
    assert digitizer.digitize([b"p"], DigitizeContext()).answer == ANSWER
    assert digitizer.digitize([b"p"], DigitizeContext()).answer == ANSWER
    formats = [r["response_format"]["type"] for r in api.requests]
    assert formats == ["json_schema", "json_object", "json_object"]
    assert "JSON schema" in api.requests[1]["messages"][0]["content"]
    assert "Authorization" not in api.headers[0]


@pytest.mark.parametrize(
    "status, body, says",
    [
        (
            401,
            {"error": {"message": "Incorrect API key"}},
            "refused the key (401): Incorrect API key",
        ),
        (500, "upstream exploded", "answered 500: upstream exploded"),
        (200, reply("I cannot read this"), "not the expected JSON"),
        (200, {"choices": [{"message": {"refusal": "no"}}]}, "the model refused: no"),
        (200, {"choices": []}, "has no message"),
    ],
)
def test_failures_say_what_failed(api, status, body, says):
    api.replies.append((status, body))
    with pytest.raises(
        DigitizeError, match=says.replace("(", r"\(").replace(")", r"\)")
    ):
        OpenAIDigitizer(api.url, "vision-1", "k").digitize([b"p"], DigitizeContext())


def test_an_answer_that_is_not_json_is_kept_with_the_error(api):
    api.replies.append((200, reply("I cannot read this")))
    with pytest.raises(DigitizeError) as caught:
        OpenAIDigitizer(api.url, "vision-1", "k").digitize([b"p"], DigitizeContext())
    assert caught.value.raw == "I cannot read this"
    assert "[photo 1: JPEG" in caught.value.prompt


def test_an_unreachable_server_is_named():
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        port = probe.getsockname()[1]
    with pytest.raises(DigitizeError, match="cannot reach"):
        OpenAIDigitizer(f"http://127.0.0.1:{port}/v1", "m", None).digitize(
            [b"p"], DigitizeContext()
        )


def test_check_asks_with_a_picture(api):
    api.replies.append((200, reply("Orange")))
    assert OpenAIDigitizer(api.url, "vision-1", "k").check() == "Orange"
    content = api.requests[0]["messages"][0]["content"]
    assert content[1]["image_url"]["url"].startswith("data:image/png;base64,")
