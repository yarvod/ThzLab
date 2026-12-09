"""Dark theme with orange accents (Fusion palette + style sheet) and icons, as ThzDAQ's.

Widgets name their role with a property (`role="title"`, `accent="true"`) and the style
sheet gives it its look; colours come from colors.py. Icons are Material Design icons
from qtawesome, tinted for the dark theme.
"""

from pathlib import Path

import qtawesome as qta
from PySide6.QtCore import QSize
from PySide6.QtGui import QColor, QFontDatabase, QIcon, QPalette
from PySide6.QtWidgets import QApplication, QStyle, QStyleOptionSpinBox

from thzlab_gui.colors import (
    ACCENT,
    ACCENT_DARK,
    ACCENT_SOFT,
    ALTERNATE,
    BAD,
    BASE,
    BORDER,
    DOUBT_TEXT,
    MUTED,
    ON_ACCENT,
    PANEL,
    SIDEBAR,
    TEXT,
    WINDOW,
)

RESOURCES = Path(__file__).parent / "resources"
# Arrows of spin and combo boxes: Fusion draws its own a few pixels wide once a style
# sheet styles the box
ARROWS = (RESOURCES / "arrows").as_posix()
FIELD_HEIGHT = 20
STEP_WIDTH = 18

STYLE = f"""
QWidget {{ font-size: 10pt; }}
QPlainTextEdit[code="true"] {{ font-family: "$mono"; font-size: 11pt; }}
QToolTip {{ color: {TEXT}; background: {PANEL}; border: 1px solid {ACCENT}; }}
QMenuBar {{ background: {WINDOW}; }}
QMenuBar::item:selected, QMenu::item:selected {{ background: {ACCENT}; color: {ON_ACCENT}; }}
QMenu {{ background: {PANEL}; border: 1px solid {BORDER}; }}
QMenu::separator {{ height: 1px; background: {BORDER}; margin: 4px 6px; }}
QToolButton {{ border: 1px solid transparent; border-radius: 3px; padding: 3px; }}
QToolButton:hover {{ border-color: {ACCENT}; background: {PANEL}; }}
QToolButton:checked {{ border-color: {ACCENT}; background: {ACCENT_SOFT}; }}
QToolButton::menu-indicator {{ image: none; }}
QPushButton {{
    background: {PANEL}; border: 1px solid {BORDER}; border-radius: 3px;
    padding: 4px 12px; min-height: 18px;
}}
QPushButton:hover {{ border-color: {ACCENT}; }}
QPushButton:pressed {{ background: {ACCENT_DARK}; color: {ON_ACCENT}; }}
QPushButton:checked {{ background: {ACCENT}; color: {ON_ACCENT}; border-color: {ACCENT}; }}
QPushButton:disabled {{ color: {MUTED}; border-color: #3a3a3a; }}
QPushButton::menu-indicator {{
    image: url("{ARROWS}/down-normal.svg"); width: 10px; height: 6px;
    subcontrol-origin: padding; subcontrol-position: center right; right: 6px;
}}
QPushButton[menu="true"] {{ padding-right: 22px; }}
QPushButton[accent="true"] {{ background: {ACCENT}; color: {ON_ACCENT}; border-color: {ACCENT}; font-weight: bold; }}
QPushButton[accent="true"]:hover {{ background: #ffb33d; }}
QPushButton[accent="true"]:disabled {{ background: {ACCENT_SOFT}; color: {MUTED}; }}
QPushButton[flat="true"] {{ background: transparent; border-color: transparent; }}
QPushButton[flat="true"]:hover {{ border-color: {ACCENT}; }}
QPushButton[chip="true"] {{
    background: {ALTERNATE}; border: 1px solid {BORDER}; border-radius: 10px;
    padding: 1px 8px; min-height: 16px; color: {TEXT};
}}
QPushButton[chip="true"]:hover {{ border-color: {ACCENT}; color: {ACCENT}; }}
QPushButton[chip="marked"] {{
    background: {ALTERNATE}; border: 1px dashed {ACCENT}; border-radius: 10px;
    padding: 1px 8px; min-height: 16px; color: {ACCENT};
}}
QPushButton[chip="marked"]:hover {{ border-style: solid; }}
QToolButton[date] {{ font-size: 11pt; font-weight: bold; color: {TEXT}; }}
QToolButton[date="none"] {{ color: {DOUBT_TEXT}; }}
QToolButton[attachment] {{
    background: {ALTERNATE}; border: 1px solid {BORDER}; border-radius: 10px;
    padding: 1px 20px 1px 6px; min-height: 16px; color: {TEXT};
}}
QToolButton[attachment]:hover {{ border-color: {ACCENT}; }}
QToolButton[attachment="missing"] {{ color: {MUTED}; }}
QToolButton[attachment]::menu-button {{
    border-left: 1px solid {BORDER}; width: 16px;
    border-top-right-radius: 10px; border-bottom-right-radius: 10px;
}}
QToolButton[attachment]::menu-arrow {{
    image: url("{ARROWS}/down-normal.svg"); width: 9px; height: 5px;
}}
QLineEdit, QAbstractSpinBox, QComboBox, QPlainTextEdit, QTextEdit {{
    background: {BASE}; border: 1px solid {BORDER}; border-radius: 3px; padding: 2px 6px;
    selection-background-color: {ACCENT}; selection-color: {ON_ACCENT};
}}
QLineEdit, QComboBox {{ min-height: {FIELD_HEIGHT}px; padding-top: 3px; padding-bottom: 3px; }}
QAbstractSpinBox {{
    min-height: $spin_heightpx; padding-top: 0; padding-bottom: 0; padding-right: 2px;
}}
QLineEdit:focus, QAbstractSpinBox:focus, QComboBox:focus,
QPlainTextEdit:focus, QTextEdit:focus {{ border-color: {ACCENT}; }}
QLineEdit[search="true"] {{
    border-radius: 14px; padding-left: 10px; min-height: 22px; background: {BASE};
}}
QLineEdit[invalid="true"] {{ border-color: {BAD}; }}
QAbstractSpinBox::up-button, QAbstractSpinBox::down-button {{
    subcontrol-origin: padding; width: {STEP_WIDTH}px;
    background: {PANEL}; border-left: 1px solid {BORDER};
}}
QAbstractSpinBox::up-button {{ subcontrol-position: top right; border-bottom: 1px solid {BORDER}; }}
QAbstractSpinBox::down-button {{ subcontrol-position: bottom right; }}
QAbstractSpinBox::up-arrow {{ image: url("{ARROWS}/up-normal.svg"); width: 10px; height: 6px; }}
QAbstractSpinBox::up-arrow:hover {{ image: url("{ARROWS}/up-hover.svg"); }}
QAbstractSpinBox::down-arrow {{ image: url("{ARROWS}/down-normal.svg"); width: 10px; height: 6px; }}
QAbstractSpinBox::down-arrow:hover {{ image: url("{ARROWS}/down-hover.svg"); }}
QComboBox::drop-down {{
    subcontrol-origin: padding; subcontrol-position: top right; width: {STEP_WIDTH}px;
    border-left: 1px solid {BORDER}; background: {PANEL};
}}
QComboBox::down-arrow {{ image: url("{ARROWS}/down-normal.svg"); width: 10px; height: 6px; }}
QComboBox::down-arrow:hover, QComboBox::down-arrow:on {{ image: url("{ARROWS}/down-hover.svg"); }}
QComboBox QAbstractItemView {{ background: {PANEL}; selection-background-color: {ACCENT}; }}
QProgressBar {{
    border: 1px solid {BORDER}; border-radius: 3px; background: {BASE};
    text-align: center; min-height: 14px;
}}
QProgressBar::chunk {{ background: {ACCENT}; }}
QHeaderView::section {{
    background: {PANEL}; color: {TEXT}; border: none;
    border-right: 1px solid {BORDER}; border-bottom: 2px solid {ACCENT}; padding: 4px;
}}
QHeaderView::section:vertical {{ color: {MUTED}; border-bottom: 1px solid {BORDER}; }}
QTableView, QTreeView, QListView {{
    background: {BASE}; alternate-background-color: {ALTERNATE}; gridline-color: {BORDER};
    selection-background-color: {ACCENT}; selection-color: {ON_ACCENT}; border: 1px solid {BORDER};
}}
QListView[cards="true"] {{ border: none; background: {BASE}; }}
QTextBrowser[page="true"] {{ border: none; background: {BASE}; }}
QListView[roomy="true"] {{ border: none; outline: 0; }}
QListView[roomy="true"]::item {{
    padding: 8px 10px; border-bottom: 1px solid {BORDER}; border-left: 3px solid transparent;
}}
QListView[roomy="true"]::item:selected {{
    background: {ACCENT_SOFT}; color: {TEXT}; border-left: 3px solid {ACCENT};
}}
QTreeWidget[sidebar="true"] {{
    background: {SIDEBAR}; border: none; outline: 0; padding-top: 4px;
}}
QTreeWidget[sidebar="true"]::item {{ padding: 3px 4px; border-radius: 3px; }}
QTreeWidget[sidebar="true"]::item:hover {{ background: {PANEL}; }}
QTreeWidget[sidebar="true"]::item:selected {{ background: {ACCENT_SOFT}; color: {TEXT}; }}
QTreeWidget[sidebar="true"]::branch {{ image: none; border: none; }}
QTabWidget::pane {{ border: none; border-top: 1px solid {BORDER}; }}
QTabBar::tab {{
    background: transparent; padding: 5px 14px; border: none; color: {MUTED};
    border-bottom: 2px solid transparent;
}}
QTabBar::tab:selected {{ color: {TEXT}; border-bottom: 2px solid {ACCENT}; }}
QTabBar::tab:hover {{ color: {TEXT}; }}
QCheckBox::indicator {{
    width: 13px; height: 13px; border: 1px solid {MUTED}; border-radius: 2px; background: {BASE};
}}
QCheckBox::indicator:checked {{ background: {ACCENT}; border: 1px solid {ACCENT}; }}
QStatusBar {{ background: {WINDOW}; border-top: 1px solid {BORDER}; color: {MUTED}; }}
QStatusBar QLabel {{ color: {MUTED}; padding: 0 6px; }}
QSplitter::handle {{ background: {BORDER}; }}
QSplitter::handle:horizontal {{ width: 1px; }}
QSplitter::handle:vertical {{ height: 1px; }}
QScrollArea {{ border: none; background: transparent; }}
QGroupBox {{
    border: 1px solid {BORDER}; border-radius: 4px; margin-top: 14px; padding-top: 6px;
}}
QGroupBox::title {{
    subcontrol-origin: margin; left: 8px; padding: 0 4px; color: {ACCENT}; font-weight: bold;
}}
QWidget[bar="true"] {{ background: {WINDOW}; }}
QWidget[bar="header"] {{ background: {WINDOW}; border-bottom: 1px solid {BORDER}; }}
QWidget[bar="footer"] {{ background: {WINDOW}; border-top: 1px solid {BORDER}; }}
QWidget[bar="queue"] {{ background: {PANEL}; border-bottom: 1px solid {BORDER}; }}
QWidget[surface="base"] {{ background: {BASE}; }}
QLabel[role="title"] {{ color: {TEXT}; font-size: 15pt; font-weight: bold; }}
QLabel[role="heading"] {{ color: {ACCENT}; font-size: 11pt; font-weight: bold; }}
QLabel[role="brand"] {{ color: {TEXT}; font-size: 12pt; font-weight: bold; }}
QLabel[role="muted"] {{ color: {MUTED}; }}
QLabel[role="doubts"] {{ color: {DOUBT_TEXT}; }}
QLabel[role="empty"] {{ color: {MUTED}; font-size: 11pt; }}
QLabel[banner="failed"] {{
    background: #3d2323; color: {TEXT}; border: 1px solid {BAD}; border-radius: 4px; padding: 6px 10px;
}}
QLabel[banner="digitizing"] {{
    background: {ACCENT_SOFT}; color: {TEXT}; border: 1px solid {ACCENT}; border-radius: 4px; padding: 6px 10px;
}}
QLabel[banner="draft"] {{
    background: {ACCENT_SOFT}; color: {TEXT}; border: 1px solid {ACCENT_DARK}; border-radius: 4px; padding: 6px 10px;
}}
QLabel[banner="drop"] {{
    background: {ACCENT_SOFT}; color: {TEXT}; border: 2px dashed {ACCENT}; border-radius: 4px; padding: 10px;
}}
"""


def palette() -> QPalette:
    p = QPalette()
    colors = {
        QPalette.Window: WINDOW,
        QPalette.WindowText: TEXT,
        QPalette.Base: BASE,
        QPalette.AlternateBase: ALTERNATE,
        QPalette.ToolTipBase: PANEL,
        QPalette.ToolTipText: TEXT,
        QPalette.Text: TEXT,
        QPalette.Button: PANEL,
        QPalette.ButtonText: TEXT,
        QPalette.BrightText: "#ffffff",
        QPalette.Highlight: ACCENT,
        QPalette.HighlightedText: ON_ACCENT,
        QPalette.Link: ACCENT,
        QPalette.Light: "#4a4a4a",
        QPalette.Midlight: "#3c3c3c",
        QPalette.Mid: "#303030",
        QPalette.Dark: "#1b1b1b",
        QPalette.Shadow: "#000000",
        QPalette.PlaceholderText: MUTED,
    }
    for role, color in colors.items():
        p.setColor(role, QColor(color))
    for role in (QPalette.Text, QPalette.WindowText, QPalette.ButtonText):
        p.setColor(QPalette.Disabled, role, QColor(MUTED))
    return p


def apply(app: QApplication) -> None:
    app.setStyle("Fusion")
    app.setPalette(palette())
    option = QStyleOptionSpinBox()
    option.frame = True
    # Qt adds the native spin-box frame as well as the style sheet's border; its size
    # varies by platform, even with Fusion
    frame = (
        app.style()
        .sizeFromContents(QStyle.CT_SpinBox, option, QSize(0, 0), None)
        .height()
    )
    # A widget's font set in code gives way to the style sheet's: the fixed-width font
    # of Markdown's code comes from here
    mono = QFontDatabase.systemFont(QFontDatabase.FixedFont).family()
    app.setStyleSheet(
        STYLE.replace("$spin_height", str(FIELD_HEIGHT + 6 - frame)).replace(
            "$mono", mono
        )
    )
    # qtawesome keeps every icon it made in a QObject of its module: Python frees them at
    # its exit, after the application, and a QIcon freed then crashes it
    app.aboutToQuit.connect(qta.reset_cache)


APP_ICON_SIZES = (16, 32, 48, 64, 128, 256)


def app_icon() -> QIcon:
    """The ThzLab pixel icon, one hand-drawn picture per size (assets/make_icon.py)."""
    result = QIcon()
    for size in APP_ICON_SIZES:
        result.addFile(str(RESOURCES / "icon" / f"thzlab_{size}.png"))
    return result


def icon_pixmap(size: int = 64):
    return app_icon().pixmap(size, size)


def icon(name: str, color: str = TEXT, active: str = ACCENT) -> QIcon:
    """An mdi6 icon by name, e.g. icon("magnify")."""
    # A copy: qtawesome caches icons, and widgets may take ownership of theirs
    return QIcon(qta.icon(f"mdi6.{name}", color=color, color_active=active))


def repolish(widget) -> None:
    """Restyle a widget after one of the properties the style sheet reads changed."""
    widget.style().unpolish(widget)
    widget.style().polish(widget)
