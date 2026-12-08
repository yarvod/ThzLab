"""What the right part of the window shows: one screen at a time, named here."""

import enum


class Screen(enum.Enum):
    ENTRIES = "entries"  # the list of entries and the one open
    INBOX = "inbox"  # photos waiting to become entries
    REVIEW = "review"  # a draft beside its photos: the main screen
    TABLES = "tables"  # the tables of the entries found
    CALENDAR = "calendar"  # entries by day
    NOTEBOOK = "notebook"  # a paper notebook's pages: which are digitized
