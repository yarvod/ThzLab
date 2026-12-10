"""What the right part of the window shows: one screen at a time, named here."""

import enum


class Screen(enum.Enum):
    ENTRIES = "entries"  # the list of entries and the one open
    INBOX = "inbox"  # photos waiting to become entries, and the model's queue
    EDITOR = "editor"  # an entry beside its photos, to correct it
    TABLES = "tables"  # the tables of the entries found
    CALENDAR = "calendar"  # entries by day
