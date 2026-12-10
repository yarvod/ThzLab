"""Photographed pages to read: zoom with the wheel around the cursor, drag to move,
Fit, 1:1, turn by a quarter (each page as it was last turned), a strip of the pages to
go from one to another, and (where a person edits the pages) the page shown moved
earlier or later, taken out or made the other kind (a page that is a photo of the
set-up, a photo that is a page), and photos added. The same for an entry's photos of
the set-up."""

from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import dataclass

from PySide6.QtCore import QSize, Qt, Signal
from PySide6.QtGui import QColor, QIcon, QImage, QPainter, QPixmap, QTransform
from PySide6.QtWidgets import (
    QFrame,
    QGraphicsPixmapItem,
    QGraphicsScene,
    QGraphicsView,
    QHBoxLayout,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from thzlab_gui import colors, theme

ZOOM_STEP = 1.25
ZOOM_MIN = 0.05
ZOOM_MAX = 8.0
STRIP_ICON = 64


def upright(image: QImage | None, rotation: int) -> QImage | None:
    """The picture turned by `rotation` degrees clockwise, as a person reads the page."""
    if image is None or not rotation % 360:
        return image
    return image.transformed(QTransform().rotate(rotation))


class ImageViewer(QGraphicsView):
    """One picture; it fits the view until a person zooms."""

    zoom_changed = Signal(float)

    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        self._scene = QGraphicsScene(self)
        self._item = QGraphicsPixmapItem()
        self._item.setTransformationMode(Qt.SmoothTransformation)
        self._scene.addItem(self._item)
        self.setScene(self._scene)
        self.setBackgroundBrush(QColor(colors.BACKDROP))
        self.setFrameShape(QFrame.NoFrame)
        self.setRenderHints(QPainter.Antialiasing | QPainter.SmoothPixmapTransform)
        self.setDragMode(QGraphicsView.ScrollHandDrag)
        self.setTransformationAnchor(QGraphicsView.AnchorUnderMouse)
        self.setResizeAnchor(QGraphicsView.AnchorViewCenter)
        self._fitting = True
        self._rotation = 0

    @property
    def zoom(self) -> float:
        return (
            self.transform().m11()
            if self._rotation % 180 == 0
            else abs(self.transform().m12())
        )

    @property
    def rotation(self) -> int:
        return self._rotation

    def set_image(self, image: QImage | None, rotation: int = 0) -> None:
        """A picture turned by `rotation` degrees clockwise, fitted to the view."""
        self._item.setPixmap(QPixmap.fromImage(image) if image else QPixmap())
        self._scene.setSceneRect(self._item.boundingRect())
        self._rotation = rotation % 360
        self.fit()

    def set_rotation(self, degrees: int) -> None:
        """The picture turned to `degrees` clockwise, the zoom kept."""
        self.rotate_by(degrees - self._rotation)

    def has_image(self) -> bool:
        return not self._item.pixmap().isNull()

    def fit(self) -> None:
        self._fitting = True
        self._apply_fit()

    def actual_size(self) -> None:
        self._fitting = False
        self._set_zoom(1.0)

    def zoom_by(self, factor: float) -> None:
        self._fitting = False
        self._set_zoom(min(ZOOM_MAX, max(ZOOM_MIN, self.zoom * factor)))

    def rotate_by(self, degrees: int) -> None:
        self._rotation = (self._rotation + degrees) % 360
        if self._fitting:
            self._apply_fit()
        else:
            self._set_zoom(self.zoom)

    def wheelEvent(self, event) -> None:
        if event.angleDelta().y() == 0:
            super().wheelEvent(event)
            return
        self.zoom_by(ZOOM_STEP if event.angleDelta().y() > 0 else 1 / ZOOM_STEP)

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        if self._fitting:
            self._apply_fit()

    def _apply_fit(self) -> None:
        if not self.has_image():
            return
        self.setTransform(QTransform().rotate(self._rotation))
        self.fitInView(self._item, Qt.KeepAspectRatio)
        self.zoom_changed.emit(self.zoom)

    def _set_zoom(self, zoom: float) -> None:
        self.setTransform(QTransform().rotate(self._rotation).scale(zoom, zoom))
        self.zoom_changed.emit(zoom)


@dataclass(frozen=True)
class Words:
    """What a viewer calls what it shows and what its tools do to it."""

    empty: str
    earlier: str
    later: str
    remove: str
    add: str
    place: str  # where the one shown is: {number}, {count}
    other_kind: str  # the tool that makes the one shown the other kind


PAGE_WORDS = Words(
    empty="Нет фото страниц",
    earlier="Страницу раньше",
    later="Страницу позже",
    remove="Убрать это фото из записи (фото, которого нет у других записей, вернётся "
    "в инбокс)",
    add="Добавить фото в конец записи…",
    place="страница {number} из {count}",
    other_kind="Это не страница, а фото установки или прибора: в фото записи",
)
PHOTO_WORDS = Words(
    empty="Нет фото установки.\nБросьте фото сюда или «Добавить…»: модель их не читает",
    earlier="Фото раньше",
    later="Фото позже",
    remove="Убрать это фото из записи (в корзину журнала)",
    add="Добавить фото установки, приборов, экранов…",
    place="фото {number} из {count}",
    other_kind="Это страница журнала: в страницы записи",
)


class PageViewer(QWidget):
    """The pages of an entry (or its photos, with their `words`): the viewer, its tools
    and the strip of pages. Pictures come from `picture(path, size)`, which may answer
    later through `picture_ready`. Editable, it asks to move the page shown (`moved`:
    from, to), to take it out (`removed`), to make it the other kind (`retyped`) or to
    add photos (`add_requested`); whoever owns the pages does it and shows them
    again."""

    moved = Signal(int, int)
    removed = Signal(int)  # the page shown, to be taken out of the entry
    retyped = Signal(int)  # the page shown is the other kind: a photo, or a page
    add_requested = Signal()
    # A person turned a page (its index, degrees clockwise from as photographed): the
    # owner keeps it, so that the page is shown so the next time
    rotated = Signal(int, int)

    def __init__(
        self,
        picture: Callable[[object, int], QImage | None],
        page_size: int,
        words: Words = PAGE_WORDS,
        parent: QWidget | None = None,
    ):
        super().__init__(parent)
        self._picture = picture
        self._page_size = page_size
        self._words = words
        self._pages: list = []
        self._rotations: list[int] = []  # each page's, degrees clockwise
        self._current = 0
        self._editable = False
        self.viewer = ImageViewer()
        self._zoom_label = QLabel("")
        self._zoom_label.setProperty("role", "muted")
        self._zoom_label.setMinimumWidth(44)
        self._zoom_label.setAlignment(Qt.AlignCenter)
        self.viewer.zoom_changed.connect(
            lambda z: self._zoom_label.setText(f"{z * 100:.0f}%")
        )
        self._empty = QLabel(words.empty)
        self._empty.setProperty("role", "empty")
        self._empty.setAlignment(Qt.AlignCenter)
        self._strip = QListWidget()
        self._strip.setViewMode(QListWidget.IconMode)
        self._strip.setFlow(QListWidget.LeftToRight)
        self._strip.setWrapping(False)
        self._strip.setIconSize(QSize(STRIP_ICON, STRIP_ICON))
        self._strip.setFixedHeight(STRIP_ICON + 34)
        self._strip.setMovement(QListWidget.Static)
        self._strip.setSpacing(4)
        self._strip.currentRowChanged.connect(self.show_page)

        tools = QHBoxLayout()
        tools.setContentsMargins(6, 4, 6, 4)
        for name, tip, slot in (
            ("rotate-left", "Повернуть влево", lambda: self._turn(-90)),
            ("rotate-right", "Повернуть вправо", lambda: self._turn(90)),
            ("magnify-minus-outline", "Меньше", lambda: self.viewer.zoom_by(0.8)),
        ):
            tools.addWidget(_tool(name, tip, slot))
        tools.addWidget(self._zoom_label)
        tools.addWidget(
            _tool("magnify-plus-outline", "Больше", lambda: self.viewer.zoom_by(1.25))
        )
        fit = QToolButton()
        fit.setText("Fit")
        fit.setToolTip("Вписать страницу")
        fit.clicked.connect(self.viewer.fit)
        actual = QToolButton()
        actual.setText("1:1")
        actual.setToolTip("Пиксель в пиксель")
        actual.clicked.connect(self.viewer.actual_size)
        tools.addWidget(fit)
        tools.addWidget(actual)
        tools.addStretch(1)
        self._earlier = _tool(
            "arrow-left-bold-outline", words.earlier, lambda: self._move(-1)
        )
        self._later = _tool(
            "arrow-right-bold-outline", words.later, lambda: self._move(1)
        )
        self._retype = _tool("swap-horizontal", words.other_kind, self._retype_shown)
        self._remove = _tool("image-remove-outline", words.remove, self._remove_shown)
        self._add = _tool("image-plus-outline", words.add, self.add_requested)
        for button, text in ((self._remove, "Убрать"), (self._add, "Добавить…")):
            button.setText(text)  # not a view's tool: what a person does to the entry
            button.setToolButtonStyle(Qt.ToolButtonTextBesideIcon)
        for button in (
            self._earlier,
            self._later,
            self._retype,
            self._remove,
            self._add,
        ):
            tools.addWidget(button)
        self._page_label = QLabel("")
        self._page_label.setProperty("role", "muted")
        tools.addWidget(self._page_label)

        bar = QWidget()
        bar.setProperty("bar", "true")
        bar.setLayout(tools)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        layout.addWidget(self.viewer, 1)
        layout.addWidget(self._empty, 1)
        layout.addWidget(bar)
        layout.addWidget(self._strip)
        self._show_empty(True)
        self._show_moves()

    @property
    def pages(self) -> list:
        return list(self._pages)

    @property
    def current(self) -> int:
        return self._current

    def set_editable(self, editable: bool) -> None:
        self._editable = editable
        self._show_moves()

    @property
    def rotations(self) -> list[int]:
        return list(self._rotations)

    def set_pages(self, pages: Sequence, rotations: Sequence[int] = ()) -> None:
        """Show these pages, each turned by its rotation (degrees clockwise; none: as
        photographed); the page shown stays shown when it is among them, and when it was
        taken out, the one after it."""
        pages = list(pages)
        rotations = list(rotations) or [0] * len(pages)
        if pages == self._pages:
            if rotations != self._rotations:
                self._rotations = rotations
                self._refresh_strip()
                if 0 <= self._current < len(pages):
                    self.viewer.set_rotation(rotations[self._current])
            return
        before, place = self._pages, self._current
        shown = before[place] if 0 <= place < len(before) else None
        if shown in pages:
            index = pages.index(shown)
        elif set(pages) & set(before):  # the same entry, the page shown taken out
            index = min(place, len(pages) - 1)
        else:
            index = 0 if pages else -1
        self._pages = pages
        self._rotations = rotations
        self._strip.blockSignals(True)
        self._strip.clear()
        for i, page in enumerate(pages):
            item = QListWidgetItem(str(i + 1))
            item.setTextAlignment(Qt.AlignHCenter)
            self._strip.addItem(item)
        self._strip.blockSignals(False)
        self._strip.setVisible(len(pages) > 1)
        self._show_empty(not pages)
        self._refresh_strip()
        self._current = -1
        self.show_page(index)

    def show_page(self, index: int) -> None:
        if index == self._current or index >= len(self._pages):
            return
        self._current = index
        if index < 0:
            self.viewer.set_image(None)
            self._page_label.setText("")
            self._show_moves()
            return
        self._strip.setCurrentRow(index)
        self._page_label.setText(
            self._words.place.format(number=index + 1, count=len(self._pages))
        )
        self.viewer.set_image(
            self._picture(self._pages[index], self._page_size), self._rotations[index]
        )
        self._show_moves()

    def picture_ready(self, key) -> None:
        """A picture asked for earlier is made: show it where it belongs."""
        path, size = key
        if size == self._page_size and 0 <= self._current < len(self._pages):
            if self._pages[self._current] == path:
                self.viewer.set_image(
                    self._picture(path, size), self._rotations[self._current]
                )
        if size == STRIP_ICON:
            self._refresh_strip()

    def _refresh_strip(self) -> None:
        for i, page in enumerate(self._pages):
            image = self._picture(page, STRIP_ICON) if len(self._pages) > 1 else None
            if image is not None:
                turned = upright(image, self._rotations[i])
                self._strip.item(i).setIcon(QIcon(QPixmap.fromImage(turned)))

    def _turn(self, degrees: int) -> None:
        """The page shown turned by `degrees` more, and told to be kept so."""
        index = self._current
        if not 0 <= index < len(self._pages):
            return
        self._rotations[index] = (self._rotations[index] + degrees) % 360
        self.viewer.set_rotation(self._rotations[index])
        self._refresh_strip()
        self.rotated.emit(index, self._rotations[index])

    def _move(self, step: int) -> None:
        to = self._current + step
        if self._editable and 0 <= self._current and 0 <= to < len(self._pages):
            self.moved.emit(self._current, to)

    def _remove_shown(self) -> None:
        if self._editable and 0 <= self._current < len(self._pages):
            self.removed.emit(self._current)

    def _retype_shown(self) -> None:
        if self._editable and 0 <= self._current < len(self._pages):
            self.retyped.emit(self._current)

    def _show_moves(self) -> None:
        moves = self._editable and len(self._pages) > 1
        for button in (self._earlier, self._later):
            button.setVisible(moves)
        self._earlier.setEnabled(self._current > 0)
        self._later.setEnabled(0 <= self._current < len(self._pages) - 1)
        self._remove.setVisible(self._editable and bool(self._pages))
        self._retype.setVisible(self._editable and bool(self._pages))
        self._add.setVisible(self._editable)

    def _show_empty(self, empty: bool) -> None:
        self.viewer.setVisible(not empty)
        self._empty.setVisible(empty)


def _tool(name: str, tip: str, slot) -> QToolButton:
    button = QToolButton()
    button.setIcon(theme.icon(name))
    button.setToolTip(tip)
    button.clicked.connect(slot)
    return button
