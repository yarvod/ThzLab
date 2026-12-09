"""Who started the bot: the window, which hears what happens and stops it by closing
its stdin, or nobody (a terminal, a service), stopped by Ctrl+C or SIGTERM."""

from __future__ import annotations

import asyncio
import threading
from typing import BinaryIO, Protocol

from thzlab_core.application.bot import BotEvent, encode_event


class Starter(Protocol):
    def tell(self, event: BotEvent) -> None:
        """What happened, for whoever started the bot."""

    async def gone(self) -> None:
        """Returns when whoever started the bot wants it to stop."""


class Parent:
    """The window that started the bot as its child: events go to it as JSON lines on
    stdout; stdin closing means it wants the bot to stop, or is gone (a pipe closes
    with its process, however it ends)."""

    def __init__(self, stdin: BinaryIO, stdout: BinaryIO):
        self._stdin = stdin
        self._stdout = stdout

    def tell(self, event: BotEvent) -> None:
        self._stdout.write(encode_event(event))
        self._stdout.flush()

    async def gone(self) -> None:
        loop = asyncio.get_running_loop()
        closed = loop.create_future()

        def wait() -> None:
            self._stdin.read()  # the window writes nothing: this ends as stdin closes
            if not loop.is_closed():
                loop.call_soon_threadsafe(_settle, closed)

        # A daemon thread: a blocking read cannot be cancelled, and the default
        # executor's threads are waited for as the loop ends
        threading.Thread(target=wait, name="thzlab-bot-parent", daemon=True).start()
        await closed


class Alone:
    """Started from a terminal or as a service: nobody to tell."""

    def tell(self, event: BotEvent) -> None:
        pass

    async def gone(self) -> None:
        await asyncio.get_running_loop().create_future()  # never: a signal stops it


def _settle(future: asyncio.Future) -> None:
    if not future.done():
        future.set_result(None)
