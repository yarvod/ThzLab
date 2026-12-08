import pytest

from thzlab_core.adapters.codex_digitizer import CodexDigitizer
from thzlab_core.adapters.config import ProvidersFile
from thzlab_core.adapters.simulated import SimulatedDigitizer
from thzlab_core.application.errors import ProviderError
from thzlab_core.application.providers import CODEX_COMMAND, Kind, Providers
from thzlab_core.compose import digitizer_for


@pytest.fixture
def made():
    return []


@pytest.fixture
def providers(tmp_path, keys, made):
    def make(provider, key):
        made.append((provider, key))
        return SimulatedDigitizer()

    return Providers(ProvidersFile(tmp_path), keys, make)


def test_servers_with_keys_in_the_keyring_not_the_file(tmp_path, providers, keys, made):
    providers.add("openai", "https://api.openai.com/v1/", "gpt-4.1", key="sk-1")
    providers.add("local", "http://localhost:11434/v1", "qwen2.5vl")
    assert "sk-1" not in (tmp_path / "providers.toml").read_text(encoding="utf-8")
    assert [(p.name, p.base_url, p.has_key) for p in providers.all()] == [
        ("openai", "https://api.openai.com/v1", True),
        ("local", "http://localhost:11434/v1", False),
    ]
    assert providers.default().name == "openai"  # the first, until one is chosen
    providers.set_default("local")
    assert providers.default().name == "local"

    providers.digitizer()
    providers.digitizer("openai")
    assert [(p.name, key) for p, key in made] == [("local", None), ("openai", "sk-1")]
    assert providers.check() == "OK (simulated)"

    providers.remove("openai")
    assert keys.keys == {}
    assert [p.name for p in providers.all()] == ["local"]


def test_no_server_says_how_to_add_one(providers):
    with pytest.raises(ProviderError, match="providers add"):
        providers.digitizer()
    with pytest.raises(ProviderError):
        providers.remove("none")


def test_codex_kept_with_its_adapters_command(tmp_path, keys):
    providers = Providers(ProvidersFile(tmp_path), keys, digitizer_for)
    providers.add("codex", "", "", kind=Kind.CODEX)
    providers.add("mine", "", "gpt-b", kind=Kind.CODEX, command='"/opt/x y/acp" -v')
    text = (tmp_path / "providers.toml").read_text(encoding="utf-8")
    assert 'kind = "codex"' in text and "base_url" not in text
    codex, mine = providers.all()
    assert (codex.kind, codex.where, codex.has_key) == (
        Kind.CODEX,
        CODEX_COMMAND,
        False,
    )
    assert (mine.model, mine.where) == ("gpt-b", '"/opt/x y/acp" -v')
    digitizer = providers.digitizer("mine")
    assert isinstance(digitizer, CodexDigitizer)
    assert (digitizer.command, digitizer.model) == ('"/opt/x y/acp" -v', "gpt-b")


def test_servers_of_an_older_version_are_read_as_apis(tmp_path, keys):
    (tmp_path / "providers.toml").write_text(
        'default = "openai"\n\n[[providers]]\nname = "openai"\n'
        'base_url = "https://api.openai.com/v1"\nmodel = "gpt-4.1"\n',
        encoding="utf-8",
    )
    (provider,) = Providers(ProvidersFile(tmp_path), keys, digitizer_for).all()
    assert (provider.kind, provider.where) == (Kind.API, "https://api.openai.com/v1")
