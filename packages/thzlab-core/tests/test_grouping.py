from datetime import datetime, timedelta, timezone
from pathlib import Path

from thzlab_core.domain.grouping import (
    InboxItem,
    in_order,
    suggest_groups,
    time_in_name,
)

START = datetime(2026, 12, 8, 14, 0, tzinfo=timezone.utc)


def item(name: str, minutes: float) -> InboxItem:
    return InboxItem(Path(name), START + timedelta(minutes=minutes), 1, name)


def test_photos_taken_one_after_another_are_one_group():
    items = [item("c", 30), item("a", 0), item("b", 4), item("d", 31)]
    groups = suggest_groups(items, timedelta(minutes=10))
    assert [[i.name for i in group] for group in groups] == [["a", "b"], ["c", "d"]]


def test_no_photos_no_groups():
    assert suggest_groups([]) == []


def test_the_time_a_photos_name_tells():
    assert time_in_name("IMG_20261208_143012.jpg") == datetime(2026, 12, 8, 14, 30, 12)
    assert time_in_name("PXL_20261208_143012345.jpg") == datetime(
        2026, 12, 8, 14, 30, 12
    )
    assert time_in_name("20261208_143012.jpg") == datetime(2026, 12, 8, 14, 30, 12)
    assert time_in_name("photo_2026-12-08_14-30-12 (2).jpg") == datetime(
        2026, 12, 8, 14, 30, 12
    )
    assert time_in_name("WhatsApp Image 2026-12-08 at 14.30.12.jpeg") == datetime(
        2026, 12, 8, 14, 30, 12
    )
    assert time_in_name("Снимок экрана 2026-12-08 в 14.30.12.png") == datetime(
        2026, 12, 8, 14, 30, 12
    )
    assert time_in_name("IMG_20261208_1430.jpg") == datetime(2026, 12, 8, 14, 30)
    assert time_in_name("IMG-20261208-WA0003.jpg") == datetime(2026, 12, 8)
    assert time_in_name("08.12.2026 14.30.12.jpg") == datetime(2026, 12, 8, 14, 30, 12)
    assert time_in_name("скан 2026-02-30 и 2026-03-01.jpg") == datetime(2026, 3, 1)
    for name in ("IMG_0412.HEIC", "DSC_2026.jpg", "p1.jpg", "IMG_202612081.jpg"):
        assert time_in_name(name) is None, name


def test_photos_taken_at_one_time_go_by_name():
    items = [item("b", 0), item("a", 0), item("c", -1)]
    assert [i.name for i in in_order(items)] == ["c", "a", "b"]
