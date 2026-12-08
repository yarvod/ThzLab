from datetime import datetime, timedelta, timezone
from pathlib import Path

from thzlab_core.domain.grouping import InboxItem, suggest_groups

START = datetime(2026, 12, 8, 14, 0, tzinfo=timezone.utc)


def item(name: str, minutes: float) -> InboxItem:
    return InboxItem(Path(name), START + timedelta(minutes=minutes), 1, name)


def test_photos_taken_one_after_another_are_one_group():
    items = [item("c", 30), item("a", 0), item("b", 4), item("d", 31)]
    groups = suggest_groups(items, timedelta(minutes=10))
    assert [[i.name for i in group] for group in groups] == [["a", "b"], ["c", "d"]]


def test_no_photos_no_groups():
    assert suggest_groups([]) == []
