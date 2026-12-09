"""The Telegram bot as the window's child: started over the journal, heard, stopped by
closing its stdin, started again when its settings change, cut off if it will not stop.
The bot here is a program of the tests that speaks as the real one does."""

import sys
from pathlib import Path

import pytest
from conftest import wait_until
from thzlab_core.application.bot import Read, Reading
from thzlab_core.application.errors import BotError
from thzlab_core.compose import open_bot_settings
from thzlab_gui.models import bot as bot_module
from thzlab_gui.models.bot import BotModel, BotState

FAKE = Path(__file__).with_name("fake_bot.py")
TOKEN = "123456789:" + "A" * 35


def made(tmp_path, mode: str, simulate: bool = False) -> BotModel:
    settings = open_bot_settings()
    settings.save(["alice_lab"], TOKEN)
    return BotModel(settings, [sys.executable, str(FAKE), mode], tmp_path, simulate)


@pytest.fixture
def stopped():
    """Bots the test started, never left running after it."""
    bots = []
    yield bots.append
    for bot in bots:
        bot.close()


def test_the_bot_runs_as_the_windows_child_until_asked_to_stop(
    app, tmp_path, stopped, caplog
):
    bot = made(tmp_path, "waits", simulate=True)
    stopped(bot)
    caplog.set_level("INFO", logger="thzlab_gui.bot")

    bot.start()
    assert bot.state is BotState.STARTING
    wait_until(lambda: bot.state is BotState.RUNNING)

    assert bot.username == "thzlab_test_bot"
    wait_until(lambda: "arguments" in caplog.text)
    assert f"--journal {tmp_path} --child --simulate" in caplog.text
    bot.stop()
    wait_until(lambda: bot.state is BotState.OFF)
    assert not bot.running
    assert "asked to stop" in caplog.text  # it ended as asked, not cut off


def test_what_the_bot_tells_reaches_the_window(app, tmp_path, stopped):
    bot = made(tmp_path, "reads")
    stopped(bot)
    told = []
    bot.told.connect(told.append)

    bot.start()
    wait_until(lambda: len(told) == 2)

    assert told == [
        Reading("alice_lab", 2),
        Read("alice_lab", ["2026-12-08-abcdef"]),
    ]


def test_a_bot_that_ends_by_itself_says_why(app, tmp_path):
    bot = made(tmp_path, "refused")

    bot.start()
    wait_until(lambda: bot.state is BotState.FAILED)

    assert bot.message == "Telegram refused the token: copy it from @BotFather again"


def test_a_bot_that_is_not_there_fails_to_start(app, tmp_path):
    settings = open_bot_settings()
    bot = BotModel(settings, [str(tmp_path / "no-such-bot")], tmp_path)

    bot.start()
    wait_until(lambda: bot.state is BotState.FAILED)

    assert bot.message


def test_its_settings_saved_while_it_runs_start_it_again(app, tmp_path, stopped):
    bot = made(tmp_path, "waits")
    stopped(bot)
    bot.start()
    wait_until(lambda: bot.state is BotState.RUNNING)
    first = bot._process.processId()

    bot.save("", ["alice_lab", "@Bob_Lab"])
    wait_until(
        lambda: bot.state is BotState.RUNNING and bot._process.processId() != first
    )

    assert bot.setup().admins == ("alice_lab", "bob_lab")


def test_a_bot_started_again_ends_first_then_starts(app, tmp_path, stopped):
    bot = made(tmp_path, "waits")
    stopped(bot)
    bot.restart()  # not running: it just starts
    wait_until(lambda: bot.state is BotState.RUNNING)
    first = bot._process.processId()

    bot.restart()
    assert bot.state is BotState.STOPPING and bot.restarting
    wait_until(
        lambda: bot.state is BotState.RUNNING and bot._process.processId() != first
    )

    assert not bot.restarting
    bot.stop()
    assert bot.state is BotState.STOPPING and not bot.restarting
    wait_until(lambda: bot.state is BotState.OFF)


def test_nothing_is_saved_when_a_name_or_the_token_is_not_telegrams(app, tmp_path):
    bot = made(tmp_path, "waits")

    with pytest.raises(BotError):
        bot.save("not a token", ["alice_lab", "bob_lab"])
    with pytest.raises(BotError):
        bot.save(TOKEN.replace("A", "B"), ["alice_lab", "b o b"])

    assert bot.setup().admins == ("alice_lab",)
    assert open_bot_settings().token() == TOKEN


def test_closing_the_window_cuts_off_a_bot_that_will_not_stop(
    app, tmp_path, monkeypatch
):
    monkeypatch.setattr(bot_module, "STOP_MS", 300)
    bot = made(tmp_path, "stubborn")
    bot.start()
    wait_until(lambda: bot.state is BotState.RUNNING)

    bot.close()

    assert not bot.running and bot.state is BotState.OFF


def test_a_bot_not_installed_never_starts(app, tmp_path):
    bot = BotModel(open_bot_settings(), None, tmp_path)

    bot.start()

    assert not bot.installed and not bot.can_start
    assert bot.state is BotState.OFF and not bot.running
