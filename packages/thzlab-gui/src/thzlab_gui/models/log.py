"""The program's log for the window: what the core (what goes to the model, what it
answers, what failed) and the window tell `logging`, written to the program's log file
and told line by line as it comes, the last lines kept to be shown."""

from __future__ import annotations

import logging
import logging.handlers
from collections import deque
from pathlib import Path

from PySide6.QtCore import QObject, Signal

KEPT = 2000  # lines kept to be shown
FILE_SIZE = 2_000_000  # bytes of a log file before it is rotated
FILES_KEPT = 3
LOGGERS = ("thzlab_core", "thzlab_gui")
FORMAT = "%(asctime)s %(levelname)s %(name)s: %(message)s"


class _Teller(logging.Handler):
    """Hands each record to the log book; any thread may log, the signal reaches the
    window's thread queued."""

    def __init__(self, book: "LogBook"):
        super().__init__()
        self._book = book

    def emit(self, record: logging.LogRecord) -> None:
        text = self.format(record)
        self._book.lines.append(text)
        self._book.line.emit(text)


class LogBook(QObject):
    line = Signal(str)

    def __init__(self, file: Path | None, parent: QObject | None = None):
        super().__init__(parent)
        self.file = file
        self.lines: deque[str] = deque(maxlen=KEPT)
        formatter = logging.Formatter(FORMAT)
        self._handlers: list[logging.Handler] = [_Teller(self)]
        if file is not None:
            file.parent.mkdir(parents=True, exist_ok=True)
            self.lines.extend(_last_lines(file, KEPT))
            self._handlers.append(
                logging.handlers.RotatingFileHandler(
                    file, maxBytes=FILE_SIZE, backupCount=FILES_KEPT, encoding="utf-8"
                )
            )
        for handler in self._handlers:
            handler.setFormatter(formatter)
        for name in LOGGERS:
            logger = logging.getLogger(name)
            logger.setLevel(logging.INFO)
            for handler in self._handlers:
                logger.addHandler(handler)

    def close(self) -> None:
        for name in LOGGERS:
            for handler in self._handlers:
                logging.getLogger(name).removeHandler(handler)
        for handler in self._handlers:
            handler.close()


def _last_lines(file: Path, count: int) -> list[str]:
    if not file.is_file():
        return []
    with file.open(encoding="utf-8", errors="replace") as text:
        return [line.rstrip("\n") for line in deque(text, maxlen=count)]
