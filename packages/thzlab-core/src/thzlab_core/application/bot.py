"""The person's Telegram bot: its token (in the system's keyring, never in a file), the
people it talks to (Telegram usernames: anyone else gets no answer at all), and what
its process tells the program that started it.

Like the model servers, the bot belongs to the person, not to a journal: `bot.toml` in
the program's settings. It writes into the journal it is started over. The window, the
command line and the bot itself are clients of these settings; the bot's process tells
the window what happens in the events below, one JSON line each on its stdout.
"""

from __future__ import annotations

import re
from collections.abc import Iterable
from dataclasses import dataclass
from typing import Protocol

import msgspec

from thzlab_core.application.errors import BotError
from thzlab_core.application.providers import Keys

TOKEN = "telegram"  # the token's name among the bot's keys
# A token as @BotFather gives it: the bot's number, a colon, its secret
_TOKEN = re.compile(r"\d+:[A-Za-z0-9_-]{30,}")
# A username as Telegram allows it: a letter, then letters, digits and underscores,
# 4–32 in all (Telegram compares them regardless of case)
_USERNAME = re.compile(r"[a-z][a-z0-9_]{3,31}")
_LINKS = ("https://t.me/", "http://t.me/", "t.me/")


def username(text: str) -> str:
    """A Telegram username as the bot compares it: without `@` or a t.me link, in lower
    case. Raises BotError for one Telegram would not allow."""
    name = text.strip()
    for link in _LINKS:
        name = name.removeprefix(link)
    name = name.removeprefix("@").lower()
    if not _USERNAME.fullmatch(name):
        raise BotError(
            f"{text.strip()!r} is not a Telegram username: "
            "4–32 letters, digits and _, a letter first"
        )
    return name


@dataclass(frozen=True)
class BotSetup:
    """What the bot is set up with, its token aside."""

    admins: tuple[str, ...] = ()  # the people it talks to, as `username` spells them
    has_token: bool = False

    @property
    def ready(self) -> bool:
        """A token, and someone to talk to."""
        return self.has_token and bool(self.admins)

    def admits(self, name: str | None) -> bool:
        """Whether the bot talks to the Telegram user of this username (None: one who
        has no username)."""
        return name is not None and name.lower() in self.admins


class AdminStore(Protocol):
    def load(self) -> tuple[str, ...]:
        """The usernames of the people the bot talks to."""

    def save(self, admins: tuple[str, ...]) -> None:
        ...


class BotSettings:
    """The bot's token and the people it talks to, as a person sets them."""

    def __init__(self, store: AdminStore, keys: Keys):
        self._store = store
        self._keys = keys

    def setup(self) -> BotSetup:
        return BotSetup(self._store.load(), self._keys.get(TOKEN) is not None)

    def token(self) -> str:
        token = self._keys.get(TOKEN)
        if token is None:
            raise BotError(
                "the bot has no token: ask @BotFather for one and set it in "
                "Settings → Telegram or with `thzlab bot token`"
            )
        return token

    def set_token(self, token: str) -> BotSetup:
        self._keys.set(TOKEN, _token(token))
        return self.setup()

    def forget_token(self) -> BotSetup:
        self._keys.delete(TOKEN)
        return self.setup()

    def set_admins(self, names: Iterable[str]) -> BotSetup:
        """The people the bot talks to, in this order, each once."""
        self._store.save(_admins(names))
        return self.setup()

    def save(self, names: Iterable[str], token: str = "") -> BotSetup:
        """The people it talks to, and a token when one is typed (empty keeps the one
        saved): both are checked before either is saved."""
        admins = _admins(names)
        typed = _token(token) if token.strip() else None
        self._store.save(admins)
        if typed is not None:
            self._keys.set(TOKEN, typed)
        return self.setup()


def _token(text: str) -> str:
    token = text.strip()
    if not _TOKEN.fullmatch(token):
        raise BotError(
            "this is not a bot's token: @BotFather gives it as 123456789:AAH…"
        )
    return token


def _admins(names: Iterable[str]) -> tuple[str, ...]:
    return tuple(dict.fromkeys(username(name) for name in names))


# What the bot's process tells the program that started it


class Ready(msgspec.Struct, tag="ready"):
    """Telegram took the token: the bot answers as @username."""

    username: str


class Reading(msgspec.Struct, tag="reading"):
    """Photos someone sent went to the model."""

    sender: str
    photos: int


class Read(msgspec.Struct, tag="read"):
    """What came of them: the entries read into the journal, or why none was."""

    sender: str
    entries: list[str] = msgspec.field(default_factory=list)  # their ids
    error: str = ""


BotEvent = Ready | Reading | Read


def encode_event(event: BotEvent) -> bytes:
    """An event as one line."""
    return msgspec.json.encode(event) + b"\n"


def decode_event(line: bytes | str) -> BotEvent:
    """The event of a line; raises BotError for a line that is none."""
    try:
        return msgspec.json.decode(line, type=BotEvent)
    except msgspec.DecodeError as error:
        raise BotError(f"not an event of the bot: {error}") from error
