"""Ids of entries: the day the entry was made and six hex digits, never changed."""

from datetime import datetime


def new_entry_id(created: datetime, token: bytes) -> str:
    """`2026-12-08-7f3a9c` from the time the entry is made and three random bytes."""
    if len(token) != 3:
        raise ValueError("an entry id takes three random bytes")
    return f"{created:%Y-%m-%d}-{token.hex()}"
