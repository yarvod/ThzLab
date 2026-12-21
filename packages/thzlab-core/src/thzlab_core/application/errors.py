"""What a journal cannot do, said so that a person knows what to change."""


class JournalError(Exception):
    """The base of everything the journal refuses or fails at."""


class NotAJournal(JournalError):
    """The folder has no `thzlab.toml`."""


class EntryNotFound(JournalError):
    def __init__(self, entry_id: str):
        super().__init__(f"no entry {entry_id} in the journal")
        self.entry_id = entry_id


class BrokenEntry(JournalError):
    """An `entry.md` that cannot be read (edited by hand, say)."""

    def __init__(self, entry_id: str, reason: str):
        super().__init__(f"entry {entry_id}: {reason}")
        self.entry_id = entry_id
        self.reason = reason


class ImageError(JournalError):
    """A photo that cannot be opened."""


class PhotosNotTaken(JournalError):
    """Photos that could not be put into an entry (another program has one open, the
    disk is full): none of them was, and they are where they were."""


class DigitizeError(JournalError):
    """The model did not read the pages: the server, the key, the model or its answer.
    What it was told and what it answered, when it came that far, are kept with it."""

    def __init__(self, message: str, *, prompt: str = "", raw: str = ""):
        super().__init__(message)
        self.prompt = prompt
        self.raw = raw


class ProviderError(JournalError):
    """No such model server, or none set up."""


class BotError(JournalError):
    """The Telegram bot's token or the people it talks to: missing or not Telegram's."""
