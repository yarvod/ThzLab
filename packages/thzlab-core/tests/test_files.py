import json
from datetime import date, datetime, timedelta, timezone

import pytest

from thzlab_core.adapters.files import FIELDS, FileStore, parse_entry, render_entry
from thzlab_core.application.errors import (
    BrokenEntry,
    EntryNotFound,
    PhotosNotTaken,
)
from thzlab_core.domain.entry import Entry, Status

MSK = timezone(timedelta(hours=3))
NOW = datetime(2026, 12, 8, 14, 32, 10, tzinfo=MSK)

ENTRY = Entry(
    id="2026-12-08-7f3a9c",
    title="IV-кривые смесителя №4",
    date=date(2026, 12, 8),
    created=NOW,
    updated=NOW,
    status=Status.READY,
    tags=("sis", "iv"),
    attachments=("~/data/2026-12-08", "reports/iv.pdf"),
    images=("pages/p1.jpg", "pages/p2.jpg"),
    photos=("photos/f1.jpg",),
    rotations=(("pages/p2.jpg", 270), ("photos/f1.jpg", 90)),
    summary="Сняли IV при 4.2 K: щель 2.8 мВ.\nВторая строка.",
    body="## IV\n\n| Vb, mV | I, uA |\n|---|---|\n| 2,8 | ⟦?41⟧ |\n",
)


def test_front_matter_in_its_order_and_back():
    text = render_entry(ENTRY)
    keys = [line.split(":")[0] for line in text.split("---")[1].strip().splitlines()]
    assert keys == list(FIELDS)
    assert "created: 2026-12-08T14:32:10+03:00" in text
    assert "tags: [sis, iv]" in text
    assert "photos: [photos/f1.jpg]" in text
    assert "rotations: {pages/p2.jpg: 270, photos/f1.jpg: 90}" in text
    assert text.endswith("---\n\n" + ENTRY.body)
    assert parse_entry(ENTRY.id, text, NOW) == ENTRY


def test_odd_titles_survive():
    for title in ("2026-12-08", "a: b", "#tag", "", "yes"):
        entry = Entry(id="x", title=title, created=NOW, updated=NOW)
        assert parse_entry("x", render_entry(entry), NOW).title == title


def test_a_hand_written_file_without_front_matter():
    entry = parse_entry("notes", "# Заметка\n\nтекст\n", NOW)
    assert entry.status is Status.READY
    assert entry.created == NOW and entry.body == "# Заметка\n\nтекст\n"


@pytest.mark.parametrize("written", ["draft", "reviewed"])
def test_entries_written_while_drafts_waited_are_entries_like_any(written):
    """What the model read once waited as a draft for a person to accept it: drafts
    and accepted entries of those journals read as entries of the journal."""
    text = render_entry(ENTRY).replace("status: ready", f"status: {written}")
    assert f"status: {written}" in text
    assert parse_entry(ENTRY.id, text, NOW) == ENTRY


@pytest.mark.parametrize(
    "text",
    [
        "---\ntitle: [unclosed\n---\n",
        "---\n- a list\n---\n",
        "---\nstatus: lost\n---\n",
        "---\ntitle: x\n",
        "---\nimages: [p.jpg]\nrotations: {p.jpg: 45}\n---\n",
        "---\nrotations: [p.jpg]\n---\n",
    ],
)
def test_broken_front_matter_is_named(text):
    with pytest.raises(BrokenEntry):
        parse_entry("x", text, NOW)


def test_write_derives_data_and_keeps_history(tmp_path):
    store = FileStore(tmp_path)
    stamp = store.write(ENTRY, keep_history=True)
    assert store.stamps() == {ENTRY.id: stamp}
    assert store.read(ENTRY.id) == ENTRY
    data = json.loads(
        (store.entry_dir(ENTRY.id) / "data.json").read_text(encoding="utf-8")
    )
    assert data["tables"][0]["rows"] == [[2.8, 41.0]]
    assert data["tables"][0]["doubts"] == [[0, 1]]
    assert store.versions(ENTRY.id) == []

    store.write(
        ENTRY.__class__(**{**ENTRY.__dict__, "title": "Другое"}), keep_history=True
    )
    (version,) = store.versions(ENTRY.id)
    assert store.read_version(ENTRY.id, version.name).title == ENTRY.title
    assert store.read(ENTRY.id).title == "Другое"


def test_pages_numbered_on_and_trash(tmp_path):
    store = FileStore(tmp_path)
    photos = []
    for name in ("a.JPG", "b.heic"):
        photos.append(tmp_path / name)
        photos[-1].write_bytes(b"x")
    assert store.add_pages("e", photos[:1]) == ("pages/p1.jpg",)
    assert store.add_pages("e", photos[1:]) == ("pages/p2.heic",)
    assert not photos[0].exists()
    setup = tmp_path / "setup.png"
    setup.write_bytes(b"x")
    assert store.copy_photos("e", [setup]) == ("photos/f1.png",)
    assert setup.exists()
    assert sorted(p.name for p in store.picture_files()) == [
        "f1.png",
        "p1.jpg",
        "p2.heic",
    ]
    store.write(Entry(id="e", created=NOW, updated=NOW), keep_history=False)
    store.trash("e")
    assert not store.exists("e")
    assert (tmp_path / ".trash" / "entries" / "e" / "pages" / "p1.jpg").exists()
    with pytest.raises(EntryNotFound):
        store.read("e")


def test_photos_go_into_an_entry_all_or_none(tmp_path, hold):
    store = FileStore(tmp_path)
    photos = [tmp_path / name for name in ("a.jpg", "b.jpg", "c.jpg")]
    for photo in photos:
        photo.write_bytes(photo.name.encode())
    hold(photos[1])

    with pytest.raises(PhotosNotTaken, match="b.jpg"):
        store.add_pages("new", photos)
    assert [p.read_bytes() for p in photos] == [b"a.jpg", b"b.jpg", b"c.jpg"]
    assert not store.exists("new")

    store.add_pages("e", photos[2:])
    with pytest.raises(PhotosNotTaken):
        store.add_photos("e", photos[:2])
    assert photos[0].exists() and photos[1].exists()
    assert [p.name for p in store.picture_files()] == ["p1.jpg"]
    assert not (store.entry_dir("e") / "photos").exists()


@pytest.mark.parametrize("copied", [True, False])
def test_an_entry_not_written_leaves_its_photos_where_they_were(
    tmp_path, monkeypatch, copied
):
    store = FileStore(tmp_path)
    photo = tmp_path / "a.jpg"
    photo.write_bytes(b"x")

    def full(*_):
        raise OSError(28, "No space left on device")

    monkeypatch.setattr("thzlab_core.adapters.files.write_atomic", full)
    with pytest.raises(PhotosNotTaken, match="No space left"):
        store.create(
            Entry(id="e", created=NOW, updated=NOW), [photo], [photo] if copied else []
        )

    assert photo.read_bytes() == b"x"
    assert not store.exists("e")


def test_rotations_are_of_the_entrys_own_pages_only():
    entry = Entry(
        id="x",
        created=NOW,
        updated=NOW,
        images=("pages/p1.jpg", "pages/p2.jpg"),
        rotations=(("pages/p2.jpg", -90), ("pages/p9.jpg", 90), ("pages/p1.jpg", 360)),
    )
    assert entry.rotations == (("pages/p2.jpg", 270),)
    assert parse_entry("x", render_entry(entry), NOW) == entry
    plain = Entry(id="x", created=NOW, updated=NOW)
    assert "rotations: {}" in render_entry(plain)
