"""A PDF to read: by width, the whole page, or zoomed (Ctrl+wheel or a pinch around the
cursor, the buttons of its owner), dragged to move around it."""

from __future__ import annotations

from PySide6.QtCore import QEvent, QPoint, Qt, Signal
from PySide6.QtGui import QGuiApplication
from PySide6.QtPdfWidgets import QPdfView
from PySide6.QtWidgets import QWidget

ZOOM_STEP = 1.25
ZOOM_MIN = 0.1
ZOOM_MAX = 8.0


class PdfView(QPdfView):
    """Pages one under another, fitting the width until a person zooms."""

    zoom_changed = Signal(float)  # the zoom the pages are shown at; 1.0 their size

    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        self.setPageMode(QPdfView.PageMode.MultiPage)
        self.setZoomMode(QPdfView.ZoomMode.FitToWidth)
        self._dragged_from: QPoint | None = None
        self.viewport().setCursor(Qt.OpenHandCursor)

    @property
    def zoom(self) -> float:
        """The zoom shown. QPdfView keeps `zoomFactor` for its Custom mode only; a
        fitting mode scales the page shown as QPdfView lays it out (qpdfview.cpp:
        the page's points at the primary screen's logical DPI, fitted into the
        viewport less the document's margins and, for the whole page, the spacing)."""
        mode = self.zoomMode()
        document = self.document()
        if mode is QPdfView.ZoomMode.Custom or document is None:
            return self.zoomFactor()
        if document.pageCount() == 0:
            return 1.0
        dpi = QGuiApplication.primaryScreen().logicalDotsPerInch()
        page = document.pagePointSize(self.pageNavigator().currentPage()) * (dpi / 72)
        margins = self.documentMargins()
        width = (self.viewport().width() - margins.left() - margins.right()) / max(
            page.width(), 1
        )
        if mode is QPdfView.ZoomMode.FitToWidth:
            return width
        height = (self.viewport().height() - self.pageSpacing()) / max(page.height(), 1)
        return min(width, height)

    def fit_width(self) -> None:
        self.setZoomMode(QPdfView.ZoomMode.FitToWidth)
        self.zoom_changed.emit(self.zoom)

    def fit_page(self) -> None:
        self.setZoomMode(QPdfView.ZoomMode.FitInView)
        self.zoom_changed.emit(self.zoom)

    def zoom_to(self, zoom: float, at: QPoint | None = None) -> None:
        """Zoom so; the point of the page at `at` (the viewport's centre if not given)
        stays where it is."""
        before = self.zoom
        zoom = min(ZOOM_MAX, max(ZOOM_MIN, zoom))
        anchor = at if at is not None else self.viewport().rect().center()
        across, down = self.horizontalScrollBar(), self.verticalScrollBar()
        x, y = across.value() + anchor.x(), down.value() + anchor.y()
        self.setZoomMode(QPdfView.ZoomMode.Custom)
        self.setZoomFactor(zoom)
        ratio = zoom / before
        across.setValue(round(x * ratio - anchor.x()))
        down.setValue(round(y * ratio - anchor.y()))
        self.zoom_changed.emit(zoom)

    def zoom_by(self, factor: float, at: QPoint | None = None) -> None:
        self.zoom_to(self.zoom * factor, at)

    def wheelEvent(self, event) -> None:
        steps = event.angleDelta().y()
        if event.modifiers() & Qt.ControlModifier and steps:
            self.zoom_by(
                ZOOM_STEP if steps > 0 else 1 / ZOOM_STEP, event.position().toPoint()
            )
            event.accept()
            return
        super().wheelEvent(event)

    def viewportEvent(self, event) -> bool:
        # A pinch on a trackpad comes to the viewport as a native gesture, which
        # QAbstractScrollArea does not pass on to an event handler of its own
        if (
            event.type() == QEvent.NativeGesture
            and event.gestureType() == Qt.ZoomNativeGesture
        ):
            self.zoom_by(1 + event.value(), event.position().toPoint())
            return True
        return super().viewportEvent(event)

    def mousePressEvent(self, event) -> None:
        if event.button() == Qt.LeftButton:
            self._dragged_from = event.position().toPoint()
            self.viewport().setCursor(Qt.ClosedHandCursor)
            event.accept()
            return
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event) -> None:
        if self._dragged_from is None:
            super().mouseMoveEvent(event)
            return
        here = event.position().toPoint()
        moved = here - self._dragged_from
        self._dragged_from = here
        across, down = self.horizontalScrollBar(), self.verticalScrollBar()
        across.setValue(across.value() - moved.x())
        down.setValue(down.value() - moved.y())
        event.accept()

    def mouseReleaseEvent(self, event) -> None:
        if event.button() == Qt.LeftButton and self._dragged_from is not None:
            self._dragged_from = None
            self.viewport().setCursor(Qt.OpenHandCursor)
            event.accept()
            return
        super().mouseReleaseEvent(event)

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        if self.zoomMode() is not QPdfView.ZoomMode.Custom:
            self.zoom_changed.emit(self.zoom)  # a fitting mode zooms with the view
