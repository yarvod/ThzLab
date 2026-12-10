"""The window's flows on a journal read by the simulated model: photos in, read straight
into the journal, corrected beside them, found; the sidebar, the tables, the settings.
"""

import csv
import shutil
import sys
from dataclasses import replace
from datetime import date, datetime, timedelta
from pathlib import Path

import pytest
from PIL import Image
from conftest import NewDays, wait_until
from PySide6.QtCore import QEvent, QMimeData, QPoint, QPointF, Qt, QUrl
from PySide6.QtGui import (
    QDragEnterEvent,
    QDropEvent,
    QGuiApplication,
    QMouseEvent,
    QNativeGestureEvent,
    QPointingDevice,
    QWheelEvent,
)
from PySide6.QtPdf import QPdfDocument
from PySide6.QtPdfWidgets import QPdfView
from PySide6.QtTest import QTest
from PySide6.QtWidgets import (
    QApplication,
    QFileDialog,
    QMessageBox,
    QToolButton,
)
from thzlab_core.adapters.config import program_log_file
from thzlab_core.adapters.simulated import SimulatedDigitizer
from thzlab_core.application import journal as journal_module
from thzlab_core.application.bot import Read
from thzlab_core.application.providers import CODEX_COMMAND
from thzlab_core.application.providers import Kind as ProviderKind
from thzlab_core.compose import open_bot_settings, open_journal, open_providers
from thzlab_core.domain.aggregate import to_csv
from thzlab_core.domain.attachment import Kind
from thzlab_core.domain.entry import Status
from thzlab_gui import programs, settings
from thzlab_gui.app import Application, chosen_journal, parse_args
from thzlab_gui.main_window import MainWindow
from thzlab_gui.models import entries as entries_module
from thzlab_gui.models.bot import BotModel, BotState
from thzlab_gui.models.entries import EntryRow
from thzlab_gui.models.journal import JournalModel
from thzlab_gui.models.providers import ProvidersModel
from thzlab_gui.models.update_check import UpdateCheck
from thzlab_gui.screens import Screen
from thzlab_gui.views import editor_view, entry_view, photo_picker
from thzlab_gui.views.attempts_view import attempt_title
from thzlab_gui.views.entry_view import PHOTOS_TAB, REPORTS_TAB
from thzlab_gui.views.report_view import Report, ReportView
from thzlab_gui.widgets.image_viewer import ImageViewer
from thzlab_gui.widgets.html_view import TextView


class NoNetwork:
    def get(self, url, **kwargs):
        raise AssertionError(f"the tests asked the network for {url}")


FAKE_BOT = [sys.executable, str(Path(__file__).with_name("fake_bot.py")), "waits"]
BOT_TOKEN = "123456789:" + "A" * 35


def opened(journal, log_file=None, bot_command=None) -> MainWindow:
    made = MainWindow(
        JournalModel(journal),
        ProvidersModel(open_providers()),
        UpdateCheck(http=NoNetwork()),
        html_view=TextView,
        log_file=log_file,
        bot=BotModel(open_bot_settings(), bot_command, journal.root),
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
    assert len(window.inbox_view.items()) == count
    window.inbox_view.digitize_button.click()
    wait_until(lambda: window.queue.pending == 0)


def test_the_inbox_sends_every_photo_or_those_chosen(
    window, journal, photo, monkeypatch
):
    days = NewDays()  # photos of two days: else the second joins the first's entry
    monkeypatch.setattr(journal, "_digitizer", lambda provider: days)
    window.import_photos(
        [photo(f"p{i}.jpg", datetime(2026, 12, 8, 14, 30 + i)) for i in range(3)]
    )
    view = window.inbox_view
    assert view.digitize_button.text() == "Распознать все"
    view.photos.item(1).setSelected(True)
    assert view.digitize_button.text() == "Распознать выбранные (1)"

    view.digitize_button.click()
    wait_until(lambda: window.queue.pending == 0)

    assert window.inbox.count == 2
    (entry_id,) = window.entries.entry_ids()
    assert len(journal.entry(entry_id).images) == 1
    view.digitize_button.click()  # nothing chosen now: all of them
    wait_until(lambda: window.queue.pending == 0)
    assert window.inbox.count == 0 and len(window.entries.entry_ids()) == 2


def edit_newest(window) -> editor_view.EditorView:
    """The editor on the newest entry, as the entry's «Править» opens it."""
    window.entry_view.edit_requested.emit(window.entries.entry_ids()[0])
    return window.editor_view


def test_tags_the_journal_has_not_are_marked_in_the_editor(window, journal, photo):
    journal.update_info(replace(journal.info, model_tags=True, model_tags_limit=2))
    journal.add_tag("sis")
    digitized(window, photo)
    tags = edit_newest(window).metadata.tags
    assert tags.values == ("sis", "iv")
    assert tags.marked == set()  # the model's tag is the journal's at once

    tags.add("Шум ПЧ")
    assert tags.marked == {"шум-пч"}  # typed by a person, new to the journal


def test_photos_straight_into_the_journal_corrected_and_found(window, journal, photo):
    digitized(window, photo)
    assert window.inbox.count == 0
    (made,) = window.entries.entry_ids()
    assert journal.entry(made).status is Status.READY  # in the journal, unasked
    assert window.statusBar().currentMessage().startswith("Модель прочла страницы")
    assert window.sidebar.place("review") is None  # nothing waits to be accepted
    assert window.screens[Screen.INBOX].isAncestorOf(window.queue_view)

    editor = edit_newest(window)
    assert window.screen is Screen.EDITOR
    assert "⟦?41⟧" in editor.editor.toPlainText()
    assert editor.editor.textCursor().selectedText() == "⟦?41⟧"  # the first doubt
    assert editor.editor.unmark_doubt()
    assert editor.editor.doubt_count() == 0
    editor.metadata.title.setText("IV смесителя №4, 4.2 K")
    editor.metadata.title.textEdited.emit("IV смесителя №4, 4.2 K")
    assert editor.model.dirty

    editor.save_button.click()

    entry = journal.search("")[0].entry
    assert entry.status is Status.READY
    assert entry.title == "IV смесителя №4, 4.2 K" and entry.doubts == 0
    assert not editor.model.dirty

    editor.back_requested.emit()
    assert window.screen is Screen.ENTRIES
    window.search.set_text("смесит")
    assert window.entries.entry_ids() == [entry.id]
    window.entry_list.select(entry.id)
    assert window.entry_view.entry.id == entry.id
    page = window.entry_view._text.page
    assert '<mark class="hit">смесит</mark>' in page.html.lower()


def test_sidebar_items_add_and_take_away_filters(window, journal, photo):
    journal.update_info(replace(journal.info, model_tags=True, model_tags_limit=2))
    digitized(window, photo, count=1)

    window.sidebar.open_place("tag:sis")
    assert window.search.text == "#sis"
    assert window.screen is Screen.ENTRIES
    window.sidebar.open_place("tag:iv")
    assert window.search.text == "#sis #iv"
    window.sidebar.open_place("tag:sis")
    assert window.search.text == "#iv"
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
    assert window.screen is Screen.EDITOR
    editor = window.editor_view
    editor.editor.selectAll()
    QTest.keyClicks(editor.editor, "new text")  # QTest types ASCII only
    QTest.keyClick(editor.editor, Qt.Key_S, Qt.ControlModifier)

    assert journal.entry(entry.id).body.strip() == "new text"
    editor.back_requested.emit()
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
    tab.name.setText("Лаборатория SIS")
    tab.instructions.setPlainText("Vb — напряжение смещения")
    assert not dialog.tags_tab.limit.isEnabled()
    dialog.tags_tab.model_tags.setChecked(True)
    dialog.tags_tab.limit.setValue(2)
    dialog.accept()

    assert journal.info.name == "Лаборатория SIS"
    assert journal.info.instructions == "Vb — напряжение смещения"
    assert journal.info.model_tags and journal.info.model_tags_limit == 2


def test_codex_set_up_in_settings_needs_no_key(window):
    dialog = window.open_settings()
    models = dialog.models
    models.name.setText("openai")
    models.base_url.setText("https://api.openai.com/v1")
    models.model.setText("gpt-4.1")
    models._save()

    models._new()
    models.kind.setCurrentIndex(models.kind.findData(ProviderKind.CODEX))
    assert not models.form.isRowVisible(models.base_url)
    assert not models.form.isRowVisible(models.key)
    assert models.form.isRowVisible(models.command)
    assert "codex login" in models.hint.text()
    models.name.setText("codex")
    models._save()

    openai, codex = window.providers.all()
    assert (codex.kind, codex.command, codex.model) == (
        ProviderKind.CODEX,
        CODEX_COMMAND,
        "",
    )
    assert not codex.has_key
    assert models.list.item(1).text() == f"codex — своя модель @ {CODEX_COMMAND}"
    assert models.list.item(0).text().endswith("· без ключа")
    models.list.setCurrentRow(0)  # the API's fields again
    assert models.chosen_kind is ProviderKind.API
    assert models.form.isRowVisible(models.base_url)
    assert not models.form.isRowVisible(models.command)
    dialog.reject()


def test_the_telegram_bot_set_up_in_settings_starts_and_stops(app, journal):
    window = opened(journal, bot_command=FAKE_BOT)
    try:
        dialog = window.open_settings()
        tab = dialog.bot_tab
        assert "@BotFather" in tab.token.placeholderText()
        tab._start()  # nothing set up yet
        assert "токен" in tab.result.text() and not window.bot.running
        assert not tab.restart.isEnabled() and not tab.stop.isEnabled()

        tab.token.setText(BOT_TOKEN)
        tab.admins.field.setText("@Alice_Lab")
        tab.admins._take_field()
        tab.admins.field.setText("b o b")  # not a Telegram username: no chip
        tab.admins._take_field()
        assert tab.admins.values == ("alice_lab",)
        assert "not a Telegram username" in tab.result.text()
        tab.admins.field.setText("bob_lab")  # typed, Enter not pressed: taken too
        tab._start()
        wait_until(lambda: window.bot.state is BotState.RUNNING)

        assert open_bot_settings().token() == BOT_TOKEN
        assert window.bot.setup().admins == ("alice_lab", "bob_lab")
        assert "Работает: @thzlab_test_bot" in tab.state.text()
        assert tab.token.text() == "" and "сохранён" in tab.token.placeholderText()
        assert window._bot_label.text() == "бот @thzlab_test_bot"
        assert tab.restart.isEnabled() and not tab.start.isEnabled()
        first = window.bot._process.processId()
        tab.restart.click()
        assert "Перезапускается" in tab.state.text()
        assert window._bot_label.text() == "бот: перезапускается"
        wait_until(
            lambda: window.bot.state is BotState.RUNNING
            and window.bot._process.processId() != first
        )
        tab.stop.click()
        wait_until(lambda: window.bot.state is BotState.OFF)
        assert window._bot_label.isHidden()
        tab.at_start.setChecked(True)
        dialog.accept()
        assert settings.flag(settings.BOT_AT_START, False)
    finally:
        closed(window)


def test_a_token_not_telegrams_keeps_the_settings_open(app, journal, monkeypatch):
    window = opened(journal, bot_command=FAKE_BOT)
    warned = []
    monkeypatch.setattr(QMessageBox, "warning", lambda *a: warned.append(a[-1]))
    try:
        dialog = window.open_settings()
        dialog.open()
        dialog.bot_tab.token.setText("123:short")
        dialog.journal_tab.name.setText("Не сохранится")

        dialog.accept()

        assert warned and "not a bot's token" in warned[0]
        assert dialog.isVisible() and dialog.tabs.currentWidget() is dialog.bot_tab
        assert journal.info.name == "Тест"
        dialog.reject()
    finally:
        closed(window)


def test_the_bot_starts_with_the_window_and_stops_as_it_closes(app, journal):
    open_bot_settings().save(["alice_lab"], BOT_TOKEN)
    settings.set_flag(settings.BOT_AT_START, True)
    window = opened(journal, bot_command=FAKE_BOT)
    bot = window.bot
    try:
        wait_until(lambda: bot.state is BotState.RUNNING)
    finally:
        closed(window)

    assert not bot.running and bot.state is BotState.OFF


def listed(window) -> dict:
    """The entries the window's list shows, by id."""
    rows = window.entries._rows
    return {row.entry.id: row.entry for row in rows if isinstance(row, EntryRow)}


def test_entries_the_bot_read_reach_the_window(app, journal, photo):
    window = opened(journal)
    bot_process = open_journal(
        journal.root, simulate=True
    )  # the journal, as the bot has it
    try:
        added = bot_process.add_to_inbox(
            [photo("p.jpg", datetime(2026, 12, 8, 14, 30))]
        )
        entry = bot_process.create_entry(added)
        read = bot_process.digitize(entry.id)
        # The watcher of entries/ finds nothing new: the bot's process indexed them
        window.journal.sync()
        assert entry.id not in listed(window)

        window.bot.told.emit(Read("alice_lab", [made.id for made in read]))

        assert all(listed(window)[e.id].status is Status.READY for e in read)
        assert window.statusBar().currentMessage() == (
            f"Бот: от @alice_lab записей {len(read)}"
        )
    finally:
        bot_process.close()
        closed(window)


def test_tags_made_renamed_and_deleted_in_settings(window, journal, monkeypatch):
    entry = window.journal.new_entry("IV", "x")
    window.journal.save(replace(journal.entry(entry.id), tags=("iv",)))
    dialog = window.open_settings()
    tags = dialog.tags_tab
    monkeypatch.setattr(
        "thzlab_gui.views.settings_dialog.QInputDialog.getText",
        lambda *a, **k: ("Cryo", True),
    )
    tags._add()
    assert [tags.list.item(i).text() for i in range(tags.list.count())] == [
        "#iv    1 зап.",
        "#cryo",
    ]
    assert window.navigation.tags_of_journal == ["iv", "cryo"]

    tags.list.setCurrentRow(0)
    monkeypatch.setattr(
        "thzlab_gui.views.settings_dialog.QInputDialog.getText",
        lambda *a, **k: ("sis", True),
    )
    tags._rename()
    assert journal.entry(entry.id).tags == ("sis",)
    assert window.entry_view.entry is None or window.entry_view.entry.tags == ("sis",)

    tags.list.setCurrentRow(0)
    monkeypatch.setattr(QMessageBox, "question", lambda *a, **k: QMessageBox.Yes)
    tags._delete()
    assert journal.entry(entry.id).tags == ()
    assert window.navigation.tags == ()
    dialog.reject()


def test_the_log_tells_what_the_model_was_sent_and_answered(app, journal, photo):
    log_file = program_log_file()
    window = opened(journal, log_file)
    try:
        digitized(window, photo)
        dialog = window.show_log()
        shown = dialog.text.toPlainText()
        assert "goes to the model" in shown  # the queue
        assert '"title":"IV-кривые смесителя №4"' in shown  # the answer as it came
        dialog.model_only.setChecked(True)
        assert "goes to the model" not in dialog.text.toPlainText()
        assert "IV-кривые" in dialog.text.toPlainText()
        dialog.reject()
    finally:
        closed(window)
    assert "IV-кривые смесителя №4" in log_file.read_text(encoding="utf-8")
    again = opened(journal, log_file)  # the last lines come back with the window
    try:
        assert any("IV-кривые" in line for line in again.log.lines)
    finally:
        closed(again)


def test_the_models_answers_open_from_the_entry_and_the_editor(window, photo):
    digitized(window, photo)
    editor = edit_newest(window)
    entry = editor.model.entry
    assert editor._attempt.isVisible()
    shown = []
    editor.attempts_requested.connect(shown.append)
    editor._attempt.click()
    assert shown == [entry.id]

    dialog = window.show_attempts(entry.id)
    assert dialog.list.count() == 1
    assert "IV-кривые смесителя №4" in dialog.raw.toPlainText()
    assert '"summary"' in dialog.read.toPlainText()
    assert "[photo 1: JPEG" in dialog.prompt.toPlainText()
    assert (
        "Split them into entries, one per date written" in dialog.prompt.toPlainText()
    )
    dialog.reject()


def test_a_reading_in_parts_shows_each_part(window, journal, photo, monkeypatch):
    monkeypatch.setattr(journal_module, "PAGES_PER_READING", 1)
    digitized(window, photo, count=2)
    (item,) = window.queue.items
    for part, entry_id in enumerate(item.entries, 1):  # an entry of each photo
        dialog = window.show_attempts(entry_id)
        assert dialog.list.count() == 1  # the part that read its photo
        assert dialog.list.item(0).text() == attempt_title(
            journal.attempts(entry_id)[0]
        )
        assert f"часть {part} из 2" in dialog.list.item(0).text()
        dialog.reject()


def test_the_editor_says_the_entrys_date_and_which_entry_of_its_photos_it_is(
    window, journal, photo, monkeypatch
):
    monkeypatch.setattr(journal, "_digitizer", lambda provider: SimulatedDigitizer(2))
    digitized(window, photo, count=1)
    review = window.editor_view
    shown = {}
    for entry_id in window.entries.entry_ids():  # the newest last: it stays open
        window.edit_entry(entry_id)
        shown[review.model.entry.date] = (
            review._date.text(),
            review._found.text(),
            review._found.toolTip(),
        )

    first, second = shown[date(2026, 12, 8)], shown[date(2026, 12, 9)]
    assert first[:2] == ("8 декабря 2026", "1 из 2 на этих фото")
    assert second[:2] == ("9 декабря 2026", "2 из 2 на этих фото")
    assert "▸ 9 декабря 2026 — Охлаждение криостата" in second[2]
    assert "    8 декабря 2026 — IV-кривые смесителя №4" in second[2]

    review.metadata.date.setText("")
    review.metadata.date.textEdited.emit("")
    assert review._date.text() == "без даты"
    assert review._date.property("date") == "none"
    assert review._found.text() == "записей на этих фото: 2"
    review._date.click()
    assert review.tabs.currentWidget() is review.metadata


def pdf(path):
    path.parent.mkdir(parents=True, exist_ok=True)
    Image.new("RGB", (120, 80), "white").save(path, "PDF")
    return path


def test_a_report_is_zoomed_as_a_person_likes(app, tmp_path):
    """By width at first; zoomed by the buttons, Ctrl+wheel and a pinch around the
    cursor, 100% at a click on the zoom shown, dragged to move around it."""
    path = tmp_path / "report.pdf"
    pages = [Image.new("RGB", (595, 842), "white") for _ in range(3)]
    pages[0].save(path, "PDF", save_all=True, append_images=pages[1:])
    view = ReportView()
    view.resize(800, 600)
    view.show()
    view.show_reports([Report("report.pdf", path)])
    pdf_view = view.pdf
    fitting = pdf_view.zoom
    assert pdf_view.zoomMode() is QPdfView.ZoomMode.FitToWidth
    assert view.zoom.text() == f"{fitting:.0%}"
    assert pdf_view.horizontalScrollBar().maximum() == 0  # the page fits the width

    (larger,) = [b for b in view.findChildren(QToolButton) if "Крупнее" in b.toolTip()]
    larger.click()
    assert pdf_view.zoom == pytest.approx(fitting * 1.25)
    assert view.zoom.text() == f"{fitting * 1.25:.0%}"
    assert pdf_view.horizontalScrollBar().maximum() > 0  # wider than the view now

    view.zoom.click()
    assert pdf_view.zoom == 1.0 and view.zoom.text() == "100%"

    corner = QPointF(10, 10)
    wheel = QWheelEvent(
        corner,
        corner,
        QPoint(),
        QPoint(0, 120),
        Qt.NoButton,
        Qt.ControlModifier,
        Qt.NoScrollPhase,
        False,
    )
    QApplication.sendEvent(pdf_view.viewport(), wheel)
    assert pdf_view.zoom == pytest.approx(1.25)
    plain = QWheelEvent(
        corner,
        corner,
        QPoint(),
        QPoint(0, -120),
        Qt.NoButton,
        Qt.NoModifier,
        Qt.NoScrollPhase,
        False,
    )
    QApplication.sendEvent(pdf_view.viewport(), plain)
    assert pdf_view.zoom == pytest.approx(1.25)  # a wheel alone scrolls
    assert pdf_view.verticalScrollBar().value() > 0

    pinch = QNativeGestureEvent(
        Qt.ZoomNativeGesture,
        QPointingDevice.primaryPointingDevice(),
        2,
        corner,
        corner,
        corner,
        0.2,
        QPointF(),
        1,
    )
    QApplication.sendEvent(pdf_view.viewport(), pinch)
    assert pdf_view.zoom == pytest.approx(1.5)

    # Within the room the page has: it depends on the fonts (the row of tools is the
    # view's least width) and the screen's DPI
    across = pdf_view.horizontalScrollBar()
    start = across.maximum() // 2
    hand = min(50, across.maximum() - start)
    assert hand > 0
    across.setValue(start)
    for kind, at, buttons in (
        (QEvent.MouseButtonPress, QPointF(300, 300), Qt.LeftButton),
        (QEvent.MouseMove, QPointF(300 - hand, 300), Qt.LeftButton),
        (QEvent.MouseButtonRelease, QPointF(300 - hand, 300), Qt.NoButton),
    ):
        QApplication.sendEvent(
            pdf_view.viewport(),
            QMouseEvent(kind, at, at, Qt.LeftButton, buttons, Qt.NoModifier),
        )
    assert across.value() == start + hand  # the page follows the hand

    (whole,) = [
        b for b in view.findChildren(QToolButton) if b.toolTip() == "Страница целиком"
    ]
    whole.click()
    assert pdf_view.zoomMode() is QPdfView.ZoomMode.FitInView
    assert pdf_view.zoom < fitting and view.zoom.text() == f"{pdf_view.zoom:.0%}"
    view.close()


def test_a_measurement_folder_and_reports_attached_to_an_entry(
    window, tmp_path, monkeypatch
):
    folder = (tmp_path / "measurements" / "IV_4K").resolve()
    folder.mkdir(parents=True)
    (folder / "data.csv").write_text("v,i\n0,0\n")
    pdf(folder / "report.pdf")
    pdf(folder / "plots" / "iv.pdf")
    summary = pdf(tmp_path.resolve() / "summary.pdf")
    entry = window.journal.new_entry("IV", "## IV")
    window.entry_list.select(entry.id)
    view, bar = window.entry_view, window.entry_view.attachments
    assert view.entry.id == entry.id
    assert not view.tabs.isTabVisible(REPORTS_TAB)

    monkeypatch.setattr(QFileDialog, "getExistingDirectory", lambda *a: str(folder))
    bar.attach_folder()
    monkeypatch.setattr(
        QFileDialog, "getOpenFileNames", lambda *a: ([str(summary)], "")
    )
    bar.attach_files()

    assert [a.name for a in bar.attachments] == ["IV_4K", "summary.pdf"]
    assert view.tabs.isTabVisible(REPORTS_TAB)
    assert view.tabs.tabText(REPORTS_TAB) == "Отчёты (3)"
    assert [r.label for r in view.reports.reports] == [
        "IV_4K / report.pdf",
        "IV_4K / plots/iv.pdf",
        "summary.pdf",
    ]
    opened = []
    monkeypatch.setattr(programs, "open_in_system", opened.append)
    measured, report = bar.attachments
    bar.open(measured)  # the folder in the file manager
    assert opened == [folder]
    bar.open(report)  # a report in the window
    assert view.tabs.currentIndex() == REPORTS_TAB
    assert view.reports.current.path == summary
    assert view.reports.document.status() is QPdfDocument.Status.Ready
    assert view.reports.document.pageCount() == 1

    started = []
    monkeypatch.setattr(
        programs, "start", lambda command: started.append(command) or True
    )
    monkeypatch.setattr(programs, "code_command", lambda: "code")
    bar.open_in_editor(measured)
    assert started == [["code", str(folder)]]
    # Without VS Code a person picks a program once
    monkeypatch.setattr(programs, "code_command", lambda: None)
    editor = tmp_path / "editor"
    editor.write_text("")
    monkeypatch.setattr(QFileDialog, "getOpenFileName", lambda *a: (str(editor), ""))
    bar.open_in_editor(measured)
    monkeypatch.setattr(
        QFileDialog, "getOpenFileName", lambda *a: pytest.fail("asked again")
    )
    bar.open_in_editor(measured)
    assert started[1:] == [[str(editor), str(folder)]] * 2

    bar.detach(report)
    assert [a.name for a in bar.attachments] == ["IV_4K"]
    assert summary.is_file()  # off the entry, not deleted
    assert view.tabs.tabText(REPORTS_TAB) == "Отчёты (2)"
    # Moved away (the report shown is not held open, which Windows would not allow):
    # the entry still tells where it was
    shutil.rmtree(folder)
    view.refresh()
    assert [a.kind for a in bar.attachments] == [Kind.MISSING]
    assert not view.tabs.isTabVisible(REPORTS_TAB)


def dragged(target, paths) -> QMimeData:
    """Files dragged over a widget and dropped, as Qt hands them on: the deepest widget
    under the cursor first, then those it is in, until one takes the drag; the drop goes
    to the one that took it."""
    mime = QMimeData()
    mime.setUrls([QUrl.fromLocalFile(str(p)) for p in paths])
    centre = target.rect().center()
    enter = QDragEnterEvent(centre, Qt.CopyAction, mime, Qt.LeftButton, Qt.NoModifier)
    QApplication.sendEvent(target, enter)
    assert enter.isAccepted()  # by the entry or by the window
    return mime


def dropped(target, mime) -> None:
    centre = QPointF(target.rect().center())
    drop = QDropEvent(centre, Qt.CopyAction, mime, Qt.LeftButton, Qt.NoModifier)
    QApplication.sendEvent(target, drop)


def test_folders_and_files_dropped_on_an_entry_are_attached(
    window, tmp_path, photo, monkeypatch
):
    folder = tmp_path / "IV_4K"
    folder.mkdir()
    (folder / "plot.png").write_bytes(b"")  # a folder of pictures is still a folder
    report = pdf(tmp_path / "report.pdf")
    data = tmp_path / "1_iv.csv"
    data.write_text("v,i\n", encoding="utf-8")
    page = photo("page.jpg", datetime(2026, 12, 8, 14, 30))
    entry = window.journal.new_entry("IV", "## IV")
    window.entry_list.select(entry.id)
    view = window.entry_view
    text = view._text.viewport()  # the entry's text, where it is dropped on

    mime = dragged(text, [folder, report, data, page])
    assert not view.drop_hint.isHidden()
    assert view.drop_hint.text() == (
        "Отпустите: прикрепить к записи: IV_4K, report.pdf, 1_iv.csv"
        "  ·  фото (1) — страницами в конец записи"
    )
    dropped(text, mime)

    assert view.drop_hint.isHidden()
    assert [a.name for a in view.attachments.attachments] == [
        "IV_4K",
        "report.pdf",
        "1_iv.csv",
    ]
    journal = window.journal.journal
    wait_until(lambda: journal.entry(entry.id).images == ("pages/p1.jpg",))
    assert window.inbox.count == 0 and window.screen is Screen.ENTRIES

    # The original pages and the reports pass drops on to the entry as well
    window.entry_list.select(entry.id)
    window.show_screen(Screen.ENTRIES)
    for target in (
        view._original.findChild(ImageViewer).viewport(),
        view.reports.pdf.viewport(),
    ):
        dragged(target, [data])
        assert not view.drop_hint.isHidden()
        view.dragLeaveEvent(None)


def test_photos_dropped_on_an_entry_become_its_pages_never_the_inboxs(window, photo):
    """No question where they go: the entry's last pages. While the model reads its
    pages, photos are not taken (the entries it finds get their pages from it)."""
    journal = window.journal.journal
    entry = window.journal.new_entry("IV", "## IV")
    window.entry_list.select(entry.id)
    view = window.entry_view
    page = photo("page.jpg", datetime(2026, 12, 8, 14, 30))
    text = view._text.viewport()

    mime = dragged(text, [page])
    assert view.drop_hint.text() == "Отпустите: фото (1) — страницами в конец записи"
    dropped(text, mime)
    assert journal.entry(entry.id).images == ()  # added once the drop is over
    wait_until(lambda: journal.entry(entry.id).images == ("pages/p1.jpg",))
    assert window.inbox.count == 0 and window.screen is Screen.ENTRIES
    assert view._original.pages == [journal.page_path(entry.id, "pages/p1.jpg")]

    view._waiting = lambda entry_id: True
    other = photo("other.jpg", datetime(2026, 12, 8, 15, 0), color=(1, 2, 3))
    mime = dragged(text, [other])
    assert view.drop_hint.text() == (
        "Отпустите: фото (1) — нельзя, пока модель читает страницы"
    )
    dropped(text, mime)
    QApplication.processEvents()
    assert journal.entry(entry.id).images == ("pages/p1.jpg",)
    assert window.inbox.count == 0


def test_photos_of_the_set_up_dropped_on_the_photos_tab_stay_photos(window, photo):
    """On the tab of photos, photos dropped are the entry's photos of the set-up: the
    model never reads them. One that is a page becomes a page, and back."""
    journal = window.journal.journal
    entry = window.journal.new_entry("IV", "## IV")
    window.entry_list.select(entry.id)
    view = window.entry_view
    view.tabs.setCurrentIndex(PHOTOS_TAB)
    assert view.tabs.tabText(PHOTOS_TAB) == "Фото"
    setup = photo("setup.jpg", datetime(2026, 12, 8, 14, 30))
    target = view._photos.viewer.viewport()

    mime = dragged(target, [setup])
    assert view.drop_hint.text() == (
        "Отпустите: фото (1) — к фото установки (модель их не читает)"
    )
    dropped(target, mime)
    wait_until(lambda: journal.entry(entry.id).photos == ("photos/f1.jpg",))
    assert journal.entry(entry.id).images == ()
    assert view.tabs.tabText(PHOTOS_TAB) == "Фото (1)"
    assert view._photos.pages == [journal.page_path(entry.id, "photos/f1.jpg")]
    assert "Фото установки добавлено: 1" in window.statusBar().currentMessage()

    view._photos._retype.click()  # it is a page
    assert journal.entry(entry.id).images == ("pages/p1.jpg",)
    assert journal.entry(entry.id).photos == ()
    assert view._original.pages == [journal.page_path(entry.id, "pages/p1.jpg")]

    view._original._retype.click()  # no, a photo of the set-up after all
    assert journal.entry(entry.id).photos == ("photos/f1.jpg",)
    view._photos._remove.click()
    assert journal.entry(entry.id).photos == ()
    assert view.tabs.tabText(PHOTOS_TAB) == "Фото"


def test_pages_dropped_on_an_entry_are_read_when_a_person_asks(
    window, journal, photo, monkeypatch
):
    """A page photographed later joins the entry as it is, its text kept; read again
    when a person asks, over all its pages, a date beginning on the new page becomes an
    entry of its own."""
    digitized(window, photo, count=1)
    (made,) = window.entries.entry_ids()
    window.show_screen(Screen.ENTRIES)
    window.entry_list.select(made)
    view = window.entry_view
    body = journal.entry(made).body
    later = photo("later.jpg", datetime(2026, 12, 9, 10, 0))
    monkeypatch.setattr(journal, "_digitizer", lambda provider: SimulatedDigitizer(2))
    shown = []
    monkeypatch.setattr(
        editor_view.ProposalDialog, "exec", lambda dialog: shown.append(dialog) or 1
    )

    dropped(view._text.viewport(), dragged(view._text.viewport(), [later]))
    wait_until(lambda: len(journal.entry(made).images) == 2)

    entry = journal.entry(made)
    assert entry.images == ("pages/p1.jpg", "pages/p2.jpg") and entry.body == body
    assert window.inbox.count == 0 and window.queue.pending == 0
    assert window.screen is Screen.ENTRIES and shown == []

    view.redigitize_requested.emit(made)
    wait_until(lambda: len(shown) == 1 and window.queue.pending == 0)
    assert window.screen is Screen.EDITOR and window.editor.entry.id == made
    assert len(shown) == 1  # the proposal over both pages
    dates = {journal.entry(i).date for i in window.entries.entry_ids()}
    assert dates == {date(2026, 12, 8), date(2026, 12, 9)}


def test_an_entry_with_no_date_joins_the_entry_it_goes_on_from(
    window, journal, photo, monkeypatch
):
    days = NewDays()  # the part read on a day of its own: else it joins at once
    monkeypatch.setattr(journal, "_digitizer", lambda provider: days)
    whole = journal.create_entry(
        journal.add_to_inbox([photo("a.jpg", datetime(2026, 12, 8, 14, 30))])
    )
    journal.digitize(whole.id)
    part = journal.create_entry(
        journal.add_to_inbox([photo("b.jpg", datetime(2026, 12, 8, 14, 32))])
    )
    (part,) = journal.digitize(part.id)
    journal.save(replace(part, date=None, body="продолжение\n"))
    window.journal.sync()
    window.edit_entry(part.id)
    review = window.editor_view
    assert review._join.isVisible()
    review._fill_join()
    (action,) = [a for a in review._join_menu.actions() if a.text().startswith("8")]
    assert action.text() == "8 декабря 2026 — IV-кривые смесителя №4"
    shown = []
    monkeypatch.setattr(
        editor_view.ProposalDialog, "exec", lambda dialog: shown.append(dialog) or 0
    )

    action.trigger()
    wait_until(lambda: window.queue.pending == 0)

    assert review.model.entry.id == whole.id
    joined = journal.entry(whole.id)
    assert joined.images == ("pages/p1.jpg", "pages/p2.jpg")
    assert joined.body.endswith("\n\nпродолжение\n")
    assert len(shown) == 1  # read again over both pages, kept as it is
    assert window.entries.entry_ids() == [whole.id]
    assert not review._join.isVisible()  # it has a date


class Shuffled(SimulatedDigitizer):
    """The model finds the photos given the other way round, the entry cut off."""

    def digitize(self, pages, context):
        result = super().digitize(pages, context)
        result.answer.page_order = list(range(len(pages), 0, -1))
        for read in result.answer.entries:
            read.goes_on = True
        return result


def test_the_editor_tells_what_the_model_found_of_the_pages(
    window, journal, photo, monkeypatch
):
    monkeypatch.setattr(journal, "_digitizer", lambda provider: Shuffled())
    digitized(window, photo)
    review = edit_newest(window)
    entry_id = review.model.entry.id
    # A new entry gets its photos in the order the model found
    assert journal.entry(entry_id).images == ("pages/p2.jpg", "pages/p1.jpg")
    assert [n.kind for n in review.notes.shown] == ["goes_on"]

    # Read again, the model finds them the other way round once more
    shown = []
    monkeypatch.setattr(
        editor_view.ProposalDialog, "exec", lambda dialog: shown.append(dialog) or 0
    )
    review.model.redigitize()
    wait_until(lambda: len(shown) == 1 and window.queue.pending == 0)
    assert [n.kind for n in review.notes.shown] == ["order", "goes_on"]
    assert "2, 1" in review.notes.shown[0].text

    review.notes.buttons["order"].click()

    assert journal.entry(entry_id).images == ("pages/p1.jpg", "pages/p2.jpg")
    assert review.model.entry.images == ("pages/p1.jpg", "pages/p2.jpg")
    assert not review.model.dirty  # the order is kept at once, as the pages are
    assert [n.kind for n in review.notes.shown] == ["goes_on"]

    # The page that was missing, then read again with the others
    later = photo("later.jpg", datetime(2026, 12, 8, 15, 0))
    monkeypatch.setattr(
        QFileDialog, "getOpenFileNames", lambda *a, **k: ([str(later)], "")
    )
    monkeypatch.setattr(journal, "_digitizer", lambda provider: SimulatedDigitizer())
    shown.clear()
    review.notes.buttons["goes_on"].click()
    assert review.notes.shown[0].kind == "stale"  # added since the reading
    wait_until(lambda: len(shown) == 1 and window.queue.pending == 0)

    assert journal.entry(entry_id).images[-1] == "pages/p3.jpg"
    assert review.pages._pages[-1].name == "p3.jpg"
    assert review.notes.shown == []  # read again over all three, in order


def test_a_page_moved_earlier_or_later(window, journal, photo):
    digitized(window, photo)
    (entry_id,) = window.entries.entry_ids()
    window.show_screen(Screen.ENTRIES)
    window.entry_list.select(entry_id)
    viewer = window.entry_view._original
    viewer.show_page(1)
    assert not viewer._later.isEnabled()

    viewer._earlier.click()

    assert journal.entry(entry_id).images == ("pages/p2.jpg", "pages/p1.jpg")
    wait_until(lambda: viewer._pages[0].name == "p2.jpg")
    assert viewer._current == 0  # the page moved stays shown
    assert not viewer._earlier.isEnabled() and viewer._later.isEnabled()


def chosen_first(dialog) -> int:
    """The picker answered as a person would: the first photo chosen, Добавить."""
    dialog.photos.item(0).setSelected(True)
    dialog.add.click()
    return dialog.result()


def test_a_photo_given_by_mistake_is_taken_out_in_the_editor_and_added_back(
    window, journal, photo, monkeypatch
):
    """Taken out, a photo no other entry has goes back to the inbox and the reading is
    out of date; added again from the inbox, the entry is read over its pages."""
    digitized(window, photo)
    review = edit_newest(window)
    entry_id = review.model.entry.id
    review.pages.show_page(1)
    assert not review.pages._remove.isHidden() and not review.pages._add.isHidden()

    review.pages._remove.click()

    assert journal.entry(entry_id).images == ("pages/p1.jpg",)
    assert review.pages._pages == [journal.page_path(entry_id, "pages/p1.jpg")]
    assert review.pages._current == 0  # the page before it, the last now
    assert [n.kind for n in review.notes.shown] == ["stale"]
    assert len(window.inbox_view.items()) == 1
    assert "в инбоксе" in window.statusBar().currentMessage()

    shown = []
    monkeypatch.setattr(
        editor_view.ProposalDialog, "exec", lambda dialog: shown.append(dialog) or 0
    )
    monkeypatch.setattr(photo_picker.PhotoPicker, "exec", chosen_first)
    review.pages._add.click()
    wait_until(lambda: len(shown) == 1 and window.queue.pending == 0)

    assert len(journal.entry(entry_id).images) == 2
    assert window.inbox_view.items() == []
    assert review.notes.shown == []  # read again over both


def test_the_pages_of_an_entry_are_taken_out_and_added(
    window, journal, photo, monkeypatch
):
    digitized(window, photo)
    (entry_id,) = window.entries.entry_ids()
    window.show_screen(Screen.ENTRIES)
    window.entry_list.select(entry_id)
    viewer = window.entry_view._original
    viewer.show_page(0)

    viewer._remove.click()

    assert journal.entry(entry_id).images == ("pages/p2.jpg",)
    wait_until(lambda: len(viewer._pages) == 1)
    (back,) = journal.inbox()

    later = photo("later.jpg", datetime(2026, 12, 8, 15, 0))
    monkeypatch.setattr(
        entry_view, "choose_pages", lambda parent, items, thumbs: [items[0].path, later]
    )
    body = journal.entry(entry_id).body
    viewer._add.click()

    # In the order taken: the photo back from the inbox, then the later one
    assert journal.entry(entry_id).images == (
        "pages/p2.jpg",
        "pages/p3.jpg",
        "pages/p4.jpg",
    )
    assert journal.inbox() == [] and later.is_file()
    # The text as it was: the model reads the pages when a person asks
    assert journal.entry(entry_id).body == body
    assert window.screen is Screen.ENTRIES and window.queue.pending == 0

    journal.save(replace(journal.entry(entry_id), status=Status.DIGITIZING))
    window.entry_view.show_entry(entry_id)
    assert viewer._remove.isHidden() and viewer._add.isHidden()


def tool(viewer, tip: str) -> QToolButton:
    (button,) = [b for b in viewer.findChildren(QToolButton) if b.toolTip() == tip]
    return button


def test_a_page_turned_in_the_entry_stays_turned(window, journal, photo):
    """Turned to read it, a page is kept so: in both views of the entry, the next time
    it opens, on its card in the list."""
    digitized(window, photo)
    (entry_id,) = window.entries.entry_ids()
    window.show_screen(Screen.ENTRIES)
    window.entry_list.select(entry_id)
    view = window.entry_view
    original, side = view._original, view._side_original
    original.show_page(1)

    tool(original, "Повернуть вправо").click()

    assert journal.entry(entry_id).rotation("pages/p2.jpg") == 90
    assert original.viewer.rotation == 90 and original.current == 1
    assert side.rotations == [0, 90]
    original.show_page(0)
    assert original.viewer.rotation == 0
    tool(original, "Повернуть влево").click()
    assert journal.summary(entry_id).rotation == 270  # the card's picture
    view.show_entry(None)
    view.show_entry(entry_id)
    assert original.rotations == [270, 90]
    original.show_page(1)
    assert original.viewer.rotation == 90


def test_a_page_turned_in_the_editor_keeps_what_a_person_changed(
    window, journal, photo
):
    digitized(window, photo, count=1)
    review = edit_newest(window)
    entry_id = review.model.entry.id
    review.model.edit(title="Правка")

    tool(review.pages, "Повернуть вправо").click()

    assert journal.entry(entry_id).rotation("pages/p1.jpg") == 90
    assert review.model.entry.title == "Правка" and review.model.dirty
    assert review.model.entry.rotation("pages/p1.jpg") == 90
    assert review.pages.viewer.rotation == 90


def test_old_entries_are_reached_by_scrolling_down(window, journal, monkeypatch):
    """A journal of hundreds of entries: the list reads them on as it is scrolled."""
    monkeypatch.setattr(entries_module, "PAGE", 5)
    for n in range(40):
        entry = journal.new_entry(f"Запись {n}")
        journal.save(replace(entry, date=date(2025, 1, 1) + timedelta(days=n)))
    window.journal.sync()
    window.entries.refresh()
    assert len(window.entries.entry_ids()) < 40
    bar = window.entry_list.view.verticalScrollBar()

    def scrolled_to_the_end() -> bool:
        bar.setValue(bar.maximum())
        return not window.entries.canFetchMore()

    wait_until(scrolled_to_the_end)
    assert len(set(window.entries.entry_ids())) == 40


def test_photos_to_add_are_chosen_from_the_inbox_or_from_disk(
    window, journal, photo, monkeypatch
):
    taken = datetime(2026, 12, 8, 14, 30)
    items = journal.add_to_inbox(
        [photo("a.jpg", taken), photo("b.jpg", taken, color=(9, 9, 9))]
    )
    picker = photo_picker.PhotoPicker(items, window.thumbnails, window)
    assert [i.path for i in picker.photos.photos()] == [i.path for i in items]
    assert not picker.add.isEnabled()
    picker.photos.item(1).setSelected(True)
    assert picker.add.isEnabled()
    picker.add.click()
    assert picker.result() == photo_picker.QDialog.Accepted
    assert picker.paths == [items[1].path]

    on_disk = photo("c.jpg", taken, color=(90, 9, 9))
    monkeypatch.setattr(
        QFileDialog, "getOpenFileNames", lambda *a, **k: ([str(on_disk)], "")
    )
    picker = photo_picker.PhotoPicker(items, window.thumbnails, window)
    (disk,) = [
        b for b in picker.findChildren(photo_picker.QPushButton) if "диска" in b.text()
    ]
    disk.click()
    assert picker.paths == [on_disk]
    # With nothing in the inbox, straight from disk
    assert photo_picker.choose_pages(window, [], window.thumbnails) == [on_disk]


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
