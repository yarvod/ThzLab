import sys
from pathlib import Path

import keyring
import pytest
from keyring.backend import KeyringBackend

# The tests import fake_telegram.py from here. Appended: a folder first in the path
# would give its conftest.py to `from conftest import` of the window's tests
sys.path.append(str(Path(__file__).parent))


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
    """The bot's settings, keys and current folder belong to the test."""
    monkeypatch.setenv("THZLAB_CONFIG_DIR", str(tmp_path / "config"))
    monkeypatch.delenv("THZLAB_JOURNAL", raising=False)
    monkeypatch.chdir(tmp_path)
    previous = keyring.get_keyring()
    memory = MemoryKeyring()
    keyring.set_keyring(memory)
    yield memory
    keyring.set_keyring(previous)


@pytest.fixture
def journal(tmp_path):
    from thzlab_core.compose import init_journal

    opened = init_journal(tmp_path / "journal", "Тест", simulate=True)
    yield opened
    opened.close()
