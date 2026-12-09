"""Only the people named in the bot's settings reach it: anyone else gets no answer at
all, not even a refusal (a bot's name is easy to find; it tells strangers nothing)."""

from __future__ import annotations

import logging
from collections.abc import Awaitable, Callable
from typing import Any

from aiogram import BaseMiddleware
from aiogram.dispatcher.middlewares.user_context import EVENT_FROM_USER_KEY
from aiogram.types import TelegramObject, User
from thzlab_core.application.bot import BotSetup

log = logging.getLogger("thzlab_bot.access")


class Admins(BaseMiddleware):
    """An outer middleware of updates: an update from anyone else is dropped before any
    handler sees it."""

    def __init__(self, setup: BotSetup):
        self._setup = setup

    async def __call__(
        self,
        handler: Callable[[TelegramObject, dict[str, Any]], Awaitable[Any]],
        event: TelegramObject,
        data: dict[str, Any],
    ) -> Any:
        user: User | None = data.get(EVENT_FROM_USER_KEY)
        if user is not None and self._setup.admits(user.username):
            return await handler(event, data)
        if user is not None:
            log.info(
                "ignored %s (id %d): not among the bot's people",
                f"@{user.username}" if user.username else "a user without a username",
                user.id,
            )
        return None
