"""Attachments of entries as files of this computer: how an entry spells where one is,
and what is there now.

A path inside the journal is kept relative to it, one in the home folder as `~/…`, so a
journal moved or opened on another computer with the same layout still finds them.
A folder's reports are its PDFs and those of its folders, two levels down: a
measurement's folder may hold thousands of data files, so the search stops there.
"""

from __future__ import annotations

from pathlib import Path

from thzlab_core.domain.attachment import Attachment, Kind

REPORT = ".pdf"
DEPTH = 2  # levels of folders under an attached one searched for reports
MAX_REPORTS = 50


class FileAttachments:
    def __init__(self, root: Path):
        self._root = root
        self._home = Path.home().resolve()  # as the paths it spells

    def spell(self, path: Path) -> str:
        path = Path(path).expanduser().resolve()
        if path.is_relative_to(self._root):
            return path.relative_to(self._root).as_posix()
        if path.is_relative_to(self._home):
            return "~/" + path.relative_to(self._home).as_posix()
        return str(path)

    def describe(self, text: str) -> Attachment:
        path = Path(text).expanduser()
        if not path.is_absolute():
            path = self._root / path
        if path.is_dir():
            return Attachment(text, path, Kind.FOLDER, tuple(_reports(path, DEPTH)))
        if path.is_file():
            reports = (path,) if path.suffix.lower() == REPORT else ()
            return Attachment(text, path, Kind.FILE, reports)
        return Attachment(text, path, Kind.MISSING)


def _reports(folder: Path, depth: int) -> list[Path]:
    """PDFs of a folder and of its folders `depth` levels down, by name."""
    found: list[Path] = []
    level = [folder]
    for _ in range(depth + 1):
        below = []
        for current in level:
            try:
                children = sorted(current.iterdir())
            except OSError:  # no permission, or gone meanwhile
                continue
            for child in children:
                if child.name.startswith("."):
                    continue
                if child.is_dir():
                    below.append(child)
                elif child.suffix.lower() == REPORT:
                    found.append(child)
                    if len(found) == MAX_REPORTS:
                        return found
        level = below
    return found
