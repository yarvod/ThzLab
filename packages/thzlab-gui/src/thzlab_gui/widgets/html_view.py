"""Where an entry's page (render.Page) is shown: a web view, which draws Mermaid
diagrams, or a text browser where Qt WebEngine is missing. Both take `show(page)`;
the window chooses one, tests the text browser."""

from __future__ import annotations

from collections.abc import Callable
from typing import Protocol

from PySide6.QtCore import QUrl
from PySide6.QtGui import QColor, QDesktopServices
from PySide6.QtWidgets import QTextBrowser, QWidget

from thzlab_gui import colors
from thzlab_gui.render import Page


class HtmlView(Protocol):
    def show_page(self, page: Page) -> None:
        ...


class TextView(QTextBrowser):
    """Qt's own rich text: tables and highlights, diagrams as code."""

    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        self.setOpenExternalLinks(True)
        self.setProperty("page", "true")
        self.page: Page | None = None

    def show_page(self, page: Page) -> None:
        self.page = page
        self.setHtml(page.html)


def _web_view(parent: QWidget | None = None) -> QWidget:
    from PySide6.QtWebEngineCore import QWebEnginePage
    from PySide6.QtWebEngineWidgets import QWebEngineView

    class LinksOutside(QWebEnginePage):
        """A link clicked in an entry opens in the system's browser, not in the view."""

        def acceptNavigationRequest(self, url, kind, is_main_frame) -> bool:
            if kind == QWebEnginePage.NavigationType.NavigationTypeLinkClicked:
                QDesktopServices.openUrl(url)
                return False
            return True

    class WebView(QWebEngineView):
        def __init__(self, parent: QWidget | None = None):
            super().__init__(parent)
            web_page = LinksOutside(self)
            web_page.setBackgroundColor(QColor(colors.BASE))
            self.setPage(web_page)
            self.page_shown: Page | None = None

        def show_page(self, page: Page) -> None:
            self.page_shown = page
            self.setHtml(page.html, QUrl.fromLocalFile(f"{page.base}/"))

    return WebView(parent)


def web_engine_available() -> bool:
    try:
        import PySide6.QtWebEngineWidgets  # noqa: F401
    except ImportError:
        return False
    return True


def default_factory() -> Callable[[], QWidget]:
    """Web views where Qt WebEngine is installed, else text browsers."""
    return _web_view if web_engine_available() else TextView
