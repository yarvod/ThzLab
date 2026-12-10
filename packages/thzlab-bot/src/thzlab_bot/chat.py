"""The bot in a private chat with one of its people: the photos sent gather (an album,
several messages), «Распознать» reads them together into entries of the journal,
«Убрать» throws them away. A caption under a photo is a hint for the model."""

from __future__ import annotations

import asyncio
import logging
import mimetypes
from datetime import datetime
from pathlib import Path

from aiogram import Bot, F, Router
from aiogram.enums import ChatType
from aiogram.exceptions import TelegramAPIError
from aiogram.filters import Command, CommandStart
from aiogram.types import (
    CallbackQuery,
    Document,
    Downloadable,
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    Message,
    ReplyParameters,
)
from thzlab_core.adapters.images import IMAGE_SUFFIXES
from thzlab_core.application.bot import Reading
from thzlab_core.application.errors import JournalError

from thzlab_bot.batches import Batch, Batches
from thzlab_bot.parent import Starter
from thzlab_bot.reading import Reader, Refused

READ = "read"
DROP = "drop"
# The most a bot may download from Telegram (Bot API, getFile)
DOWNLOAD_LIMIT = 20 * 1024 * 1024

HELLO = (
    "Пришлите фото страниц лабораторного журнала: одно, альбомом или несколькими "
    "сообщениями. Потом нажмите «Распознать»: модель прочтёт их вместе и сделает "
    "записи журнала «{journal}» — по одной на каждую дату на страницах; страницы дня, "
    "у которого запись уже есть, добавятся к ней.\n\n"
    "Можно прислать и фото установки, приборов, экранов: модель не читает их как "
    "страницы, а кладёт к записи отдельно. Подпись к фото — подсказка модели, "
    "например: «последние два фото — установка» или «фото установки к сегодняшней "
    "записи». Фото, отправленные файлом, приходят без сжатия: почерк на них читается "
    "лучше."
)
GOT = (
    "Фото получены. Пришлите ещё страницы или нажмите «Распознать»: модель прочтёт "
    "их вместе."
)
READING = "Читаю фото: {count}…"
DROPPED = "Фото убраны: {count}."
NOTHING = "Нечего распознавать: пришлите фото."
NOT_A_PHOTO = "Это не фото: я беру JPEG, PNG, HEIC, WebP и TIFF."
TOO_BIG = "Файл больше 20 МБ: Telegram не отдаёт боту такие. Пришлите фото поменьше."
NOT_DOWNLOADED = "Фото не скачалось из Telegram: {error}"

log = logging.getLogger("thzlab_bot.chat")


def chat_router(reader: Reader, batches: Batches, starter: Starter) -> Router:
    router = Router(name="chat")
    router.message.filter(F.chat.type == ChatType.PRIVATE)
    router.callback_query.filter(F.message.chat.type == ChatType.PRIVATE)
    buttons = InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(text="Распознать", callback_data=READ),
                InlineKeyboardButton(text="Убрать", callback_data=DROP),
            ]
        ]
    )

    @router.message(CommandStart())
    @router.message(Command("help"))
    async def hello(message: Message) -> None:
        await message.answer(HELLO.format(journal=reader.journal_name))

    @router.message(F.photo)
    async def photo(message: Message, bot: Bot) -> None:
        # Telegram keeps a photo in several sizes, the largest last
        name = sent_name(message.date, message.message_id)
        await gather(message, bot, message.photo[-1], name)

    @router.message(F.document)
    async def document(message: Message, bot: Bot) -> None:
        name = photo_name(message.document, message.message_id)
        if name is None:
            await message.answer(NOT_A_PHOTO)
        elif (message.document.file_size or 0) > DOWNLOAD_LIMIT:
            await message.answer(TOO_BIG)
        else:
            await gather(message, bot, message.document, name)

    @router.message()
    async def anything_else(message: Message) -> None:
        await message.answer(HELLO.format(journal=reader.journal_name))

    async def gather(message: Message, bot: Bot, file: Downloadable, name: str):
        chat = message.chat.id
        async with batches.lock(chat):
            batch = batches.of(chat)
            path = batch.place(name)
            try:
                await bot.download(file, destination=path)
            except TelegramAPIError as error:
                await message.answer(NOT_DOWNLOADED.format(error=error.message))
                return
            batch.add(path, message.caption or "")
            log.info("photo %s from @%s", path.name, message.from_user.username)
            if batch.status is None:
                status = await message.answer(GOT, reply_markup=buttons)
                batch.status = status.message_id

    @router.callback_query(F.data == READ)
    async def read(query: CallbackQuery, bot: Bot) -> None:
        batch = await taken(query)
        if batch is None:
            return
        chat, sender = query.message.chat.id, query.from_user.username
        count = len(batch.photos)
        await bot.edit_message_text(
            READING.format(count=count), chat_id=chat, message_id=batch.status
        )
        log.info("reading %d photo(s) from @%s", count, sender)
        starter.tell(Reading(sender, count))
        try:
            outcome = await asyncio.to_thread(reader.read, batch.photos, batch.hint)
        except JournalError as error:
            outcome = Refused(str(error))
        finally:
            batch.discard()
        event = outcome.event(sender)
        log.info("read for @%s: %s", sender, event)
        starter.tell(event)
        await bot.send_message(
            chat,
            outcome.reply(),
            reply_parameters=ReplyParameters(message_id=batch.status),
        )

    @router.callback_query(F.data == DROP)
    async def drop(query: CallbackQuery, bot: Bot) -> None:
        batch = await taken(query)
        if batch is None:
            return
        batch.discard()
        await bot.edit_message_text(
            DROPPED.format(count=len(batch.photos)),
            chat_id=query.message.chat.id,
            message_id=batch.status,
        )

    async def taken(query: CallbackQuery) -> Batch | None:
        """The chat's photos for a button pressed; None when there are none (a button
        of photos read already, or of a bot started again)."""
        async with batches.lock(query.message.chat.id):
            batch = batches.take(query.message.chat.id)
        await query.answer(None if batch else NOTHING)
        return batch

    return router


def sent_name(sent: datetime, message_id: int) -> str:
    """The name of a photo Telegram compressed: it carries no EXIF, so its name tells
    when it was sent (local time, as Telegram Desktop names photos), and its message
    keeps the photos of an album in order."""
    return f"photo_{sent.astimezone():%Y-%m-%d_%H-%M-%S}_{message_id:010d}.jpg"


def photo_name(document: Document, message_id: int) -> str | None:
    """The name a photo sent as a file is kept by: its own (it may tell when the photo
    was taken); None for a file that is no photo."""
    name = Path(document.file_name or "").name
    suffix = (
        Path(name).suffix.lower()
        or mimetypes.guess_extension(document.mime_type or "")
        or ""
    )
    if suffix not in IMAGE_SUFFIXES:
        return None
    return f"{Path(name).stem or f'photo_{message_id:010d}'}{suffix}"
