from datetime import date

from thzlab_core.domain.entry import Status
from thzlab_core.domain.query import Has, parse, toggle, token_for, tokens


def test_words_phrases_and_filters():
    query = parse(
        'смеситель "щель 2.8" #SIS tag:iv ' "has:table has:doubt status:failed iv"
    )
    assert query.words == ("смеситель", "iv")
    assert query.phrases == ("щель 2.8",)
    assert query.prefix
    assert query.tags == ("sis", "iv")
    assert query.has == {Has.TABLE, Has.DOUBT}
    assert query.status is Status.FAILED
    assert query.problems == ()


def test_the_last_word_is_a_prefix_only_while_typed():
    assert parse("смесит").prefix
    assert not parse("смеситель ").prefix
    assert not parse("смеситель #sis").prefix


def test_dates_cover_days_months_and_years():
    month = parse("date:2026-02")
    assert (month.date_from, month.date_to) == (date(2026, 2, 1), date(2026, 2, 28))
    year = parse("date:2026")
    assert (year.date_from, year.date_to) == (date(2026, 1, 1), date(2026, 12, 31))
    span = parse("from:2026-11 to:2026-12-05")
    assert (span.date_from, span.date_to) == (date(2026, 11, 1), date(2026, 12, 5))


def test_unreadable_filters_are_problems_not_errors():
    query = parse("date:soon has:photo status:lost")
    assert query.date_from is None and query.has == frozenset() and query.status is None
    assert len(query.problems) == 3


def test_unknown_keys_and_times_are_words():
    assert parse("в 10:40 http://x page:41").words == (
        "в",
        "10:40",
        "http://x",
        "page:41",
    )


def test_toggle_and_tokens():
    assert token_for("tag", "sis") == "#sis"
    assert token_for("status", "failed") == "status:failed"
    assert token_for("tag", "две метки") == 'tag:"две метки"'
    text = toggle("смеситель", "#sis")
    assert text == "смеситель #sis"
    assert toggle(text, "#sis") == "смеситель"
    assert toggle('a tag:"две метки"', 'tag:"две метки"') == "a"
    assert tokens('a #sis tag:"две метки" "фраза x"') == [
        "a",
        "#sis",
        'tag:"две метки"',
        '"фраза x"',
    ]
