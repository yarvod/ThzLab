"""Photos a person sends, kept for each chat until they are read or thrown away.

Photos taken together go to the model together, which splits them into entries by the
dates on the pages; Telegram sends an album as one message per photo and never says
that it ended, and pages come in several messages as well. So the photos of a chat
gather until the person asks to read them.
"""

from __future__ import annotations

import asyncio
import itertools
import shutil
from collections import defaultdict
from dataclasses import dataclass, field
from pathlib import Path

from thzlab_core.adapters.files import unique


@dataclass
class Batch:
    """The photos of one chat, downloaded into a folder of their own."""

    folder: Path
    photos: list[Path] = field(default_factory=list)
    captions: list[str] = field(default_factory=list)
    status: int | None = None  # the bot's message with the buttons, once sent

    @property
    def hint(self) -> str:
        """What the person wrote under the photos: a hint for the model."""
        return "\n".join(self.captions)

    def place(self, name: str) -> Path:
        """Where a photo of this name is downloaded to: a name of its own."""
        self.folder.mkdir(parents=True, exist_ok=True)
        return unique(self.folder / name)

    def add(self, photo: Path, caption: str) -> None:
        self.photos.append(photo)
        if caption.strip():
            self.captions.append(caption.strip())

    def discard(self) -> None:
        """Its files: read into the journal (which copied them) or thrown away."""
        if self.folder.exists():
            shutil.rmtree(self.folder)


class Batches:
    """The batch of every chat; a chat's lock keeps the photos of an album, handled
    at once, from starting two batches."""

    def __init__(self, folder: Path):
        self._folder = folder
        self._batches: dict[int, Batch] = {}
        self._locks: defaultdict[int, asyncio.Lock] = defaultdict(asyncio.Lock)
        self._numbers = itertools.count(1)

    def lock(self, chat: int) -> asyncio.Lock:
        return self._locks[chat]

    def of(self, chat: int) -> Batch:
        """The chat's batch, a new one when it has none."""
        if chat not in self._batches:
            folder = self._folder / f"{chat}-{next(self._numbers)}"
            self._batches[chat] = Batch(folder)
        return self._batches[chat]

    def take(self, chat: int) -> Batch | None:
        """The chat's batch, to be read or thrown away; the next photo starts another."""
        return self._batches.pop(chat, None)
