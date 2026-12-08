import json
from datetime import date, datetime, timezone

import msgspec
import pytest

from thzlab_core.domain.digitized import (
    AnswerError,
    DigitizeContext,
    Digitized,
    DigitizedEntry,
    DoubtNote,
    apply,
    decode,
    page_date,
    pick,
    schema,
)
from thzlab_core.domain.entry import Entry, Status

NOW = datetime(2026, 12, 8, 14, 30, tzinfo=timezone.utc)


def read(**changes) -> DigitizedEntry:
    fields = dict(
        title="IV",
        date="08.12.2026",
        notebook_pages=[41],
        tags=["SIS", "iv"],
        summary="Сняли IV.",
        markdown="## IV\n",
        doubts=[DoubtNote(text="41", reason="смазано")],
    )
    return DigitizedEntry(**{**fields, **changes})


def answer(*entries: DigitizedEntry) -> Digitized:
    return Digitized(entries=list(entries) or [read()])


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
    assert len(found) == 3  # the answer, an entry and a doubt
    for node in found:
        assert node["additionalProperties"] is False
        assert set(node["required"]) == set(node["properties"])
    assert set(generated["properties"]) == set(Digitized.__struct_fields__)


def test_decode_takes_fenced_json_and_says_what_is_wrong():
    raw = msgspec.json.encode(answer()).decode()
    assert decode(f"```json\n{raw}\n```").entries[0].title == "IV"
    with pytest.raises(AnswerError, match="began"):
        decode('{"title": 1}')
    with pytest.raises(AnswerError, match="no entries"):
        decode('{"entries": []}')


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
    draft = apply(entry, read(), NOW, ("sis", "iv"))
    assert draft.status is Status.DRAFT
    assert draft.date == date(2026, 12, 8)
    assert draft.pages == (41,)
    assert draft.tags == ("cryo", "sis", "iv")
    assert draft.body == "## IV\n"


def test_the_model_makes_tags_only_when_the_journal_lets_it():
    asked = ["SIS", "new topic", "iv"]
    assert DigitizeContext(tags=("sis",), new_tags=True).allowed_tags(asked) == (
        "sis",
        "new-topic",
        "iv",
    )
    assert DigitizeContext(tags=("sis", "iv")).allowed_tags(asked) == ("sis", "iv")
    assert DigitizeContext().allowed_tags(asked) == ()
    assert "only among" in DigitizeContext(tags=("sis",)).tags_rule()
    assert "empty" in DigitizeContext().tags_rule()
    assert "new one" in DigitizeContext(new_tags=True).tags_rule()


def test_an_entry_read_again_is_the_one_of_its_date():
    first, later = read(date="2026-12-08"), read(title="Позже", date="2026-12-09")
    found = answer(first, later)
    entry = Entry(
        id="2026-12-09-000000",
        created=NOW,
        updated=NOW,
        date=date(2026, 12, 9),
    )
    assert pick(found, entry) is later
    assert pick(found, Entry(id="x", created=NOW, updated=NOW)) is first
