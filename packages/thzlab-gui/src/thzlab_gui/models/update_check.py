"""Checking GitHub for a newer ThzLab and downloading it, in the background
(thzlab_gui.updates does the work)."""

from __future__ import annotations

import tempfile
from pathlib import Path

import requests
from PySide6.QtCore import QObject, QRunnable, QThreadPool, Signal

from thzlab_gui import updates
from thzlab_gui.updates import DOWNLOAD_PREFIX, Release, UpdateError
from thzlab_gui.version import __version__


class _Signals(QObject):
    checked = Signal(object, str)  # Release or None, error ("" when none)
    progress = Signal(int, int)
    downloaded = Signal(object, str)  # the unpacked folder or None, error


class _Check(QRunnable):
    def __init__(self, signals: _Signals, prereleases: bool, http):
        super().__init__()
        self._signals, self._prereleases, self._http = signals, prereleases, http

    def run(self) -> None:
        try:
            found = updates.check(__version__, self._prereleases, self._http)
        except UpdateError as error:
            self._signals.checked.emit(None, str(error))
            return
        self._signals.checked.emit(found, "")


class _Download(QRunnable):
    def __init__(self, signals: _Signals, release: Release, cancelled, http):
        super().__init__()
        self._signals, self._release = signals, release
        self._cancelled, self._http = cancelled, http

    def run(self) -> None:
        folder = Path(tempfile.mkdtemp(prefix=DOWNLOAD_PREFIX))
        try:
            source = updates.download(
                self._release,
                folder,
                self._signals.progress.emit,
                self._cancelled,
                self._http,
            )
        except UpdateError as error:
            self._signals.downloaded.emit(None, str(error))
            return
        self._signals.downloaded.emit(source, "")


class UpdateCheck(QObject):
    """`found(Release)` when there is a newer one, `latest()` when this is it,
    `failed(str)` when GitHub could not tell; then `download`."""

    found = Signal(object)
    latest = Signal()
    failed = Signal(str)
    progress = Signal(int, int)
    downloaded = Signal(object)  # the unpacked folder
    download_failed = Signal(str)

    def __init__(self, http=requests, parent: QObject | None = None):
        super().__init__(parent)
        self._http = http
        self._pool = QThreadPool(self)
        self._pool.setMaxThreadCount(1)
        self._signals = _Signals(self)
        self._signals.checked.connect(self._checked)
        self._signals.progress.connect(self.progress)
        self._signals.downloaded.connect(self._downloaded)
        self._cancelled = False

    @property
    def can_install(self) -> bool:
        return updates.can_self_update()

    def check(self, prereleases: bool) -> None:
        self._pool.start(_Check(self._signals, prereleases, self._http))

    def download(self, release: Release) -> None:
        self._cancelled = False
        self._pool.start(
            _Download(self._signals, release, lambda: self._cancelled, self._http)
        )

    def cancel(self) -> None:
        self._cancelled = True

    def install(self, source: Path) -> None:
        """Start the updater; the window quits right after."""
        updates.launch_updater(source)

    def wait(self) -> None:
        self._pool.waitForDone()

    def _checked(self, release, error: str) -> None:
        if error:
            self.failed.emit(error)
        elif release is None:
            self.latest.emit()
        else:
            self.found.emit(release)

    def _downloaded(self, source, error: str) -> None:
        if error:
            self.download_failed.emit(error)
        elif source is not None:
            self.downloaded.emit(source)
