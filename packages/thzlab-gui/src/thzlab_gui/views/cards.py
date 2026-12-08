"""Cards of the list of entries: the first page's picture, the title, tags and devices,
the line where a search matched (its words lit), and marks for what the entry holds.
A day's heading is a row of its own."""

from __future__ import annotations

from collections.abc import Callable

from PySide6.QtCore import QModelIndex, QRect, QRectF, QSize, Qt
from PySide6.QtGui import QColor, QFont, QFontMetrics, QImage, QPainter, QPainterPath
from PySide6.QtWidgets import QStyle, QStyledItemDelegate, QStyleOptionViewItem
from thzlab_core.domain.entry import EntrySummary, Status

from thzlab_gui import colors, theme
from thzlab_gui.models.entries import ROW, DayRow, EntryRow

CARD_HEIGHT = 86
DAY_HEIGHT = 30
PICTURE = 62
PAD = 12

# What a card says of an entry on its way to the journal
STATUS_MARKS = {
    Status.DIGITIZING: ("распознаётся…", colors.ACCENT),
    Status.DRAFT: ("● черновик", colors.ACCENT),
    Status.FAILED: ("ошибка распознавания", colors.BAD),
    Status.REVIEWED: ("", colors.MUTED),
}


def pages_text(entry: EntrySummary) -> str:
    """`Журнал 3 · с. 41–42`."""
    parts = []
    if entry.notebook:
        parts.append(entry.notebook)
    if entry.pages:
        first, last = min(entry.pages), max(entry.pages)
        parts.append(f"с. {first}" if first == last else f"с. {first}–{last}")
    return " · ".join(parts)


class CardDelegate(QStyledItemDelegate):
    def __init__(self, picture: Callable[[EntrySummary], QImage | None], parent=None):
        super().__init__(parent)
        self._picture = picture
        self._painters = {DayRow: self._paint_day, EntryRow: self._paint_entry}
        self._heights = {DayRow: DAY_HEIGHT, EntryRow: CARD_HEIGHT}
        self._placeholder = theme.icon("notebook-outline", colors.MUTED).pixmap(28, 28)
        self._table = theme.icon("table", colors.MUTED).pixmap(14, 14)
        self._diagram = theme.icon("sitemap-outline", colors.MUTED).pixmap(14, 14)
        self._doubt = theme.icon("alert-outline", colors.DOUBT_TEXT).pixmap(14, 14)

    def sizeHint(self, option: QStyleOptionViewItem, index: QModelIndex) -> QSize:
        # No width of its own: a list view that does not wrap makes its rows as wide
        # as itself, and a card fits whatever width it gets
        return QSize(0, self._heights[type(index.data(ROW))])

    def paint(self, painter: QPainter, option, index: QModelIndex) -> None:
        row = index.data(ROW)
        painter.save()
        painter.setRenderHint(QPainter.Antialiasing)
        self._painters[type(row)](painter, option, row)
        painter.restore()

    def _paint_day(self, painter: QPainter, option, row: DayRow) -> None:
        rect = option.rect
        font = QFont(option.font)
        font.setBold(True)
        font.setPointSizeF(font.pointSizeF() * 0.9)
        painter.setFont(font)
        painter.setPen(QColor(colors.MUTED))
        painter.drawText(
            rect.adjusted(PAD, 8, -PAD, 0), Qt.AlignLeft | Qt.AlignVCenter, row.label
        )

    def _paint_entry(self, painter: QPainter, option, row: EntryRow) -> None:
        entry = row.entry
        rect = option.rect
        selected = bool(option.state & QStyle.State_Selected)
        hovered = bool(option.state & QStyle.State_MouseOver)
        if selected:
            painter.fillRect(rect, QColor(colors.ACCENT_SOFT))
            painter.fillRect(
                QRect(rect.left(), rect.top(), 3, rect.height()), QColor(colors.ACCENT)
            )
        elif hovered:
            painter.fillRect(rect, QColor(colors.ALTERNATE))
        painter.setPen(QColor(colors.ALTERNATE))
        painter.drawLine(
            rect.left() + PAD, rect.bottom(), rect.right() - PAD, rect.bottom()
        )

        self._paint_picture(
            painter, QRect(rect.left() + PAD, rect.top() + 12, PICTURE, PICTURE), entry
        )
        left = rect.left() + PAD * 2 + PICTURE
        right = rect.right() - PAD
        width = right - left
        base = QFont(option.font)

        # Line 1: title, notebook and pages on the right
        meta = pages_text(entry)
        small = QFont(base)
        small.setPointSizeF(base.pointSizeF() * 0.88)
        small_metrics = QFontMetrics(small)
        meta_width = small_metrics.horizontalAdvance(meta) if meta else 0
        title_font = QFont(base)
        title_font.setBold(True)
        painter.setFont(title_font)
        painter.setPen(QColor(colors.TEXT))
        title = entry.title or "Без названия"
        title_rect = QRect(left, rect.top() + 10, width - meta_width - 10, 20)
        painter.drawText(
            title_rect,
            Qt.AlignLeft | Qt.AlignVCenter,
            QFontMetrics(title_font).elidedText(
                title, Qt.ElideRight, title_rect.width()
            ),
        )
        if meta:
            painter.setFont(small)
            painter.setPen(QColor(colors.MUTED))
            painter.drawText(
                QRect(right - meta_width, rect.top() + 10, meta_width, 20),
                Qt.AlignRight | Qt.AlignVCenter,
                meta,
            )

        # Line 2: labels, then what the entry holds on the right
        badges_width = self._paint_badges(
            painter, QRect(left, rect.top() + 32, width, 20), entry, small
        )
        painter.setFont(small)
        x = left
        limit = right - badges_width - 8
        for text, color in [(f"#{t}", colors.ACCENT) for t in entry.tags] + [
            (f"@{d}", colors.TEAL) for d in entry.devices
        ]:
            advance = small_metrics.horizontalAdvance(text)
            if x + advance > limit:
                break
            painter.setPen(QColor(color))
            painter.drawText(
                QRect(x, rect.top() + 32, advance, 20),
                Qt.AlignLeft | Qt.AlignVCenter,
                text,
            )
            x += advance + 8

        # Line 3: where the search matched, else the first line of text
        painter.setFont(base)
        line_rect = QRect(left, rect.top() + 54, width, 20)
        if row.snippet:
            self._paint_marked(painter, line_rect, row.snippet, row.marks, base)
        else:
            painter.setPen(QColor(colors.MUTED))
            text = entry.first_line or entry.summary
            painter.drawText(
                line_rect,
                Qt.AlignLeft | Qt.AlignVCenter,
                QFontMetrics(base).elidedText(text, Qt.ElideRight, width),
            )

    def _paint_picture(
        self, painter: QPainter, rect: QRect, entry: EntrySummary
    ) -> None:
        path = QPainterPath()
        path.addRoundedRect(QRectF(rect), 4, 4)
        painter.fillPath(path, QColor(colors.BACKDROP))
        image = self._picture(entry) if entry.image else None
        if image is None:
            pix = self._placeholder
            painter.drawPixmap(
                rect.center().x() - pix.width() // 2 + 1,
                rect.center().y() - pix.height() // 2 + 1,
                pix,
            )
            return
        scaled = image.scaled(
            rect.size(), Qt.KeepAspectRatioByExpanding, Qt.SmoothTransformation
        )
        source = QRect(
            (scaled.width() - rect.width()) // 2,
            (scaled.height() - rect.height()) // 2,
            rect.width(),
            rect.height(),
        )
        painter.save()
        painter.setClipPath(path)
        painter.drawImage(rect, scaled, source)
        painter.restore()

    def _paint_badges(
        self, painter: QPainter, rect: QRect, entry: EntrySummary, font: QFont
    ) -> int:
        """Right-aligned marks; their width."""
        metrics = QFontMetrics(font)
        painter.setFont(font)
        x = rect.right()
        text, color = STATUS_MARKS[entry.status]
        if text:
            advance = metrics.horizontalAdvance(text)
            x -= advance
            painter.setPen(QColor(color))
            painter.drawText(
                QRect(x, rect.top(), advance, rect.height()),
                Qt.AlignRight | Qt.AlignVCenter,
                text,
            )
            x -= 10
        if entry.doubts:
            label = str(entry.doubts)
            advance = metrics.horizontalAdvance(label)
            x -= advance
            painter.setPen(QColor(colors.DOUBT_TEXT))
            painter.drawText(
                QRect(x, rect.top(), advance, rect.height()),
                Qt.AlignRight | Qt.AlignVCenter,
                label,
            )
            x -= 16
            painter.drawPixmap(x, rect.top() + 3, self._doubt)
            x -= 8
        for count, pix in (
            (entry.diagrams, self._diagram),
            (entry.tables, self._table),
        ):
            if count:
                x -= 14
                painter.drawPixmap(x, rect.top() + 3, pix)
                x -= 6
        return rect.right() - x

    def _paint_marked(
        self, painter: QPainter, rect: QRect, text: str, marks, font: QFont
    ) -> None:
        """The snippet with its matched words lit, cut at the card's width."""
        metrics = QFontMetrics(font)
        pieces, last = [], 0
        for start, end in marks:
            if start > last:
                pieces.append((text[last:start], False))
            pieces.append((text[start:end], True))
            last = end
        if last < len(text):
            pieces.append((text[last:], False))
        x = rect.left()
        for piece, lit in pieces:
            room = rect.right() - x
            if room <= metrics.horizontalAdvance("…"):
                break
            shown = metrics.elidedText(piece, Qt.ElideRight, room)
            advance = metrics.horizontalAdvance(shown)
            if lit:
                painter.fillRect(
                    QRect(x - 1, rect.top() + 2, advance + 2, rect.height() - 4),
                    QColor(colors.ACCENT),
                )
                painter.setPen(QColor(colors.ON_ACCENT))
            else:
                painter.setPen(QColor(colors.MUTED))
            painter.drawText(
                QRect(x, rect.top(), advance + 1, rect.height()),
                Qt.AlignLeft | Qt.AlignVCenter,
                shown,
            )
            x += advance
            if shown != piece:
                break
