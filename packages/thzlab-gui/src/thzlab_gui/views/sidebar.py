"""The sidebar: the inbox and the review, the journal's views, its tags and saved
searches. Every item is a place: a screen and a search line, so
filters add up and any view can be saved as a search."""

from __future__ import annotations

from dataclasses import dataclass

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QBrush, QColor, QFont
from PySide6.QtWidgets import QHeaderView, QTreeWidget, QTreeWidgetItem, QWidget
from thzlab_core.domain.query import token_for

from thzlab_gui import colors, theme
from thzlab_gui.models.navigation import NavigationModel
from thzlab_gui.models.review import DRAFTS
from thzlab_gui.models.search import SearchModel
from thzlab_gui.screens import Screen

PLACE = Qt.UserRole + 1


class Place:
    """What an item of the sidebar opens."""

    key: str

    def open(self, sidebar: "Sidebar") -> None:
        raise NotImplementedError

    def is_current(self, sidebar: "Sidebar") -> bool:
        """Whether the window shows this place now (its item is selected)."""
        return False


@dataclass(frozen=True)
class ScreenPlace(Place):
    key: str
    screen: Screen
    query: str | None = None  # None: the search stays as it is

    def open(self, sidebar: "Sidebar") -> None:
        if self.query is not None:
            sidebar.search.set_text(self.query)
        sidebar.screen_requested.emit(self.screen)

    def is_current(self, sidebar: "Sidebar") -> bool:
        if self.screen is not sidebar.screen:
            return False
        return self.screen is not Screen.ENTRIES or self.query == sidebar.search.text


@dataclass(frozen=True)
class TokenPlace(Place):
    """A tag: added to the search, taken away by a second click."""

    key: str
    token: str

    def open(self, sidebar: "Sidebar") -> None:
        sidebar.search.toggle(self.token)
        sidebar.screen_requested.emit(Screen.ENTRIES)


class Sidebar(QTreeWidget):
    screen_requested = Signal(object)  # Screen

    def __init__(
        self,
        navigation: NavigationModel,
        search: SearchModel,
        parent: QWidget | None = None,
    ):
        super().__init__(parent)
        self.search = search
        self._navigation = navigation
        self.screen = Screen.ENTRIES
        self.setProperty("sidebar", "true")
        self.setColumnCount(2)
        self.setHeaderHidden(True)
        self.setRootIsDecorated(False)
        self.setIndentation(10)
        self.setFocusPolicy(Qt.NoFocus)
        self.header().setStretchLastSection(False)
        self.header().setSectionResizeMode(0, QHeaderView.Stretch)
        self.header().setSectionResizeMode(1, QHeaderView.ResizeToContents)
        self.itemClicked.connect(self._clicked)
        navigation.changed.connect(self.rebuild)
        self.rebuild()

    def mark_screen(self, screen: Screen) -> None:
        self.screen = screen
        self.rebuild()

    def rebuild(self) -> None:
        nav = self._navigation
        self.clear()
        self._section("Входящие")
        self._item(
            ScreenPlace("inbox", Screen.INBOX), "Инбокс", "tray-arrow-down", nav.inbox
        )
        self._item(
            ScreenPlace("review", Screen.REVIEW, DRAFTS),
            "Проверка",
            "check-decagram-outline",
            nav.drafts,
            accent=nav.drafts > 0,
        )
        self._section("Журнал")
        self._item(
            ScreenPlace("all", Screen.ENTRIES, ""),
            "Все записи",
            "notebook-multiple",
            nav.total,
        )
        self._item(
            ScreenPlace("calendar", Screen.CALENDAR),
            "Календарь",
            "calendar-month-outline",
        )
        self._item(ScreenPlace("tables", Screen.TABLES), "Таблицы", "table")
        self._labels("Теги", "tag", "pound", nav.tags)
        if nav.searches:
            self._section("Поиски")
            for saved in nav.searches:
                self._item(
                    ScreenPlace(f"search:{saved.name}", Screen.ENTRIES, saved.query),
                    saved.name,
                    "star-outline",
                    active=self.search.text == saved.query,
                )

    def place(self, key: str) -> Place | None:
        for i in range(self.topLevelItemCount()):
            place = self.topLevelItem(i).data(0, PLACE)
            if place is not None and place.key == key:
                return place
        return None

    def open_place(self, key: str) -> None:
        place = self.place(key)
        if place is not None:
            place.open(self)

    def _labels(self, title: str, kind: str, icon: str, facets) -> None:
        if not facets:
            return
        self._section(title)
        for facet in facets:
            token = token_for(kind, facet.value)
            self._item(
                TokenPlace(f"{kind}:{facet.value}", token),
                token,
                icon,
                facet.count,
                active=self._navigation.active(token),
            )

    def _section(self, title: str) -> None:
        item = QTreeWidgetItem([title.upper(), ""])
        item.setFlags(Qt.NoItemFlags)
        font = QFont(self.font())
        font.setBold(True)
        font.setPointSizeF(font.pointSizeF() * 0.8)
        item.setFont(0, font)
        item.setForeground(0, QBrush(QColor(colors.MUTED)))
        if self.topLevelItemCount():
            spacer = QTreeWidgetItem(["", ""])
            spacer.setFlags(Qt.NoItemFlags)
            spacer.setSizeHint(0, spacer.sizeHint(0).expandedTo(self._spacer_size()))
            self.addTopLevelItem(spacer)
        self.addTopLevelItem(item)

    def _item(
        self,
        place: Place,
        text: str,
        icon: str,
        count: int | str = "",
        accent: bool = False,
        active: bool = False,
    ) -> None:
        shown = "" if count in (0, "") else str(count)
        item = QTreeWidgetItem([text, shown])
        item.setData(0, PLACE, place)
        item.setIcon(0, theme.icon(icon, colors.ACCENT if active else colors.MUTED))
        item.setTextAlignment(1, Qt.AlignRight | Qt.AlignVCenter)
        item.setForeground(1, QBrush(QColor(colors.ACCENT if accent else colors.MUTED)))
        if active:
            font = QFont(self.font())
            font.setBold(True)
            item.setFont(0, font)
            item.setForeground(0, QBrush(QColor(colors.ACCENT)))
        self.addTopLevelItem(item)
        item.setSelected(place.is_current(self))

    def _spacer_size(self):
        size = self.fontMetrics().boundingRect("X").size()
        size.setHeight(size.height() // 2)
        return size

    def _clicked(self, item: QTreeWidgetItem) -> None:
        place = item.data(0, PLACE)
        if place is not None:
            place.open(self)
