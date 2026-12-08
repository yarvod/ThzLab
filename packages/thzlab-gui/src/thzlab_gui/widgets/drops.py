"""Files dropped on the window: where they are on this computer, and views that leave
drops to the widget they are in."""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QMimeData
from PySide6.QtWidgets import QWidget


def local_paths(mime: QMimeData) -> list[Path]:
    """The files and folders of this computer a drop carries."""
    return [Path(url.toLocalFile()) for url in mime.urls() if url.isLocalFile()]


def pass_drops(view: QWidget) -> None:
    """A view and the widgets in it take no drops: a drop goes on to the widget the view
    is in. The web view's own inner widget hands what it gets to the view, which then
    passes it on too (else Chromium takes a dropped file and opens it)."""
    for widget in (view, *view.findChildren(QWidget)):
        widget.setAcceptDrops(False)
