"""The window's flows on a journal read by the simulated model: photos in, the draft
reviewed beside them, accepted, found; the sidebar, the tables, the settings."""

import csv
from datetime import datetime

import pytest
from conftest import wait_until
from PySide6.QtCore import Qt
from PySide6.QtGui import QGuiApplication
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QFileDialog, QMessageBox
from thzlab_core.compose import open_providers
from thzlab_core.domain.aggregate import to_csv
from thzlab_core.domain.entry import Status
from thzlab_gui import settings
from thzlab_gui.app import Application, chosen_journal, parse_args
from thzlab_gui.main_window import MainWindow
from thzlab_gui.models.journal import JournalModel
from thzlab_gui.models.providers import ProvidersModel
from thzlab_gui.models.update_check import UpdateCheck
from thzlab_gui.screens import Screen
from thzlab_gui.widgets.html_view import TextView


class NoNetwork:
    def get(self, url, **kwargs):
        raise AssertionError(f"the tests asked the network for {url}")


def opened(journal) -> MainWindow:
    made = MainWindow(
        JournalModel(journal),
        ProvidersModel(open_providers()),
        UpdateCheck(http=NoNetwork()),
        html_view=TextView,
    )
    made.show()
    made.activateWindow()  # shortcuts of a view answer only in the active window
    assert QTest.qWaitForWindowActive(made)
    return made


def closed(window) -> None:
    window.queue.wait()
    window.thumbnails.wait()
    window.close()


@pytest.fixture
def window(app, journal):
    made = opened(journal)
    yield made
    closed(made)


def test_the_entry_chosen_in_the_list_is_shown_as_the_window_opens(app, journal):
    entry = journal.new_entry("Первая", "## Первая\n\nтекст")
    window = opened(journal)
    try:
        assert window.entry_list.current == entry.id
        assert window.entry_view.entry is not None
        assert window.entry_view.entry.id == entry.id
    finally:
        closed(window)


def digitized(window, photo, count=2):
    photos = [
        photo(f"p{i}.jpg", datetime(2026, 12, 8, 14, 30 + i)) for i in range(count)
    ]
    window.import_photos(photos)
    assert window.screen is Screen.INBOX
    (group,) = window.inbox_view.groups
    assert len(group.items()) == count
    group.digitize.emit(group.items(), True)
    wait_until(lambda: window.queue.pending == 0)


def test_photos_to_a_reviewed_entry_found_by_search(window, journal, photo):
    digitized(window, photo)
    assert window.navigation.drafts == 1
    assert window.inbox.count == 0

    window.sidebar.open_place("review")
    assert window.screen is Screen.REVIEW
    review = window.review_view
    assert review.model.entry.status is Status.DRAFT
    assert "⟦?41⟧" in review.editor.toPlainText()
    assert review.editor.textCursor().selectedText() == "⟦?41⟧"  # the first doubt
    assert review.editor.unmark_doubt()
    assert review.editor.doubt_count() == 0
    review.metadata.title.setText("IV смесителя №4, 4.2 K")
    review.metadata.title.textEdited.emit("IV смесителя №4, 4.2 K")
    assert review.model.dirty

    review.accept_button.click()

    entry = journal.search("")[0].entry
    assert entry.status is Status.REVIEWED
    assert entry.title == "IV смесителя №4, 4.2 K" and entry.doubts == 0
    assert window.navigation.drafts == 0
    assert review.model.entry is None  # nothing left to review

    window.show_screen(Screen.ENTRIES)
    window.search.set_text("смесит")
    assert window.entries.entry_ids() == [entry.id]
    window.entry_list.select(entry.id)
    assert window.entry_view.entry.id == entry.id
    page = window.entry_view._text.page
    assert '<mark class="hit">смесит</mark>' in page.html.lower()


def test_sidebar_items_add_and_take_away_filters(window, journal, photo):
    digitized(window, photo, count=1)

    window.sidebar.open_place("tag:sis")
    assert window.search.text == "#sis"
    assert window.screen is Screen.ENTRIES
    window.sidebar.open_place("device:sr830")
    assert window.search.text == "#sis @sr830"
    window.sidebar.open_place("tag:sis")
    assert window.search.text == "@sr830"
    window.sidebar.open_place("all")
    assert window.search.text == ""


def test_an_entry_chip_searches_by_it(window, journal, photo):
    digitized(window, photo, count=1)
    window.entry_list.select(None)

    window.entry_view.token_clicked.emit("#iv")

    assert window.search.text == "#iv"


def test_editing_an_entry_and_coming_back(window, journal):
    entry = window.journal.new_entry("Заметка", "старый текст")
    window.entry_list.select(entry.id)

    window.entry_view.edit_requested.emit(entry.id)
    assert window.screen is Screen.REVIEW
    review = window.review_view
    review.editor.selectAll()
    QTest.keyClicks(review.editor, "new text")  # QTest types ASCII only
    QTest.keyClick(review.editor, Qt.Key_Return, Qt.ControlModifier)

    assert journal.entry(entry.id).body.strip() == "new text"
    review.back_requested.emit()
    assert window.screen is Screen.ENTRIES
    assert window.entry_list.current == entry.id


def test_tables_view_merges_copies_and_exports(
    window, journal, photo, tmp_path, monkeypatch
):
    digitized(window, photo, count=1)
    window.journal.new_entry(
        "ещё IV", "IV\n| Vb, mV | I, uA |\n|---|---|\n| 1,0 | 5 |\n"
    )

    window.show_screen(Screen.TABLES)
    view = window.tables_view
    assert view.list.count() == 1
    assert view.grid.rowCount() == 5  # four rows of the simulated page, one typed
    view.merge.setChecked(False)
    assert view.list.count() == 2

    view.copy()
    assert QGuiApplication.clipboard().text().startswith("entry\tdate\tVb, mV\tI, uA")
    target = tmp_path / "iv.csv"
    monkeypatch.setattr(
        QFileDialog, "getSaveFileName", lambda *a, **k: (str(target), "CSV")
    )
    view._export("CSV (*.csv)", ".csv", to_csv)
    with target.open(encoding="utf-8") as file:
        assert next(csv.reader(file)) == ["entry", "date", "Vb, mV", "I, uA"]


def test_calendar_day_filters_the_list(window, journal, photo):
    digitized(window, photo, count=1)
    window.show_screen(Screen.CALENDAR)
    window.calendar_view._year, window.calendar_view._month = 2026, 12
    window.calendar_view.refresh()
    assert window.calendar_view.grid.counts

    day = next(iter(window.calendar_view.grid.counts))
    window.calendar_view.day_chosen.emit(day)

    assert window.search.text == f"date:{day.isoformat()}"
    assert window.screen is Screen.ENTRIES


def test_settings_keep_servers_and_the_journal(window, journal, monkeypatch):
    dialog = window.open_settings()
    models = dialog.models
    models.name.setText("openai")
    models.base_url.setText("https://api.openai.com/v1")
    models.model.setText("gpt-4.1")
    models.key.setText("sk-test")
    models.default.setChecked(True)
    models._save()
    (provider,) = window.providers.all()
    assert provider.has_key and window.providers.default().name == "openai"

    tab = dialog.journal_tab
    tab._add_row("Журнал 3", 200)
    tab.instructions.setPlainText("Vb — напряжение смещения")
    dialog.accept()

    assert journal.info.notebooks[-1].name == "Журнал 3"
    assert journal.info.instructions == "Vb — напряжение смещения"
    assert window.navigation.notebooks[-1].pages == 200


def test_deleting_an_entry_asks_and_moves_it_to_the_trash(window, journal, monkeypatch):
    entry = window.journal.new_entry("Лишнее", "x")
    monkeypatch.setattr(QMessageBox, "question", lambda *a, **k: QMessageBox.Yes)

    window.delete_entry(entry.id)

    assert window.entries.entry_ids() == []
    assert (journal.root / ".trash").is_dir()


def test_the_application_opens_the_journal_it_is_given(app, journal, tmp_path):
    settings.set_flag(settings.CHECK_UPDATES, False)
    args = parse_args(["--journal", str(journal.root), "--simulate"])
    assert chosen_journal(args) == journal.root

    application = Application(args.simulate, None, TextView)
    application.start(chosen_journal(args))

    assert isinstance(application.window, MainWindow)
    assert settings.last_journal() == journal.root
    assert chosen_journal(parse_args([])) == journal.root  # the last one
    application.window.close()


def test_without_a_journal_the_welcome_asks(app, tmp_path, monkeypatch):
    settings.set_flag(settings.CHECK_UPDATES, False)
    monkeypatch.chdir(tmp_path)
    application = Application(False, None, TextView)

    application.start(chosen_journal(parse_args([])))

    assert application.window.windowTitle() == "ThzLab"
    application.create(tmp_path / "new", "Новый")
    assert isinstance(application.window, MainWindow)
    assert application.window.journal.info.name == "Новый"
    application.window.close()
