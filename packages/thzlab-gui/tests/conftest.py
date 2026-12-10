import gc
import itertools
import os
import sys
import time
from datetime import datetime
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import keyring  # noqa: E402
import keyring.backend  # noqa: E402
import pytest  # noqa: E402
from PIL import Image  # noqa: E402
from PySide6.QtCore import QCoreApplication, QEvent, QSettings  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402
from thzlab_core.adapters.simulated import SimulatedDigitizer  # noqa: E402

sys.path.insert(0, str(Path(__file__).parent))

EXIF_IFD = 0x8769
DATETIME_ORIGINAL = 36867


class MemoryKeyring(keyring.backend.KeyringBackend):
    """Keys of model servers kept in the tests, never in the system's keyring."""

    priority = 1

    def __init__(self):
        super().__init__()
        self.keys = {}

    def get_password(self, service, username):
        return self.keys.get((service, username))

    def set_password(self, service, username, password):
        self.keys[(service, username)] = password

    def delete_password(self, service, username):
        self.keys.pop((service, username), None)


@pytest.fixture(scope="session")
def app():
    application = QApplication.instance() or QApplication([])
    from thzlab_gui import theme

    theme.apply(application)
    yield application
    # What the program does as its event loop ends (the tests run none): qtawesome's
    # icons are freed before the application, never after it at Python's exit
    application.aboutToQuit.emit()


@pytest.fixture(autouse=True)
def freed(app):
    """Frees what a test deleted, after it: Qt deletes a closed window (`deleteLater`)
    only in an event loop, and the tests run none; then the collector frees the Python
    side of deleted widgets, held in cycles through their signals."""
    yield
    app.sendPostedEvents(None, QEvent.DeferredDelete)
    gc.collect()


@pytest.fixture(autouse=True)
def isolated(tmp_path, monkeypatch):
    """Settings, model servers and keys of the tests, never the person's."""
    QSettings.setPath(QSettings.IniFormat, QSettings.UserScope, str(tmp_path / "qt"))
    monkeypatch.setenv("THZLAB_CONFIG_DIR", str(tmp_path / "config"))
    monkeypatch.delenv("THZLAB_JOURNAL", raising=False)
    previous = keyring.get_keyring()
    keyring.set_keyring(MemoryKeyring())
    yield
    keyring.set_keyring(previous)


@pytest.fixture
def journal(tmp_path):
    from thzlab_core.compose import init_journal

    opened = init_journal(tmp_path / "journal", "Тест", simulate=True)
    yield opened
    opened.close()


@pytest.fixture
def photo(tmp_path):
    """A JPEG as a phone makes it, with the time it was taken."""
    folder = tmp_path / "camera"
    folder.mkdir()

    def make(name: str, taken: datetime, color=(250, 248, 240)) -> Path:
        image = Image.new("RGB", (400, 300), color)
        exif = Image.Exif()
        exif.get_ifd(EXIF_IFD)[DATETIME_ORIGINAL] = f"{taken:%Y:%m:%d %H:%M:%S}"
        path = folder / name
        image.save(path, exif=exif)
        return path

    return make


def wait_until(condition, timeout: float = 10.0) -> None:
    """Let Qt deliver what workers tell until `condition()` holds."""
    deadline = time.monotonic() + timeout
    while not condition():
        if time.monotonic() > deadline:
            raise AssertionError("the condition did not come true")
        QCoreApplication.processEvents()
        QCoreApplication.sendPostedEvents()


class NewDays(SimulatedDigitizer):
    """The simulated model, every reading of a day of its own from 8 December on: the
    readings of one day would join one entry."""

    def __init__(self):
        super().__init__()
        self._days = itertools.count(8)

    def digitize(self, pages, context):
        result = super().digitize(pages, context)
        result.answer.entries[0].date = f"2026-12-{next(self._days):02d}"
        return result
