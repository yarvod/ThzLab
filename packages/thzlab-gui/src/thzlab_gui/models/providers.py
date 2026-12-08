"""The person's model servers for Settings: list, add, remove, the default, and a check
that a server answers (in the background)."""

from __future__ import annotations

from PySide6.QtCore import QObject, Signal
from thzlab_core.application.providers import Kind, Provider, Providers

from thzlab_gui.models.workers import Outcome, Workers


class ProvidersModel(QObject):
    changed = Signal()
    checked = Signal(str, bool, str)  # name, answered, its answer or why not

    def __init__(self, providers: Providers, parent: QObject | None = None):
        super().__init__(parent)
        self._providers = providers
        self._workers = Workers(1, self)
        self._workers.done.connect(self._checked)

    def all(self) -> list[Provider]:
        return self._providers.all()

    def default(self) -> Provider | None:
        return self._providers.default()

    def add(
        self,
        name: str,
        base_url: str,
        model: str,
        key: str,
        make_default: bool,
        kind: Kind = Kind.API,
        command: str = "",
    ) -> Provider:
        """Add or change a server; an empty key keeps the one it has."""
        provider = self._providers.add(
            name, base_url, model, key or None, make_default, kind, command
        )
        self.changed.emit()
        return provider

    def remove(self, name: str) -> None:
        self._providers.remove(name)
        self.changed.emit()

    def set_default(self, name: str) -> None:
        self._providers.set_default(name)
        self.changed.emit()

    def check(self, name: str) -> None:
        self._workers.start(name, lambda: self._providers.check(name))

    @property
    def pending(self) -> int:
        return self._workers.pending

    def _checked(self, outcome: Outcome) -> None:
        if outcome.failed:
            self.checked.emit(outcome.key, False, outcome.message)
        else:
            self.checked.emit(outcome.key, True, outcome.result)
