from dataclasses import replace
from datetime import date, datetime

from conftest import wait_until
from PySide6.QtCore import Qt
from thzlab_core.domain.entry import Status
from thzlab_gui.models.digitizing import DigitizeQueue
from thzlab_gui.models.entries import DayRow, EntryListModel, EntryRow, day_label
from thzlab_gui.models.inbox import InboxModel
from thzlab_gui.models.journal import JournalModel
from thzlab_gui.models.navigation import NavigationModel
from thzlab_gui.models.review import ReviewModel
from thzlab_gui.models.search import SearchModel
from thzlab_gui.models.tables import GroupGrid, TablesModel


def models(journal):
    model = JournalModel(journal)
    search = SearchModel()
    queue = DigitizeQueue(model)
    inbox = InboxModel(model, queue)
    return model, search, queue, inbox


def test_search_toggles_filters_and_keeps_one_of_a_kind(app):
    search = SearchModel()
    seen = []
    search.changed.connect(seen.append)

    search.toggle("#sis")
    search.toggle("@sr830")
    assert search.text == "#sis @sr830"
    assert search.has("#sis")
    search.toggle("#sis")
    assert search.text == "@sr830"
    search.set_filter("date", "date:2026-12-01")
    search.set_filter("date", "date:2026-12-08")
    assert search.text == "@sr830 date:2026-12-08"
    assert seen[-1] == search.text
    search.set_text("смес iv")
    assert search.marks() == ("смес", "iv")


def test_days_are_named_as_people_say_them():
    today = date(2026, 12, 8)
    assert day_label(today, today) == "Сегодня"
    assert day_label(date(2026, 12, 7), today) == "Вчера"
    assert day_label(date(2026, 11, 3), today) == "3 ноября"
    assert day_label(date(2025, 11, 3), today) == "3 ноября 2025"


def test_photos_become_a_draft_in_the_background(app, journal, photo):
    model, search, queue, inbox = models(journal)
    entries = EntryListModel(model, search)
    photos = [
        photo("a.jpg", datetime(2026, 12, 8, 14, 31)),
        photo("b.jpg", datetime(2026, 12, 8, 14, 33)),
        photo("c.jpg", datetime(2026, 12, 8, 18, 2)),
    ]

    assert inbox.import_paths(photos) == 3
    assert [len(g) for g in inbox.groups] == [2, 1]
    assert inbox.import_paths(photos) == 0  # the journal has them

    made = inbox.digitize(inbox.groups[0], together=True)
    assert inbox.count == 1
    assert journal.entry(made[0]).status is Status.DIGITIZING
    wait_until(lambda: queue.pending == 0)

    draft = journal.entry(made[0])
    assert draft.status is Status.DRAFT
    assert len(draft.images) == 2
    assert entries.total == 1
    rows = [entries.row_at(entries.index(i)) for i in range(entries.rowCount())]
    assert isinstance(rows[0], DayRow) and isinstance(rows[1], EntryRow)
    assert entries.entry_ids() == made


def test_each_photo_its_own_entry(app, journal, photo):
    model, search, queue, inbox = models(journal)
    inbox.import_paths(
        [photo(f"{i}.jpg", datetime(2026, 12, 8, 10, i)) for i in range(3)]
    )

    made = inbox.digitize(inbox.groups[0], together=False)
    wait_until(lambda: queue.pending == 0)

    assert len(made) == 3
    assert {journal.entry(i).status for i in made} == {Status.DRAFT}


def test_review_edits_accepts_and_goes_to_the_next_draft(app, journal, photo):
    model, search, queue, inbox = models(journal)
    inbox.import_paths(
        [photo(f"{i}.jpg", datetime(2026, 12, 8, 10 + i)) for i in range(2)]
    )
    first, second = inbox.digitize(inbox.groups[0] + inbox.groups[1], together=False)
    wait_until(lambda: queue.pending == 0)
    review = ReviewModel(model, queue)

    review.open_drafts(first)
    assert review.entry.id == first and review.count == 2 and review.drafts
    review.edit(body=review.entry.body.replace("⟦?41⟧", "41"), title="IV №4")
    assert review.dirty
    review.accept()

    accepted = journal.entry(first)
    assert accepted.status is Status.REVIEWED
    assert accepted.title == "IV №4" and not accepted.doubts
    assert review.entry.id == second
    review.accept()
    assert review.entry is None and review.count == 0


def test_editing_an_entry_of_the_journal_saves_without_moving_on(app, journal):
    model, search, queue, inbox = models(journal)
    entry = journal.new_entry("Заметка", "текст")
    review = ReviewModel(model, queue)

    review.open_entry(entry.id)
    assert not review.drafts
    review.edit(body="другой текст")
    review.accept()

    assert journal.entry(entry.id).body.strip() == "другой текст"
    assert review.entry.id == entry.id and not review.dirty


def test_redigitizing_proposes_without_saving(app, journal, photo):
    model, search, queue, inbox = models(journal)
    inbox.import_paths([photo("a.jpg", datetime(2026, 12, 8, 10))])
    (entry_id,) = inbox.digitize(inbox.groups[0], together=True)
    wait_until(lambda: queue.pending == 0)
    review = ReviewModel(model, queue)
    review.open_drafts(entry_id)
    review.edit(body="исправлено")
    proposals = []
    review.proposed.connect(proposals.append)

    review.redigitize(hint="таблица в два столбца")
    wait_until(lambda: proposals)

    assert "IV при 4.2 K" in proposals[0].body
    assert review.entry.body == "исправлено"
    review.take(proposals[0])
    assert review.entry.body == proposals[0].body
    assert journal.attempts(entry_id)[-1].hint == "таблица в два столбца"


def test_navigation_counts_by_the_search(app, journal):
    model, search, queue, inbox = models(journal)
    journal.new_entry("a", "x")
    nav = NavigationModel(model, search, inbox)
    entry = journal.new_entry("b", "y")
    model.save(replace(journal.entry(entry.id), tags=("sis",)))

    assert nav.total == 2
    assert [(f.value, f.count) for f in nav.tags] == [("sis", 1)]
    search.toggle("#sis")
    assert nav.active("#sis")
    assert nav.facets.total == 1


def test_tables_of_the_found_entries_merge_by_columns(app, journal):
    model, search, queue, inbox = models(journal)
    table = "IV\n| Vb, mV | I, uA |\n|---|---|\n| {v} | ⟦?{i}⟧ |\n"
    journal.new_entry("один", table.format(v="0,5", i="1"))
    journal.new_entry("два", table.format(v="2,8", i="41"))
    journal.new_entry("три", "T\n| T, K |\n|---|\n| 4.2 |\n")
    tables = TablesModel(model, search)

    assert len(tables.refs) == 3
    assert [len(g.sources) for g in tables.groups] == [2, 1]
    tables.set_merged(False)
    assert len(tables.groups) == 3
    tables.set_merged(True)

    grid = GroupGrid()
    grid.show(tables.groups[0])
    assert grid.columnCount() == 4 and grid.rowCount() == 2
    assert grid.headerData(2, Qt.Horizontal) == "Vb, mV"
    assert grid.doubtful(grid.index(0, 3)) and grid.doubtful(grid.index(1, 3))
    assert not grid.doubtful(grid.index(0, 2))
    search.set_text("один")
    assert len(tables.refs) == 1
