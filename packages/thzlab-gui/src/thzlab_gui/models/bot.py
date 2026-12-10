"""The person's Telegram bot for the window: its settings, and its process, a child of
the window over the open journal, started and stopped here.

The bot is a program of its own (`thzlab_bot`, on aiogram): the window starts it by its
command and never imports it. It writes into the journal as any other process does, so
the entries it reads come to the window as the journal's changes. What it tells (ready,
reading, read) comes as JSON lines on its stdout; its log, on stderr, goes to the
program's log. Closing its stdin asks it to stop: it ends the readings it started and
exits. Its stdin closes as well when the window is gone, however that ends, so the bot
never outlives it.
"""

from __future__ import annotations

import enum
import logging
from collections.abc import Sequence
from pathlib import Path

from PySide6.QtCore import QObject, QProcess, Signal
from thzlab_core.application.bot import (
    BotEvent,
    BotSettings,
    BotSetup,
    Ready,
    decode_event,
)
from thzlab_core.application.errors import BotError

# Closing the window, how long the bot has to end its readings before it is cut off;
# an entry cut off stays `digitizing` and the window offers to read it again
STOP_MS = 10_000
log = logging.getLogger("thzlab_gui.bot")


class BotState(enum.Enum):
    OFF = "off"  # not started, or stopped
    STARTING = "starting"  # started; Telegram has not taken its token yet
    RUNNING = "running"
    STOPPING = (
        "stopping"  # asked to end: it ends the readings it started (`restarting`)
    )
    FAILED = "failed"  # it did not start, or ended by itself: `message` says why


class _Lines:
    """Bytes of a pipe as they come, given back as whole lines."""

    def __init__(self):
        self._rest = b""

    def feed(self, data: bytes) -> list[str]:
        *lines, self._rest = (self._rest + data).split(b"\n")
        return [line.decode("utf-8", "replace").rstrip("\r") for line in lines]


class BotModel(QObject):
    changed = Signal()  # its settings or its state
    told = Signal(object)  # Reading, Read: photos went to the model, what came of it

    def __init__(
        self,
        settings: BotSettings,
        command: list[str] | None,
        journal: Path,
        simulate: bool = False,
        parent: QObject | None = None,
    ):
        super().__init__(parent)
        self._settings = settings
        self._command = command
        self._journal = journal
        self._simulate = simulate
        self.state = BotState.OFF
        self.username = ""  # the bot's own, once Telegram took its token
        self.message = ""  # why it failed
        self._again = False  # start it again as it ends
        self._out, self._err = _Lines(), _Lines()
        self._last_said = ""
        self._process = QProcess(self)
        self._process.readyReadStandardOutput.connect(self._heard)
        self._process.readyReadStandardError.connect(self._logged)
        self._process.errorOccurred.connect(self._error)
        self._process.finished.connect(self._ended)

    # Its settings

    @property
    def installed(self) -> bool:
        return self._command is not None

    def setup(self) -> BotSetup:
        return self._settings.setup()

    @property
    def can_start(self) -> bool:
        return self.installed and self.setup().ready

    def save(self, token: str, admins: Sequence[str]) -> BotSetup:
        """A token typed (empty keeps the one saved) and the people it talks to; a
        running bot starts again with them. Raises BotError for either not Telegram's
        (nothing is saved then)."""
        before = self._settings.setup()
        setup = self._settings.save(admins, token)
        if (token.strip() or setup != before) and self.running:
            self.restart()
        self.changed.emit()
        return setup

    def forget_token(self) -> None:
        self._settings.forget_token()
        self.stop()
        self.changed.emit()

    # Its process

    @property
    def running(self) -> bool:
        return self._process.state() != QProcess.NotRunning

    @property
    def restarting(self) -> bool:
        """Asked to end so as to start again."""
        return self._again

    def start(self) -> None:
        if self.running or self._command is None:
            return
        program, *arguments = self._command
        arguments += ["--journal", str(self._journal), "--child"]
        if self._simulate:
            arguments.append("--simulate")
        self.username = self.message = self._last_said = ""
        self._out, self._err = _Lines(), _Lines()
        self._set(BotState.STARTING)
        log.info("starting the Telegram bot: %s", " ".join([program, *arguments]))
        self._process.start(program, arguments)

    def stop(self) -> None:
        """Asks the bot to stop: it ends the readings it started, then exits."""
        self._ask_to_end(again=False)

    def restart(self) -> None:
        """A running bot ends its readings and starts again; one not running starts."""
        if self.running:
            self._ask_to_end(again=True)
        else:
            self.start()

    def close(self) -> None:
        """The window closes: the bot has STOP_MS to end, then it is cut off."""
        self.stop()
        if self.running and not self._process.waitForFinished(STOP_MS):
            log.warning("the Telegram bot did not stop in time: cut off")
            self._process.kill()
            self._process.waitForFinished()

    # Inside

    def _ask_to_end(self, again: bool) -> None:
        self._again = again
        if self.running:
            self._process.closeWriteChannel()
            self._set(BotState.STOPPING)

    def _set(self, state: BotState) -> None:
        self.state = state
        self.changed.emit()

    def _heard(self) -> None:
        data = bytes(self._process.readAllStandardOutput())
        for line in self._out.feed(data):
            if not line.strip():
                continue
            try:
                event = decode_event(line)
            except BotError:
                log.warning("the Telegram bot said: %s", line)
                continue
            self._event(event)

    def _event(self, event: BotEvent) -> None:
        if isinstance(event, Ready):
            self.username = event.username
            log.info("the Telegram bot answers as @%s", event.username)
            self._set(BotState.RUNNING)
        else:
            self.told.emit(event)

    def _logged(self) -> None:
        for line in self._err.feed(bytes(self._process.readAllStandardError())):
            if line.strip():
                self._last_said = line.strip()
                log.info("bot: %s", line)

    def _error(self, error: QProcess.ProcessError) -> None:
        if error == QProcess.FailedToStart:
            self.message = self._process.errorString()
            log.warning("the Telegram bot did not start: %s", self.message)
            self._set(BotState.FAILED)

    def _ended(self, code: int, status: QProcess.ExitStatus) -> None:
        self._logged()  # what it said last, before the pipe closed
        if self._again:
            self._again = False
            self.start()
        elif self.state is BotState.STOPPING or (
            code == 0 and status == QProcess.NormalExit
        ):
            log.info("the Telegram bot stopped")
            self._set(BotState.OFF)
        elif self.state is not BotState.FAILED:
            self.message = self._last_said.removeprefix("thzlab-bot: ") or (
                f"it ended with code {code}"
            )
            log.warning("the Telegram bot ended: %s", self.message)
            self._set(BotState.FAILED)
