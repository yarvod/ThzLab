"""The window's settings (QSettings): every key is named here and nowhere else."""

from pathlib import Path

from PySide6.QtCore import QSettings

ORGANIZATION = "ThzLab"
APPLICATION = "ThzLab"

LAST_JOURNAL = "journal/last"
RECENT_JOURNALS = "journal/recent"
CHECK_UPDATES = "updates/check_at_start"
PRERELEASES = "updates/prereleases"
GEOMETRY = "window/geometry"
SPLITTERS = "window/splitters"
EDITOR = "programs/editor"  # the program chosen to open folders for want of VS Code
BOT_AT_START = "bot/start_with_window"  # the Telegram bot starts as a journal opens

RECENT_COUNT = 8


def settings() -> QSettings:
    """INI files in the person's settings folder (tests point QSettings elsewhere)."""
    return QSettings(
        QSettings.IniFormat, QSettings.UserScope, ORGANIZATION, APPLICATION
    )


def flag(key: str, default: bool) -> bool:
    value = settings().value(key, default)
    return value if isinstance(value, bool) else str(value).lower() == "true"


def set_flag(key: str, value: bool) -> None:
    settings().setValue(key, value)


def last_journal() -> Path | None:
    value = settings().value(LAST_JOURNAL, "")
    return Path(value) if value else None


def recent_journals() -> list[Path]:
    value = settings().value(RECENT_JOURNALS, [])
    paths = [value] if isinstance(value, str) else list(value or [])
    return [Path(p) for p in paths if p]


def remember_journal(path: Path) -> None:
    """The journal opened last, first among the recent ones."""
    kept = [p for p in recent_journals() if p != path]
    store = settings()
    store.setValue(LAST_JOURNAL, str(path))
    store.setValue(RECENT_JOURNALS, [str(p) for p in [path, *kept][:RECENT_COUNT]])


def editor_program() -> str | None:
    """The program a person chose for want of VS Code, while it is there."""
    value = settings().value(EDITOR, "")
    return value if value and Path(value).exists() else None


def set_editor_program(program: str | None) -> None:
    if program:
        settings().setValue(EDITOR, program)
    else:
        settings().remove(EDITOR)


def splitter_state(name: str):
    return settings().value(f"{SPLITTERS}/{name}")


def set_splitter_state(name: str, state) -> None:
    settings().setValue(f"{SPLITTERS}/{name}", state)
