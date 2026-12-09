# -*- mode: python ; coding: utf-8 -*-
"""PyInstaller build (build.bat, build.sh): three programs over one _internal folder.

ThzLab.exe is windowed: the journal's window. thzlab-cli.exe is a console
program: the command line. thzlab-bot.exe is the Telegram bot, a console
program the window starts as its child (Qt gives a console child of a windowed
program no console window). Windows gives a program either a console or none,
as python.exe and pythonw.exe. The folder takes the name given after --:

    pyinstaller ThzLab.spec -y -- --folder ThzLab
"""

import argparse
import re
import sys

from PyInstaller.utils.hooks import (
    collect_data_files,
    collect_entry_point,
    collect_submodules,
)

options = argparse.ArgumentParser()
options.add_argument("--folder", default="ThzLab")
folder = options.parse_args().folder

# Drawn by assets/make_icon.py: every size in the .ico, the .icns for macOS
icon = "assets/thzlab.ico" if sys.platform == "win32" else "assets/thzlab.icns"
# The digitizing prompt (thzlab_core/prompts/) is read by the window and the
# command line alike
core = collect_data_files("thzlab_core")
# The window's icons and web/: the viewer's page and mermaid.js in web/vendor/
# when scripts/fetch_web_assets.py fetched it (build.sh and build.bat do)
datas = [("assets", "assets")] + core + collect_data_files("thzlab_gui")
datas += collect_data_files("qtawesome")
# Keys of model servers live in the system's keyring: keyring finds its
# backends (Windows Credential Locker, macOS Keychain) by their entry points
keyrings, keyring_modules = collect_entry_point("keyring.backends")
# HEIC photos of a phone open through pillow_heif's plugin, imported by name
heif = collect_submodules("pillow_heif")
# QtWebEngine (the viewer) comes with PySide6's hooks: its process and resources.
# It links QtQuick, QtQml and QtQuickWidgets, which come as its libraries all the
# same; the hooks of these Python modules would add every QML plugin and the Qt
# modules they link (Qt3D, Quick3D, Charts, Multimedia…), which no window loads.
UNUSED_QT = [
    "PySide6.QtDataVisualization",
    "PySide6.QtQml",
    "PySide6.QtQuick",
    "PySide6.QtQuickWidgets",
]
# Chromium's UI strings: its fallback and the language of the window's people
WEBENGINE_LOCALES = {"en-US.pak", "ru.pak"}
# Plugins of QtGui's hook that no window loads (PDF as an image format, the
# virtual keyboard) and the Qt libraries only they link: libqpdf.dylib, qpdf.dll,
# Qt6VirtualKeyboard… QtPdf itself stays: the entry's reports are shown with it.
UNUSED_BINARY = re.compile(
    r"(^|/)(lib)?(qpdf|qtvirtualkeyboardplugin|Qt6?VirtualKeyboard)(\.|/|$)"
)


def needed(entry):
    """A file the window uses: not Qt's translations (it installs no translator),
    not the locales of Chromium but those above, not its devtools, not the
    binaries above."""
    name = entry[0].replace("\\", "/")
    base = name.rsplit("/", 1)[-1]
    if "/qtwebengine_locales/" in name:
        return base in WEBENGINE_LOCALES
    if UNUSED_BINARY.search(name):
        return False
    return not base.endswith(".qm") and base != "qtwebengine_devtools_resources.pak"


window = Analysis(
    ["main.py"],
    datas=datas + keyrings,
    hiddenimports=keyring_modules + heif,
    excludes=UNUSED_QT,
)
window.datas = [entry for entry in window.datas if needed(entry)]
window.binaries = [entry for entry in window.binaries if needed(entry)]
cli = Analysis(
    ["cli_main.py"],
    datas=core + keyrings,
    hiddenimports=keyring_modules + heif,
)
# aiogram talks to Telegram over aiohttp, which verifies it with certifi's CA bundle
# (brought by PyInstaller's certifi hook)
bot = Analysis(
    ["bot_main.py"],
    datas=core + keyrings,
    hiddenimports=keyring_modules + heif,
)


def program(analysis, name, console):
    return EXE(
        PYZ(analysis.pure),
        analysis.scripts,
        [],
        exclude_binaries=True,
        name=name,
        console=console,
        icon=[icon],
    )


programs = COLLECT(
    program(window, "ThzLab", console=False),
    program(cli, "thzlab-cli", console=True),
    program(bot, "thzlab-bot", console=True),
    window.binaries,
    window.datas,
    cli.binaries,
    cli.datas,
    bot.binaries,
    bot.datas,
    name=folder,
)
if sys.platform == "darwin":
    BUNDLE(programs, name=f"{folder}.app", icon=icon)
