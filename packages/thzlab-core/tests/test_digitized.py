import json
from dataclasses import replace
from datetime import date, datetime, timezone

import msgspec
import pytest

from thzlab_core.domain.digitized import (
    AnswerError,
    Attempt,
    DigitizeContext,
    Digitized,
    DigitizedEntry,
    DoubtNote,
    Found,
    ReadingNotes,
    apply,
    combined,
    decode,
    found_in,
    kept_as,
    last_reading,
    notes,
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


def test_apply_makes_an_entry_and_keeps_a_persons_labels():
    entry = Entry(
        id="2026-12-08-000000",
        created=NOW,
        updated=NOW,
        status=Status.DIGITIZING,
        tags=("cryo",),
    )
    read_in = apply(entry, read(), NOW, ("sis", "iv"))
    assert read_in.status is Status.READY
    assert read_in.date == date(2026, 12, 8)
    assert read_in.tags == ("cryo", "sis", "iv")
    assert read_in.body == "## IV\n"


def test_the_model_makes_tags_only_when_the_journal_lets_it():
    asked = ["SIS", "new topic", "iv", "sample 12", "a very long phrase"]
    assert DigitizeContext(tags=("sis",), new_tags=2).allowed_tags(asked) == (
        "sis",
        "new-topic",
        "iv",
    )
    # As many new ones as allowed, the first the model gave; never with digits or
    # longer than two words
    assert DigitizeContext(tags=("sis",), new_tags=1).allowed_tags(asked) == (
        "sis",
        "new-topic",
    )
    assert DigitizeContext(tags=("sis", "iv")).allowed_tags(asked) == ("sis", "iv")
    assert DigitizeContext().allowed_tags(asked) == ()
    assert "only among" in DigitizeContext(tags=("sis",)).tags_rule()
    assert "empty" in DigitizeContext().tags_rule()
    rule = DigitizeContext(tags=("sis",), new_tags=1).tags_rule()
    assert "At most 1 new tag" in rule and "never a date, a number" in rule


def located(found: list[Found]) -> list[tuple[str | None, tuple[str, ...]]]:
    return [(f.read.date, f.pages) for f in found]


PAGES = ("pages/p1.jpg", "pages/p2.jpg", "pages/p3.jpg", "pages/p4.jpg")


def test_each_entry_gets_the_photos_it_is_on():
    found = answer(
        read(date="2026-12-08", pages=[1, 2]),
        read(date="2026-12-09", pages=[2, 3]),
        read(date="2026-12-10", pages=[9]),  # none of these: on them all
    )
    assert located(found_in(found, PAGES[:3])) == [
        ("2026-12-08", PAGES[:2]),
        ("2026-12-09", PAGES[1:3]),
        ("2026-12-10", PAGES[:3]),
    ]


def test_a_photo_in_no_entry_goes_on_from_the_one_before():
    found = answer(
        read(date="2026-12-08", pages=[2]), read(date="2026-12-09", pages=[3])
    )
    assert located(found_in(found, PAGES)) == [
        ("2026-12-08", ("pages/p1.jpg", "pages/p2.jpg")),  # the first: none before
        ("2026-12-09", ("pages/p3.jpg", "pages/p4.jpg")),
    ]


def test_photos_that_are_no_pages_go_to_their_entry_apart():
    found = answer(
        read(date="2026-12-08", pages=[1], photos=[2, 3]),
        read(date="2026-12-09", pages=[3, 4], photos=[9]),  # 3 is a page: a page
    )
    first, second = found_in(found, PAGES)
    assert (first.pages, first.photos) == (PAGES[:1], (PAGES[1],))
    assert (second.pages, second.photos) == (PAGES[2:], ())
    # An entry naming no page is on every page, never on a photo
    (only,) = found_in(answer(read(photos=[2])), PAGES[:3])
    assert only.pages == (PAGES[0], PAGES[2]) and only.photos == (PAGES[1],)
    # Photos alone: no page at all
    (alone,) = found_in(answer(read(date=None, photos=[1, 2])), PAGES[:2])
    assert alone.pages == () and alone.photos == PAGES[:2]


def test_the_model_is_asked_for_the_photos_that_are_no_pages():
    entry = schema()["properties"]["entries"]["items"]
    assert "photos" in entry["required"]
    assert "set-up" in entry["properties"]["photos"]["description"]


def test_an_entry_gets_its_photos_in_the_order_the_pages_go():
    found = answer(read(date="2026-12-08", pages=[1, 2]))
    found.page_order = [2, 1]
    (entry,) = found_in(found, PAGES[:2])
    assert entry.pages == ("pages/p2.jpg", "pages/p1.jpg")
    found.page_order = [2, 2]  # not each photo once: the order given
    assert found_in(found, PAGES[:2])[0].pages == PAGES[:2]


def attempt_of(found: Digitized, pages, **part) -> Attempt:
    return Attempt(
        at=NOW, model="m", server="s", answer=found, pages=list(pages), **part
    )


def test_a_reading_in_parts_joins_an_entry_running_from_one_into_the_next():
    first = attempt_of(
        answer(read(date="2026-12-08", pages=[1]), read(date="2026-12-09", pages=[2])),
        PAGES[:2],
        reading="r",
        part=1,
        parts=2,
    )
    then = attempt_of(
        answer(
            read(date=None, markdown="продолжение", pages=[1], goes_on=False),
            read(date="2026-12-10", pages=[2]),
        ),
        PAGES[2:],
        reading="r",
        part=2,
        parts=2,
    )
    found = combined([first, then], PAGES)
    assert located(found) == [
        ("2026-12-08", PAGES[:1]),
        ("2026-12-09", PAGES[1:3]),
        ("2026-12-10", PAGES[3:]),
    ]
    assert found[1].read.markdown == "## IV\n\nпродолжение"
    # Parts of two readings are not joined
    other = msgspec.structs.replace(then, reading="other", part=1, parts=1)
    assert len(combined([first, other], PAGES)) == 4


def test_a_reading_as_an_entry_of_some_of_its_photos_keeps_it():
    first = attempt_of(answer(), PAGES[:2], reading="r", part=1, parts=2)
    then = attempt_of(answer(), PAGES[2:], reading="r", part=2, parts=2)
    kept = kept_as([first, then], {"pages/p3.jpg": "pages/p1.jpg"})
    assert [(a.part, a.pages) for a in kept] == [(2, ["pages/p1.jpg", None])]
    # The last reading that brought every answer
    failed = Attempt(at=NOW, model="m", server="s", error="x", reading="f")
    assert last_reading([first, then, failed]) == (first, then)
    assert last_reading([failed]) == ()


def test_an_entry_read_again_is_the_one_of_its_date():
    first = Found(read(date="2026-12-08"), PAGES[:1])
    later = Found(read(title="Позже", date="2026-12-09"), PAGES[:1])
    elsewhere = Found(read(date="2026-12-10"), PAGES[1:2])
    entry = Entry(
        id="2026-12-09-000000",
        created=NOW,
        updated=NOW,
        date=date(2026, 12, 9),
        images=PAGES[:1],
    )
    assert pick([first, later, elsewhere], entry) is later
    undated = Entry(id="x", created=NOW, updated=NOW, images=PAGES[1:2])
    assert pick([first, later, elsewhere], undated) is elsewhere  # on its photos


def test_answers_kept_before_the_page_notes_still_read():
    """`digitized.json` keeps every answer: those without `pages`, `page_order`,
    `begins_before` and `goes_on` read as the order given, nothing cut."""
    kept = {
        "at": NOW.isoformat(),
        "model": "m",
        "server": "s",
        "answer": {
            "entries": [
                {
                    "title": "IV",
                    "date": None,
                    "tags": [],
                    "summary": "",
                    "markdown": "x",
                    "doubts": [],
                }
            ]
        },
    }
    attempt = msgspec.json.decode(json.dumps(kept), type=Attempt)
    assert attempt.answer.page_order == [] and attempt.pages == []
    assert (attempt.reading, attempt.part, attempt.parts) == ("", 1, 1)
    assert not attempt.answer.entries[0].goes_on
    assert located(combined([attempt], PAGES[:2])) == [(None, PAGES[:2])]
    assert '"default"' not in json.dumps(schema())  # strict output takes none


def test_what_the_model_said_holds_for_the_pages_it_read():
    first = read(date=None, begins_before=True, pages=[1, 2])
    last = read(title="Позже", date="2026-12-09", goes_on=True, pages=[2])
    found = Digitized(entries=[first, last], page_order=[2, 1])
    given = PAGES[:2]
    entry = Entry(
        id="x", created=NOW, updated=NOW, date=date(2026, 12, 9), images=given
    )
    reading = [attempt_of(found, given)]

    assert notes(entry, ()) == ReadingNotes()
    said = notes(entry, reading)
    assert said.goes_on and not said.begins_before
    assert said.order == ("pages/p2.jpg", "pages/p1.jpg") and not said.stale
    assert notes(replace(entry, date=None), reading).begins_before
    # Put in the order the model found: nothing more to tell of the order
    ordered = replace(entry, images=("pages/p2.jpg", "pages/p1.jpg"))
    assert notes(ordered, reading).order is None
    # A page added since the reading: read again
    added = replace(entry, images=(*given, "pages/p3.jpg"))
    assert notes(added, reading) == ReadingNotes(stale=True)
    # Moved otherwise than the model found: read again
    found.page_order = [1, 2]
    moved = notes(ordered, reading)
    assert moved.stale and moved.order is None
    # An entry made of some of the photos: the others are none of its business
    part = replace(entry, images=("pages/p1.jpg",))
    assert notes(part, kept_as(reading, {"pages/p2.jpg": "pages/p1.jpg"})).order is None
