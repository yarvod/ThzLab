"""Codex as the model against a fake ACP agent (fake_acp.py): no Codex, npm or network."""

import base64
import json
import sys
from pathlib import Path

import msgspec
import pytest

from thzlab_core.adapters.codex_digitizer import (
    NOT_SIGNED_IN,
    CodexDigitizer,
    command_line,
)
from thzlab_core.application.errors import DigitizeError
from thzlab_core.domain.digitized import DigitizeContext, Digitized, DigitizedEntry

FAKE = Path(__file__).with_name("fake_acp.py")
ANSWER = Digitized(
    entries=[
        DigitizedEntry(
            title="IV",
            date="2026-12-08",
            tags=[],
            summary="s",
            markdown="## IV\n",
            doubts=[],
        )
    ]
)
TEXT = msgspec.json.encode(ANSWER).decode()
PAGES = [b"\xff\xd8 page one", b"\xff\xd8 page two"]


def fake(tmp_path, **config) -> tuple[str, Path]:
    """The fake adapter's command line (quoted as a person would) and its log."""
    log = tmp_path / "acp.jsonl"
    file = tmp_path / "acp.json"
    file.write_text(json.dumps({"log": str(log), **config}), encoding="utf-8")
    return " ".join(f'"{part}"' for part in (sys.executable, FAKE, file)), log


def requests(log: Path) -> list[dict]:
    return [json.loads(line) for line in log.read_text(encoding="utf-8").splitlines()]


def test_codex_reads_the_pages_in_a_read_only_session(tmp_path):
    command, log = fake(tmp_path, answer=TEXT)

    result = CodexDigitizer(command).digitize(PAGES, DigitizeContext(hint="IV при 4 K"))

    assert result.answer == ANSWER
    assert result.raw == TEXT
    assert result.model == "gpt-a"  # Codex's own when none is asked for
    assert result.server == "@agentclientprotocol/codex-acp 2.7.0"
    assert (result.tokens_in, result.tokens_out) == (100, 50)
    assert "[photo 2: JPEG" in result.prompt
    sent = requests(log)
    assert [r["method"] for r in sent] == [
        "initialize",
        "session/new",
        "session/set_config_option",
        "session/prompt",
    ]
    assert sent[2]["params"]["configId"] == "mode"
    assert sent[2]["params"]["value"] == "read-only"
    words, *photos = sent[3]["params"]["prompt"]
    assert "JSON schema" in words["text"]
    assert "A hint from the person: IV при 4 K" in words["text"]
    assert [p["text"] for p in photos[0::2]] == ["Photo 1:", "Photo 2:"]
    images = photos[1::2]
    assert [i["mimeType"] for i in images] == ["image/jpeg", "image/jpeg"]
    assert [base64.b64decode(i["data"]) for i in images] == PAGES


def test_the_model_asked_for_or_what_codex_offers(tmp_path):
    command, log = fake(tmp_path, answer=TEXT)
    result = CodexDigitizer(command, model="gpt-b").digitize(PAGES, DigitizeContext())
    assert result.model == "gpt-b"
    chosen = [r["params"] for r in requests(log) if r["method"].endswith("option")]
    assert {(c["configId"], c["value"]) for c in chosen} == {
        ("mode", "read-only"),
        ("model", "gpt-b"),
    }

    with pytest.raises(
        DigitizeError, match="no model 'gpt-z'; it offers: gpt-a, gpt-b"
    ):
        CodexDigitizer(command, model="gpt-z").digitize(PAGES, DigitizeContext())


def test_an_answer_in_a_fence_is_read_and_one_not_json_is_kept(tmp_path):
    command, _ = fake(tmp_path, answer=f"```json\n{TEXT}\n```")
    assert CodexDigitizer(command).digitize(PAGES, DigitizeContext()).answer == ANSWER

    command, _ = fake(tmp_path, answer="Я не вижу страниц")
    with pytest.raises(DigitizeError, match="not the expected JSON") as failed:
        CodexDigitizer(command).digitize(PAGES, DigitizeContext())
    assert failed.value.raw == "Я не вижу страниц"
    assert "[photo 1: JPEG" in failed.value.prompt


def test_what_codex_asks_to_do_is_refused(tmp_path):
    command, log = fake(tmp_path, answer=TEXT, ask=True)
    CodexDigitizer(command).digitize(PAGES, DigitizeContext())
    (answered,) = [r["params"] for r in requests(log) if r["method"] == "answered"]
    assert answered == {"outcome": "selected", "optionId": "no", "_meta": None}


@pytest.mark.parametrize(
    "config, message",
    [
        ({"login": True}, NOT_SIGNED_IN),
        ({"images": False}, "takes no images"),
        ({"stop": "refusal"}, "Codex refused to answer"),
        ({"die": True}, r"exit code 3\):\nboom: the fake adapter fell over"),
    ],
)
def test_why_a_reading_failed_is_told(tmp_path, config, message):
    command, _ = fake(tmp_path, **config)
    with pytest.raises(DigitizeError, match=message):
        CodexDigitizer(command).digitize(PAGES, DigitizeContext())


def test_an_adapter_not_installed_is_told(tmp_path):
    with pytest.raises(DigitizeError, match="no-such-npx is not found"):
        CodexDigitizer("no-such-npx -y codex").digitize(PAGES, DigitizeContext())


def test_check_asks_what_colour_a_picture_is(tmp_path):
    command, log = fake(tmp_path, answer=" Orange ")
    assert CodexDigitizer(command).check() == (
        "@agentclientprotocol/codex-acp 2.7.0, gpt-a: Orange"
    )
    (prompt,) = [r["params"] for r in requests(log) if r["method"] == "session/prompt"]
    assert prompt["prompt"][1]["mimeType"] == "image/png"


def test_a_command_line_as_a_person_writes_it():
    assert command_line("npx -y @agentclientprotocol/codex-acp") == [
        "npx",
        "-y",
        "@agentclientprotocol/codex-acp",
    ]
    assert (
        command_line('"/opt/my tools/codex-acp" --flag')[0] == "/opt/my tools/codex-acp"
    )
