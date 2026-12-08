# -*- mode: python ; coding: utf-8 -*-
"""PyInstaller build (build.bat, build.sh): two programs over one _internal folder.

ThzLab.exe is windowed: the journal's window. thzlab-cli.exe is a console
program: the command line. Windows gives a program either a console or none,
as python.exe and pythonw.exe. The folder takes the name given after --:

    pyinstaller ThzLab.spec -y -- --folder ThzLab
"""

import argparse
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
# QtWebEngine (the viewer) comes with PySide6's hooks: its process and resources
window = Analysis(
    ["main.py"],
    datas=datas + keyrings,
    hiddenimports=keyring_modules + heif,
)
cli = Analysis(
    ["cli_main.py"],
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
    window.binaries,
    window.datas,
    cli.binaries,
    cli.datas,
    name=folder,
)
if sys.platform == "darwin":
    BUNDLE(programs, name=f"{folder}.app", icon=icon)
