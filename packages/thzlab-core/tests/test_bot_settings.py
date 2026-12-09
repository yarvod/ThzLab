"""The Telegram bot's settings: its people by username as Telegram compares them, its
token in the keyring and never in a file, both checked before either is saved; and the
events its process tells the window."""

import pytest

from thzlab_core.adapters.config import BotFile
from thzlab_core.application.bot import (
    TOKEN,
    BotSettings,
    BotSetup,
    Read,
    Reading,
    Ready,
    decode_event,
    encode_event,
    username,
)
from thzlab_core.application.errors import BotError

BOT_TOKEN = "123456789:AAH" + "x" * 32


@pytest.fixture
def bot(tmp_path, keys):
    return BotSettings(BotFile(tmp_path), keys)


@pytest.mark.parametrize(
    "typed",
    [
        "alice_lab",
        "@Alice_Lab",
        "  @alice_lab ",
        "https://t.me/Alice_Lab",
        "t.me/alice_lab",
    ],
)
def test_a_username_as_the_bot_compares_it(typed):
    assert username(typed) == "alice_lab"


@pytest.mark.parametrize(
    "typed", ["", "@", "bob", "1alice", "alice lab", "алиса", "a" * 33]
)
def test_names_telegram_would_not_allow(typed):
    with pytest.raises(BotError):
        username(typed)


def test_the_bot_talks_only_to_its_people_whatever_the_case():
    setup = BotSetup(admins=("alice_lab",), has_token=True)

    assert setup.admits("alice_lab") and setup.admits("Alice_Lab")
    assert not setup.admits("mallory") and not setup.admits(None)
    assert setup.ready
    assert not BotSetup(admins=("alice_lab",)).ready  # no token
    assert not BotSetup(has_token=True).ready  # nobody to talk to


def test_its_token_goes_to_the_keyring_and_its_people_to_the_file(tmp_path, bot, keys):
    setup = bot.save(["@Alice_Lab", "bob_lab", "alice_lab"], BOT_TOKEN)

    assert setup == BotSetup(admins=("alice_lab", "bob_lab"), has_token=True)
    assert bot.token() == BOT_TOKEN
    text = (tmp_path / "bot.toml").read_text(encoding="utf-8")
    assert "alice_lab" in text and BOT_TOKEN not in text
    assert keys.get(TOKEN) == BOT_TOKEN
    assert BotSettings(BotFile(tmp_path), keys).setup() == setup  # read again


def test_an_empty_token_keeps_the_one_saved(bot):
    bot.save(["alice_lab"], BOT_TOKEN)

    bot.save(["alice_lab", "bob_lab"], "  ")

    assert bot.token() == BOT_TOKEN


def test_nothing_is_saved_when_a_name_or_the_token_is_not_telegrams(bot):
    bot.save(["alice_lab"], BOT_TOKEN)

    with pytest.raises(BotError, match="not a bot's token"):
        bot.save(["bob_lab"], "123:short")
    with pytest.raises(BotError, match="not a Telegram username"):
        bot.save(["bob lab"], "987654321:" + "B" * 35)

    assert bot.setup().admins == ("alice_lab",)
    assert bot.token() == BOT_TOKEN


def test_a_bot_without_a_token_says_where_to_get_one(bot):
    with pytest.raises(BotError, match="@BotFather"):
        bot.token()
    bot.set_token(BOT_TOKEN)
    assert bot.forget_token() == BotSetup()


def test_the_events_of_its_process_go_as_lines_and_come_back():
    events = [
        Ready("thzlab_lab_bot"),
        Reading("alice_lab", 3),
        Read("alice_lab", ["2026-12-08-7f3a9c", "2026-12-08-0b1c2d"]),
        Read("alice_lab", error="the journal has these photos already"),
    ]

    lines = [encode_event(event) for event in events]

    assert all(line.endswith(b"\n") and line.count(b"\n") == 1 for line in lines)
    assert [decode_event(line) for line in lines] == events
    with pytest.raises(BotError):
        decode_event("INFO thzlab_bot: something else")
