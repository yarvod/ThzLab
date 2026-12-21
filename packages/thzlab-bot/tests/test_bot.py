"""The bot on a journal read by the simulated model, talking to a Telegram of the tests:
only its people reach it; their photos gather and become entries when they ask."""

import asyncio
import os
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

import pytest
from aiogram import Bot
from aiogram.methods import AnswerCallbackQuery, EditMessageText
from fake_telegram import (
    ALICE,
    MALLORY,
    NAMELESS,
    TOKEN,
    FakeTelegram,
    Told,
    jpeg,
    until,
)
from thzlab_core.application.bot import (
    BotSetup,
    Read,
    Reading,
    Ready,
    decode_event,
)
from thzlab_core.compose import open_bot_settings
from thzlab_core.domain.grouping import time_in_name
from thzlab_bot import app, chat
from thzlab_bot.app import dispatcher_for, serve
from thzlab_bot.parent import Parent

SETUP = BotSetup(admins=("alice_lab",), has_token=True)


class Chat:
    """The bot's dispatcher fed one update at a time, as polling feeds it."""

    def __init__(self, journal, downloads, setup=SETUP):
        self.telegram = FakeTelegram()
        self.bot = Bot(TOKEN, session=self.telegram)
        self.told = Told()
        self.dispatcher = dispatcher_for(setup, journal, self.told, downloads)

    async def feed(self, update) -> None:
        await self.dispatcher.feed_update(self.bot, update)

    async def press(self, data: str) -> None:
        """Alice presses a button of the last message with buttons."""
        await self.feed(self.telegram.press(ALICE, data, self.telegram.status() or 1))


def run(scenario):
    return asyncio.run(scenario)


def test_strangers_get_no_answer_at_all(journal, tmp_path):
    async def scenario():
        talk = Chat(journal, tmp_path / "downloads")
        await talk.feed(talk.telegram.message(MALLORY, text="/start"))
        await talk.feed(talk.telegram.photo(MALLORY))
        await talk.feed(talk.telegram.message(NAMELESS, text="привет"))
        await talk.feed(talk.telegram.press(MALLORY, chat.READ, 1))
        return talk

    talk = run(scenario())

    assert talk.telegram.requests == []
    assert journal.inbox() == []


def test_its_people_are_known_by_username_in_any_case(journal, tmp_path):
    async def scenario():
        talk = Chat(journal, tmp_path / "downloads")
        await talk.feed(talk.telegram.message(ALICE, text="/start"))
        return talk

    talk = run(scenario())

    (hello,) = talk.telegram.texts()
    assert "Распознать" in hello and "«Тест»" in hello


def test_photos_gather_and_become_entries_when_asked(journal, tmp_path):
    async def scenario():
        talk = Chat(journal, tmp_path / "downloads")
        album = "album-1"
        await talk.feed(
            talk.telegram.photo(ALICE, 0, media_group_id=album, caption="Vb в мВ")
        )
        await talk.feed(talk.telegram.photo(ALICE, 1, media_group_id=album))
        assert len(talk.telegram.sent()) == 1  # one message for the album
        assert journal.inbox() == []  # nothing reaches the journal before asked
        status_id = talk.telegram.status()
        await talk.press(chat.READ)
        return talk, status_id

    talk, status_id = run(scenario())

    made = journal.search("status:ready")
    assert made
    assert {hit.entry.id for hit in made} == set(talk.told.events[-1].entries)
    pages = sum(len(journal.entry(hit.entry.id).images) for hit in made)
    assert pages >= 2
    assert journal.inbox() == []  # the photos moved into the entries
    reading, read = talk.told.events
    assert reading == Reading("Alice_Lab", 2)
    assert isinstance(read, Read) and not read.error
    (editing,) = talk.telegram.sent(EditMessageText)
    assert editing.message_id == status_id and editing.text == "Читаю фото: 2…"
    answer = talk.telegram.sent()[-1]
    assert answer.text.startswith(f"В журнале записей: {len(made)}.")
    assert answer.reply_parameters.message_id == status_id
    attempt = journal.attempts(made[0].entry.id)[-1]
    assert "Vb в мВ" in attempt.prompt  # the caption is the model's hint
    assert not (tmp_path / "downloads").exists() or not any(
        (tmp_path / "downloads").iterdir()
    )


def test_photos_are_read_while_the_window_looks_at_the_inbox(
    journal, tmp_path, monkeypatch
):
    """The window opens a photo as soon as it is in the inbox, and Windows lets nobody
    move or delete a file that is open."""

    def refusing(real):
        def call(source, *args, **kwargs):
            if Path(source).parent == journal.root / "inbox":
                raise PermissionError(13, "used by another process", str(source))
            return real(source, *args, **kwargs)

        return call

    monkeypatch.setattr(os, "rename", refusing(os.rename))
    monkeypatch.setattr(os, "unlink", refusing(os.unlink))

    async def scenario():
        talk = Chat(journal, tmp_path / "downloads")
        await talk.feed(talk.telegram.photo(ALICE, 0))
        await talk.feed(talk.telegram.photo(ALICE, 1))
        await talk.press(chat.READ)
        return talk

    talk = run(scenario())

    assert talk.telegram.texts()[-1].startswith("В журнале записей: ")
    assert journal.search("status:ready") and journal.inbox() == []


def test_photos_the_journal_could_not_take_are_told_of_and_may_be_sent_again(
    journal, tmp_path, monkeypatch
):
    def full(*_):
        raise OSError(28, "No space left on device")

    async def scenario():
        talk = Chat(journal, tmp_path / "downloads")
        with monkeypatch.context() as disk:
            disk.setattr("thzlab_core.adapters.files.write_atomic", full)
            await talk.feed(talk.telegram.photo(ALICE, 0))
            await talk.press(chat.READ)
        told = talk.telegram.texts()[-1]
        assert "No space left" in told and "пришлите" in told
        assert talk.told.events[-1].error
        assert list((journal.root / "entries").iterdir()) == []
        await talk.feed(talk.telegram.photo(ALICE, 0))
        await talk.press(chat.READ)
        return talk

    talk = run(scenario())

    assert talk.telegram.texts()[-1].startswith("В журнале записей: 1.")


def test_photos_thrown_away_never_reach_the_journal(journal, tmp_path):
    async def scenario():
        talk = Chat(journal, tmp_path / "downloads")
        await talk.feed(talk.telegram.photo(ALICE))
        await talk.press(chat.DROP)
        await talk.press(chat.READ)
        return talk

    talk = run(scenario())

    assert journal.inbox() == [] and journal.search("") == []
    (dropped,) = talk.telegram.sent(EditMessageText)
    assert dropped.text == "Фото убраны: 1."
    *_, nothing = talk.telegram.sent(AnswerCallbackQuery)
    assert nothing.text == chat.NOTHING  # the button of photos gone
    assert talk.told.events == []


def test_photos_the_journal_has_make_no_entry(journal, tmp_path):
    async def scenario():
        talk = Chat(journal, tmp_path / "downloads")
        for _ in range(2):
            await talk.feed(talk.telegram.photo(ALICE, 3))
            await talk.press(chat.READ)
        return talk

    talk = run(scenario())

    assert len(journal.search("")) == 1
    assert (
        talk.telegram.texts()[-1] == "Эти фото уже есть в журнале: новых записей нет."
    )


def test_a_photo_sent_as_a_file_keeps_its_name_and_other_files_are_refused(
    journal, tmp_path
):
    async def scenario():
        talk = Chat(journal, tmp_path / "downloads")
        await talk.feed(
            talk.telegram.document(
                ALICE, "IMG_20261208_143012.jpg", "image/jpeg", jpeg(5)
            )
        )
        await talk.feed(
            talk.telegram.document(ALICE, "notes.pdf", "application/pdf", b"%PDF")
        )
        await talk.press(chat.READ)
        return talk

    talk = run(scenario())

    assert chat.NOT_A_PHOTO in talk.telegram.texts()
    (hit,) = journal.search("")
    assert len(journal.entry(hit.entry.id).images) == 1


def test_a_photo_is_named_by_when_it_was_sent_as_the_journal_reads_names():
    sent = datetime(2026, 12, 8, 11, 30, 12, tzinfo=timezone.utc)

    name = chat.sent_name(sent, 42)

    assert time_in_name(name) == sent.astimezone().replace(tzinfo=None)
    assert chat.sent_name(sent, 42) < chat.sent_name(sent, 43)  # the album's order


def test_the_bot_answers_only_in_private_chats(journal, tmp_path):
    async def scenario():
        talk = Chat(journal, tmp_path / "downloads")
        await talk.feed(talk.telegram.message(ALICE, chat_type="group", text="/start"))
        return talk

    assert run(scenario()).telegram.requests == []


def test_the_bot_stops_when_whoever_started_it_is_gone(journal, tmp_path):
    async def scenario():
        telegram = FakeTelegram()
        told = Told()
        serving = asyncio.create_task(
            serve(Bot(TOKEN, session=telegram), SETUP, journal, told, tmp_path / "d")
        )
        await until(lambda: told.events, told.changed)
        assert told.events == [Ready("thzlab_test_bot")]

        telegram.updates.put_nowait([telegram.photo(ALICE)])
        await until(
            lambda: any(r.reply_markup for r in telegram.sent()), telegram.asked
        )
        telegram.updates.put_nowait(
            [telegram.press(ALICE, chat.READ, telegram.status())]
        )
        await until(lambda: len(told.events) == 3, told.changed)

        told.leave()
        await asyncio.wait_for(serving, 10)
        return told

    told = run(scenario())

    assert isinstance(told.events[-1], Read) and told.events[-1].entries


def test_the_window_hears_events_and_stops_the_bot_by_closing_its_stdin():
    reading, writing = os.pipe()
    out_read, out_write = os.pipe()

    async def scenario():
        with open(reading, "rb") as stdin, open(out_write, "wb") as stdout:
            parent = Parent(stdin, stdout)
            parent.tell(Ready("thzlab_test_bot"))
            gone = asyncio.create_task(parent.gone())
            await asyncio.sleep(0)
            assert not gone.done()
            os.close(writing)  # the window closes the bot's stdin
            await asyncio.wait_for(gone, 10)

    run(scenario())

    with open(out_read, "rb") as told:
        assert decode_event(told.readline()) == Ready("thzlab_test_bot")


def test_the_bot_will_not_start_without_a_token_or_its_people(journal, capsys):
    settings = open_bot_settings()

    assert app.main(["--journal", str(journal.root)]) == 1
    assert "no token" in capsys.readouterr().err

    settings.set_token(TOKEN)
    assert app.main(["--journal", str(journal.root)]) == 1
    assert "talks to nobody" in capsys.readouterr().err


def test_the_window_starts_it_as_a_module(journal, tmp_path):
    # Its own process knows no keys of the tests: a keyring that has none
    env = {
        **os.environ,
        "PYTHON_KEYRING_BACKEND": "keyring.backends.null.Keyring",
        "THZLAB_CONFIG_DIR": str(tmp_path / "config"),
    }
    done = subprocess.run(
        [sys.executable, "-m", "thzlab_bot", "--child", "--journal", str(journal.root)],
        env=env,
        capture_output=True,
        text=True,
        timeout=60,
        stdin=subprocess.DEVNULL,
    )

    assert done.returncode == 1
    assert done.stderr.startswith("thzlab-bot: the bot has no token")
    assert done.stdout == ""


@pytest.mark.parametrize(
    "name, mime, kept",
    [
        ("IMG_1234.HEIC", "image/heic", "IMG_1234.heic"),
        ("", "image/jpeg", "photo_0000000042.jpg"),
        ("scan.tiff", "image/tiff", "scan.tiff"),
        ("../x/evil.png", "image/png", "evil.png"),
        ("notes.txt", "text/plain", None),
    ],
)
def test_names_of_photos_sent_as_files(name, mime, kept):
    from aiogram.types import Document

    document = Document(
        file_id="f", file_unique_id="f", file_name=name or None, mime_type=mime
    )
    assert chat.photo_name(document, 42) == kept
