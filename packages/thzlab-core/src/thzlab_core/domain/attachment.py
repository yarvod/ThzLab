"""What is attached to an entry: a measurement's folder, a report, any file of this
computer. The entry keeps where it is as written (`Entry.attachments`); what is there
now is told by an adapter as an `Attachment`."""

from __future__ import annotations

import enum
from dataclasses import dataclass
from pathlib import Path


class Kind(enum.StrEnum):
    FOLDER = "folder"
    FILE = "file"
    MISSING = "missing"  # moved, deleted, or on another computer


@dataclass(frozen=True)
class Attachment:
    text: str  # as the entry keeps it: in the journal, `~/…` or absolute
    path: Path  # where it is on this computer
    kind: Kind
    reports: tuple[Path, ...] = ()  # PDFs: the file itself, or those in the folder

    @property
    def name(self) -> str:
        return self.path.name or self.text
