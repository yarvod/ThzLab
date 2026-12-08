import json
from datetime import date, datetime, timezone

import msgspec
import pytest

from thzlab_core.domain.digitized import (
    AnswerError,
    Digitized,
    DoubtNote,
    apply,
    decode,
    page_date,
    schema,
)
from thzlab_core.domain.entry import Entry, Status

NOW = datetime(2026, 12, 8, 14, 30, tzinfo=timezone.utc)


def answer(**changes) -> Digitized:
    fields = dict(
        title="IV",
        date="08.12.2026",
        notebook_pages=[41],
        tags=["SIS", "iv"],
        devices=["SR830"],
        summary="Сняли IV.",
        markdown="## IV\n",
        doubts=[DoubtNote(text="41", reason="смазано")],
    )
    return Digitized(**{**fields, **changes})


def test_schema_is_strict_and_inlined():
    generated = schema()
    text = json.dumps(generated)
    assert "$ref" not in text and "$defs" not in text

    def objects(node):
        if isinstance(node, dict):
            if node.get("type") == "object":
                yield node
            for value in node.values():
                yield from objects(value)
        elif isinstance(node, list):
            for value in node:
                yield from objects(value)

    found = list(objects(generated))
    assert len(found) == 2  # the answer and a doubt
    for node in found:
        assert node["additionalProperties"] is False
        assert set(node["required"]) == set(node["properties"])
    assert set(generated["properties"]) == set(Digitized.__struct_fields__)


def test_decode_takes_fenced_json_and_says_what_is_wrong():
    raw = msgspec.json.encode(answer()).decode()
    assert decode(f"```json\n{raw}\n```").title == "IV"
    with pytest.raises(AnswerError, match="began"):
        decode('{"title": 1}')


@pytest.mark.parametrize(
    "written, day",
    [
        ("2026-12-08", date(2026, 12, 8)),
        ("08.12.2026", date(2026, 12, 8)),
        ("8/12/26", date(2026, 12, 8)),
        ("31.02.2026", None),
        ("вчера", None),
        (None, None),
    ],
)
def test_page_dates(written, day):
    assert page_date(written) == day


def test_apply_makes_a_draft_and_keeps_a_persons_labels():
    entry = Entry(
        id="2026-12-08-000000",
        created=NOW,
        updated=NOW,
        status=Status.DIGITIZING,
        tags=("cryo",),
    )
    draft = apply(entry, answer(), NOW)
    assert draft.status is Status.DRAFT
    assert draft.date == date(2026, 12, 8)
    assert draft.pages == (41,)
    assert draft.tags == ("cryo", "sis", "iv")
    assert draft.devices == ("sr830",)
    assert draft.body == "## IV\n"
