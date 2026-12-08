"""Model servers: OpenAI-compatible APIs a person set up, and which one digitizes.

They belong to the person, not to a journal: `providers.toml` in the program's settings,
keys in the system's keyring.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, replace
from typing import Protocol

from thzlab_core.application.errors import ProviderError
from thzlab_core.application.ports import Digitizer


@dataclass(frozen=True)
class Provider:
    name: str
    base_url: str  # `https://api.openai.com/v1`: `/chat/completions` is added to it
    model: str
    has_key: bool = False


class ProviderStore(Protocol):
    def load(self) -> tuple[list[Provider], str | None]:
        """The providers and the name of the default one."""

    def save(self, providers: list[Provider], default: str | None) -> None:
        ...


class Keys(Protocol):
    def get(self, name: str) -> str | None:
        ...

    def set(self, name: str, key: str) -> None:
        ...

    def delete(self, name: str) -> None:
        ...


class Providers:
    def __init__(
        self,
        store: ProviderStore,
        keys: Keys,
        make: Callable[[Provider, str | None], Digitizer],
    ):
        self._store = store
        self._keys = keys
        self._make = make

    def all(self) -> list[Provider]:
        providers, _ = self._store.load()
        return [
            replace(p, has_key=self._keys.get(p.name) is not None) for p in providers
        ]

    def default(self) -> Provider | None:
        """The one chosen as default, else the first."""
        providers, default = self._store.load()
        chosen = next((p for p in providers if p.name == default), None)
        return chosen or (providers[0] if providers else None)

    def get(self, name: str) -> Provider:
        for provider in self.all():
            if provider.name == name:
                return provider
        raise ProviderError(
            f"no model server {name!r}; add it with `thzlab providers add`"
        )

    def add(
        self,
        name: str,
        base_url: str,
        model: str,
        key: str | None = None,
        make_default: bool = False,
    ) -> Provider:
        """Add a server, or change the one of this name; its key goes to the keyring."""
        if not name.strip():
            raise ProviderError("a model server needs a name")
        providers, default = self._store.load()
        provider = Provider(name.strip(), base_url.strip().rstrip("/"), model.strip())
        providers = [p for p in providers if p.name != provider.name] + [provider]
        if key:
            self._keys.set(provider.name, key)
        self._store.save(providers, provider.name if make_default else default)
        return self.get(provider.name)

    def remove(self, name: str) -> None:
        providers, default = self._store.load()
        if not any(p.name == name for p in providers):
            raise ProviderError(f"no model server {name!r}")
        self._keys.delete(name)
        self._store.save(
            [p for p in providers if p.name != name],
            None if default == name else default,
        )

    def set_default(self, name: str) -> None:
        providers, _ = self._store.load()
        if not any(p.name == name for p in providers):
            raise ProviderError(f"no model server {name!r}")
        self._store.save(providers, name)

    def digitizer(self, name: str | None = None) -> Digitizer:
        """The model of a server (the default one when no name is given)."""
        provider = self.get(name) if name else self.default()
        if provider is None:
            raise ProviderError(
                "no model server set up: add one with `thzlab providers add` "
                "or in Settings → Models"
            )
        return self._make(provider, self._keys.get(provider.name))

    def check(self, name: str | None = None) -> str:
        """Ask a server's model a tiny question with a picture; its answer."""
        return self.digitizer(name).check()
