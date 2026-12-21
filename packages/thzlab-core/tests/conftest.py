import os
from datetime import datetime
from pathlib import Path

import pytest
from PIL import Image

from thzlab_core.compose import init_journal

EXIF_IFD = 0x8769
DATETIME_ORIGINAL = 36867
ORIENTATION = 0x0112


class MemoryKeys:
    """Keys of model servers kept in the test, never in the system's keyring."""

    def __init__(self):
        self.keys: dict[str, str] = {}

    def get(self, name):
        return self.keys.get(name)

    def set(self, name, key):
        self.keys[name] = key

    def delete(self, name):
        self.keys.pop(name, None)


@pytest.fixture
def keys():
    return MemoryKeys()


@pytest.fixture
def photo(tmp_path):
    """Make a JPEG (or another format by suffix) as a phone would: EXIF time, orientation."""
    folder = tmp_path / "camera"
    folder.mkdir()

    def make(
        name: str,
        taken: datetime | None = None,
        size: tuple[int, int] = (300, 200),
        color: tuple[int, int, int] = (250, 250, 240),
        orientation: int | None = None,
    ) -> Path:
        image = Image.new("RGB", size, color)
        exif = Image.Exif()
        if taken:
            exif.get_ifd(EXIF_IFD)[DATETIME_ORIGINAL] = f"{taken:%Y:%m:%d %H:%M:%S}"
        if orientation:
            exif[ORIENTATION] = orientation
        path = folder / name
        image.save(path, exif=exif)
        return path

    return make


@pytest.fixture
def journal(tmp_path):
    journal = init_journal(tmp_path / "journal", "SIS lab", simulate=True)
    yield journal
    journal.close()


@pytest.fixture
def hold(monkeypatch):
    """Keep a file open as another program does (the window reading a photo): Windows
    lets nobody move or delete it meanwhile; elsewhere that refusal is put in."""
    opened = []

    def windows(path: Path) -> None:
        opened.append(path.open("rb"))

    def elsewhere(path: Path) -> None:
        def refusing(real):
            def call(source, *args, **kwargs):
                if Path(source) == path:
                    raise PermissionError(13, "used by another process", str(path))
                return real(source, *args, **kwargs)

            return call

        monkeypatch.setattr(os, "rename", refusing(os.rename))
        monkeypatch.setattr(os, "unlink", refusing(os.unlink))

    yield windows if os.name == "nt" else elsewhere
    for file in opened:
        file.close()
