"""`thzlab-bot`: the person's Telegram bot over a journal. Photos sent to it become
entries of the journal, read by the model as the window reads them; it talks only to
the people named in its settings and answers nobody else.

    thzlab-bot [--journal FOLDER] [--simulate] [-v] [--child]

Its token and its people: the window's Settings → Telegram, or `thzlab bot`. The
journal: --journal, else $THZLAB_JOURNAL, else the one this folder is in. --simulate
reads pages with a model that answers at once, without a network. --child: run as the
window's child, telling it what happens as JSON lines on stdout and stopping as stdin
closes (the window closed it, or is gone); alone, Ctrl+C or SIGTERM stops it.
"""

from __future__ import annotations

import argparse
import asyncio
import logging
import os
import sys
import tempfile
from collections.abc import Sequence
from contextlib import suppress
from pathlib import Path

from aiogram import Bot, Dispatcher
from aiogram.exceptions import TelegramNetworkError, TelegramUnauthorizedError
from thzlab_core.application.bot import BotSetup, Ready
from thzlab_core.application.errors import BotError, JournalError
from thzlab_core.application.journal import Journal
from thzlab_core.compose import find_journal, open_bot_settings, open_journal

from thzlab_bot.access import Admins
from thzlab_bot.batches import Batches
from thzlab_bot.chat import chat_router
from thzlab_bot.parent import Alone, Parent, Starter
from thzlab_bot.reading import Reader

JOURNAL_VARIABLE = "THZLAB_JOURNAL"
# Stopping, the bot waits this long for the readings it started (a model reads eight
# photos in a minute or two, many photos in parts); what still reads then is cut off
READINGS_ON_STOP = 600
FORMAT = "%(levelname)s %(name)s: %(message)s"

log = logging.getLogger("thzlab_bot")


def parse_args(argv: Sequence[str] | None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        prog="thzlab-bot", description=__doc__.split("\n\n")[0]
    )
    parser.add_argument("--journal", type=Path, help="the journal's folder")
    parser.add_argument(
        "--simulate",
        action="store_true",
        help="read pages with a simulated model (no network to the model)",
    )
    parser.add_argument(
        "-v",
        "--verbose",
        action="store_true",
        help="tell what goes to the model and to Telegram (stderr)",
    )
    parser.add_argument(
        "--child",
        action="store_true",
        help="the window's child: events on stdout, stop when stdin closes",
    )
    return parser.parse_args(argv)


def main(argv: Sequence[str] | None = None) -> int:
    # Windows gives a pipe its ANSI code page: what the bot tells goes as UTF-8
    for stream in (sys.stdout, sys.stderr):
        stream.reconfigure(encoding="utf-8")
    args = parse_args(argv)
    logging.basicConfig(
        level=logging.INFO if args.verbose else logging.WARNING,
        format=FORMAT,
        stream=sys.stderr,
    )
    log.setLevel(logging.INFO)
    try:
        settings = open_bot_settings()
        token, setup = settings.token(), settings.setup()
        if not setup.admins:
            raise BotError(
                "the bot talks to nobody: name its people (Telegram usernames) in "
                "Settings → Telegram or with `thzlab bot admins`"
            )
        journal = open_journal(_journal_folder(args), simulate=args.simulate)
    except JournalError as error:
        print(f"thzlab-bot: {error}", file=sys.stderr)
        return 1
    starter = Parent(sys.stdin.buffer, sys.stdout.buffer) if args.child else Alone()
    try:
        with tempfile.TemporaryDirectory(prefix="thzlab-bot-") as downloads:
            # The bot's HTTP session opens with its first request, inside the loop
            asyncio.run(serve(Bot(token), setup, journal, starter, Path(downloads)))
    except TelegramUnauthorizedError:
        print(
            "thzlab-bot: Telegram refused the token: copy it from @BotFather again",
            file=sys.stderr,
        )
        return 1
    except TelegramNetworkError as error:
        print(f"thzlab-bot: Telegram cannot be reached: {error}", file=sys.stderr)
        return 1
    except KeyboardInterrupt:  # Windows: asyncio installs no signal handlers there
        return 130
    finally:
        journal.close()
    return 0


async def serve(
    bot: Bot, setup: BotSetup, journal: Journal, starter: Starter, downloads: Path
) -> None:
    """Answer Telegram as `bot` until whoever started it wants it to stop; its session
    is closed then."""
    async with bot:
        me = await bot.get_me()  # TelegramUnauthorizedError for a token not taken
        dispatcher = dispatcher_for(setup, journal, starter, downloads)
        watching: list[asyncio.Task] = []

        async def watch(dispatcher: Dispatcher) -> None:
            # Started with polling: stop_polling is refused before polling runs
            watching.append(asyncio.create_task(_stop_when_gone(starter, dispatcher)))

        dispatcher.startup.register(watch)
        log.info(
            "@%s answers %s, its photos go to %s",
            me.username,
            ", ".join(f"@{name}" for name in setup.admins),
            journal.root,
        )
        starter.tell(Ready(me.username or ""))
        await dispatcher.start_polling(
            bot,
            handle_signals=True,
            close_bot_session=False,
            tasks_shutdown_timeout=READINGS_ON_STOP,
        )
        for task in watching:  # stopped by a signal: whoever started it is not gone
            task.cancel()
            with suppress(asyncio.CancelledError):
                await task


def dispatcher_for(
    setup: BotSetup, journal: Journal, starter: Starter, downloads: Path
) -> Dispatcher:
    """What the bot answers, and only to its people."""
    dispatcher = Dispatcher()
    dispatcher.update.outer_middleware(Admins(setup))
    dispatcher.include_router(chat_router(Reader(journal), Batches(downloads), starter))
    return dispatcher


async def _stop_when_gone(starter: Starter, dispatcher: Dispatcher) -> None:
    await starter.gone()
    log.info("asked to stop")
    await dispatcher.stop_polling()


def _journal_folder(args: argparse.Namespace) -> Path:
    folder = args.journal or os.environ.get(JOURNAL_VARIABLE) or find_journal()
    if folder is None:
        raise JournalError(
            "no journal here: name one with --journal or $THZLAB_JOURNAL"
        )
    return Path(folder)
