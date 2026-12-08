from datetime import datetime

import keyring
import pytest
from keyring.backend import KeyringBackend
from PIL import Image

EXIF_IFD = 0x8769
DATETIME_ORIGINAL = 36867


class MemoryKeyring(KeyringBackend):
    """Keys kept in the test, never in the system's keyring."""

    priority = 1

    def __init__(self):
        super().__init__()
        self.keys: dict[tuple[str, str], str] = {}

    def get_password(self, service, username):
        return self.keys.get((service, username))

    def set_password(self, service, username, password):
        self.keys[(service, username)] = password

    def delete_password(self, service, username):
        self.keys.pop((service, username), None)


@pytest.fixture(autouse=True)
def isolated(tmp_path, monkeypatch):
    """The command's settings, keys and current folder belong to the test."""
    monkeypatch.setenv("THZLAB_CONFIG_DIR", str(tmp_path / "config"))
    monkeypatch.delenv("THZLAB_JOURNAL", raising=False)
    monkeypatch.chdir(tmp_path)
    previous = keyring.get_keyring()
    memory = MemoryKeyring()
    keyring.set_keyring(memory)
    yield memory
    keyring.set_keyring(previous)


@pytest.fixture
def photos(tmp_path):
    """Two pages photographed a minute apart."""
    folder = tmp_path / "camera"
    folder.mkdir()
    paths = []
    for i in range(2):
        image = Image.new("RGB", (200, 300), (250, 250 - i, 240))
        exif = Image.Exif()
        exif.get_ifd(EXIF_IFD)[
            DATETIME_ORIGINAL
        ] = f"{datetime(2026, 12, 8, 14, 30 + i):%Y:%m:%d %H:%M:%S}"
        paths.append(folder / f"IMG_{i}.jpg")
        image.save(paths[-1], exif=exif)
    return paths
