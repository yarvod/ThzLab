"""Telegram for the bot's tests: an aiogram session that answers from memory, the
people who write to the bot, and whoever started it."""

import asyncio
import io
import itertools
from collections.abc import AsyncGenerator
from datetime import datetime, timezone

from aiogram import Bot
from aiogram.client.session.base import BaseSession
from aiogram.methods import (
    AnswerCallbackQuery,
    EditMessageText,
    GetFile,
    GetMe,
    GetUpdates,
    SendMessage,
    TelegramMethod,
)
from aiogram.types import (
    CallbackQuery,
    Chat,
    Document,
    File,
    Message,
    PhotoSize,
    Update,
    User,
)
from PIL import Image

TOKEN = "123456789:" + "A" * 35
ALICE = User(id=101, is_bot=False, first_name="Alice", username="Alice_Lab")
MALLORY = User(id=666, is_bot=False, first_name="Mallory", username="mallory")
NAMELESS = User(id=777, is_bot=False, first_name="Nobody")
BOT_USER = User(id=1, is_bot=True, first_name="ThzLab", username="thzlab_test_bot")


def jpeg(shade: int = 0) -> bytes:
    out = io.BytesIO()
    Image.new("RGB", (120, 160), (250, 250 - shade, 240)).save(out, "JPEG")
    return out.getvalue()


class FakeTelegram(BaseSession):
    """Telegram for the tests: answers the bot from memory and keeps what it was asked.
    Updates come as the test puts them (`deliver`), as long polling gives them."""

    def __init__(self):
        super().__init__()
        self.requests: list[TelegramMethod] = []
        self.messages: list[tuple[SendMessage, Message]] = []  # sent, and as sent
        self.files: dict[str, bytes] = {}
        self.updates: asyncio.Queue[list[Update]] = asyncio.Queue()
        self._message_ids = itertools.count(1000)
        self._update_ids = itertools.count(1)
        self.asked = asyncio.Event()  # set on every request

    async def close(self) -> None:
        pass

    async def make_request(self, bot: Bot, method: TelegramMethod, timeout=None):
        if not isinstance(method, GetUpdates):
            self.requests.append(method)
            self.asked.set()
        match method:
            case GetMe():
                return BOT_USER
            case GetUpdates():
                return await self.updates.get()
            case GetFile():
                return File(
                    file_id=method.file_id,
                    file_unique_id=method.file_id,
                    file_path=f"files/{method.file_id}",
                )
            case SendMessage():
                message = Message(
                    message_id=next(self._message_ids),
                    date=datetime.now(timezone.utc),
                    chat=Chat(id=method.chat_id, type="private"),
                    text=method.text,
                )
                self.messages.append((method, message))
                return message
            case EditMessageText() | AnswerCallbackQuery():
                return True
        raise AssertionError(f"the bot asked Telegram for {method!r}")

    async def stream_content(
        self, url, headers=None, timeout=30, chunk_size=65536, raise_for_status=True
    ) -> AsyncGenerator[bytes, None]:
        yield self.files[url.rsplit("/", 1)[-1]]

    # What the bot told

    def sent(self, kind: type = SendMessage) -> list:
        return [r for r in self.requests if isinstance(r, kind)]

    def texts(self) -> list[str]:
        return [r.text for r in self.requests if isinstance(r, SendMessage)]

    def status(self) -> int | None:
        """The id of the last message with buttons the bot sent."""
        found = [m.message_id for r, m in self.messages if r.reply_markup is not None]
        return found[-1] if found else None

    # What people send

    def update(self, **kinds) -> Update:
        return Update(update_id=next(self._update_ids), **kinds)

    def message(self, user: User, chat_type: str = "private", **content) -> Update:
        message = Message(
            message_id=next(self._message_ids),
            date=datetime(2026, 12, 8, 14, 30, tzinfo=timezone.utc),
            chat=Chat(id=user.id, type=chat_type),
            from_user=user,
            **content,
        )
        return self.update(message=message)

    def photo(self, user: User, shade: int = 0, **content) -> Update:
        file_id = f"photo-{shade}"
        self.files[file_id] = jpeg(shade)
        sizes = [
            PhotoSize(
                file_id=f"{file_id}-small", file_unique_id="s", width=9, height=12
            ),
            PhotoSize(file_id=file_id, file_unique_id=file_id, width=120, height=160),
        ]
        return self.message(user, photo=sizes, **content)

    def document(self, user: User, name: str, mime: str, data: bytes) -> Update:
        file_id = f"doc-{name}"
        self.files[file_id] = data
        document = Document(
            file_id=file_id,
            file_unique_id=file_id,
            file_name=name,
            mime_type=mime,
            file_size=len(data),
        )
        return self.message(user, document=document)

    def press(self, user: User, data: str, status: int) -> Update:
        query = CallbackQuery(
            id=str(next(self._update_ids)),
            from_user=user,
            chat_instance="chat",
            data=data,
            message=Message(
                message_id=status,
                date=datetime.now(timezone.utc),
                chat=Chat(id=user.id, type="private"),
                text="…",
            ),
        )
        return self.update(callback_query=query)


class Told:
    """Whoever started the bot, for the tests: what it was told; `leave()` asks the bot
    to stop."""

    def __init__(self):
        self.events: list = []
        self.changed = asyncio.Event()
        self._left = asyncio.Event()

    def tell(self, event) -> None:
        self.events.append(event)
        self.changed.set()

    async def gone(self) -> None:
        await self._left.wait()

    def leave(self) -> None:
        self._left.set()


async def until(condition, event: asyncio.Event, timeout: float = 10.0) -> None:
    """Until `condition()` holds, looking again each time `event` is set."""

    async def wait() -> None:
        while not condition():
            event.clear()
            await event.wait()

    await asyncio.wait_for(wait(), timeout)
