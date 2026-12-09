"""Other programs of this computer for what is attached to an entry: the system's own (a
folder in its file manager, a report in its PDF viewer) and VS Code for a measurement's
folder; and ThzLab's own Telegram bot, which the window starts as its child.

VS Code opens by its command (`Code.exe` where Windows installs it, else `code` in PATH,
else inside its app bundle on macOS); without it a person picks a program once, kept in
the settings (`settings.EDITOR`)."""

from __future__ import annotations

import importlib.util
import os
import shutil
import sys
from pathlib import Path

from PySide6.QtCore import QProcess, QUrl
from PySide6.QtGui import QDesktopServices

MAC_CODE = Path("/Applications/Visual Studio Code.app/Contents/Resources/app/bin/code")
BOT_MODULE = "thzlab_bot"
BOT_PROGRAM = "thzlab-bot"  # the build's program beside the window's


def _windows_code() -> list[Path]:
    # `code` in PATH on Windows is code.cmd: started apart it flashes a console window
    places = [os.environ.get("LOCALAPPDATA"), os.environ.get("ProgramFiles")]
    return [
        Path(place) / sub / "Microsoft VS Code" / "Code.exe"
        for place, sub in zip(places, ("Programs", ""))
        if place
    ]


def code_command() -> str | None:
    """VS Code's command, None where it is not found."""
    first = _windows_code() if sys.platform == "win32" else []
    later = [MAC_CODE] if sys.platform == "darwin" else []
    for path in first:
        if path.is_file():
            return str(path)
    found = shutil.which("code")
    if found is not None:
        return found
    for path in later:
        if path.is_file():
            return str(path)
    return None


def editor_command(
    path: Path, code: str | None, chosen: str | None
) -> list[str] | None:
    """How VS Code, or the program chosen for want of it, opens a folder or a file; None
    with neither. An app bundle on macOS opens through `open -a`."""
    if code is not None:
        return [code, str(path)]
    if chosen is None:
        return None
    if sys.platform == "darwin" and chosen.endswith(".app"):
        return ["open", "-a", chosen, str(path)]
    return [chosen, str(path)]


def start(command: list[str]) -> bool:
    """Starts a program apart from this one (it outlives the window)."""
    started, _pid = QProcess.startDetached(command[0], command[1:])
    return started


def open_in_system(path: Path) -> bool:
    """A folder in the file manager, a file in the program the system gives it."""
    return QDesktopServices.openUrl(QUrl.fromLocalFile(str(path)))


def bot_command() -> list[str] | None:
    """How the window starts the Telegram bot: a build's thzlab-bot program beside its
    own, else the bot's module in this Python (found, never imported: the window does
    not load aiogram); None where the bot is not installed."""
    if getattr(sys, "frozen", False):
        suffix = ".exe" if sys.platform == "win32" else ""
        program = Path(sys.executable).resolve().with_name(BOT_PROGRAM + suffix)
        return [str(program)] if program.is_file() else None
    if importlib.util.find_spec(BOT_MODULE) is None:
        return None
    return [sys.executable, "-m", BOT_MODULE]
