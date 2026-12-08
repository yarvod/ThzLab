import os
import threading
from dataclasses import replace
from datetime import date, datetime, timedelta

import pytest

from thzlab_core.adapters.simulated import SimulatedDigitizer
from thzlab_core.application.errors import DigitizeError, JournalError, NotAJournal
from thzlab_core.compose import find_journal, init_journal, open_journal
from thzlab_core.domain.attachment import Kind
from thzlab_core.domain.entry import Status

TAKEN = datetime(2026, 12, 8, 14, 31).astimezone()


def digitized_entry(journal, photo, name="p.jpg", taken=TAKEN):
    items = journal.add_to_inbox([photo(name, taken)])
    entry = journal.create_entry(items)
    (draft,) = journal.digitize(entry.id)
    return draft


def test_init_makes_a_journal_and_finds_it_from_below(tmp_path):
    journal = init_journal(tmp_path / "j", "SIS lab")
    assert journal.info.name == "SIS lab"
    assert (tmp_path / "j" / ".gitignore").read_text(
        encoding="utf-8"
    ) == ".thzlab/\n.trash/\n"
    (tmp_path / "j" / "entries" / "deep").mkdir()
    assert find_journal(tmp_path / "j" / "entries" / "deep") == tmp_path / "j"
    assert find_journal(tmp_path) is None
    with pytest.raises(JournalError):
        init_journal(tmp_path / "j")
    with pytest.raises(NotAJournal):
        open_journal(tmp_path)
    journal.close()


def test_inbox_skips_photos_it_has(journal, photo):
    first = photo("a.jpg", TAKEN)
    second = photo("b.jpg", TAKEN + timedelta(minutes=2), color=(1, 2, 3))
    added = journal.add_to_inbox([first.parent])
    assert [i.name for i in added] == ["a.jpg", "b.jpg"]
    assert added[0].taken_at == TAKEN
    assert journal.add_to_inbox([first, second]) == []
    assert first.exists()  # copied, never taken from where it was


def test_photos_of_an_entry_are_not_imported_again(journal, photo):
    entry = digitized_entry(journal, photo)
    assert journal.inbox() == []
    assert journal.add_to_inbox([photo("again.jpg", TAKEN)]) == []
    assert entry.images == ("pages/p1.jpg",)


def test_from_photos_to_an_accepted_entry(journal, photo):
    items = journal.add_to_inbox(
        [
            photo("a.jpg", TAKEN),
            photo("b.jpg", TAKEN + timedelta(minutes=1), color=(9, 9, 9)),
        ]
    )
    (group,) = journal.suggest_groups()
    entry = journal.create_entry(group)
    assert entry.status is Status.DIGITIZING
    assert journal.inbox() == []

    (draft,) = journal.digitize(entry.id)
    assert draft.status is Status.DRAFT
    assert draft.tags == ()  # the journal has no tags, and the model makes none
    assert (
        len(draft.tables) == 1 and len(draft.diagrams) == 1 and len(draft.doubts) == 1
    )
    assert journal.count("status:draft") == 1
    (attempt,) = journal.attempts(entry.id)
    assert attempt.model == "simulated"
    assert attempt.answer.entries[0].title == draft.title
    assert '"entries"' in attempt.raw and "[photo 2: JPEG" in attempt.prompt

    reviewed = journal.accept(entry.id)
    assert reviewed.status is Status.REVIEWED
    assert journal.count("status:draft") == 0
    assert journal.count("status:reviewed") == 1
    assert len(items) == 2


def test_search_filters_facets_and_tables(journal, photo):
    journal.update_info(replace(journal.info, model_tags=True))
    entry = digitized_entry(journal, photo)
    note = journal.new_entry("Охлаждение", "Залили гелий в 10:40.\n")
    journal.save(replace(note, tags=("cryo",), date=date(2026, 12, 8)))

    assert [h.entry.id for h in journal.search("смесит")] == [entry.id]
    (hit,) = journal.search("гелий")
    start, end = hit.marks[0]
    assert hit.snippet[start:end] == "гелий"
    assert [h.entry.id for h in journal.search("#cryo")] == [note.id]
    assert journal.count("#sis has:table has:diagram has:doubt") == 1
    assert journal.count("date:2026-12-08") == 2
    assert journal.count("date:2025") == 0
    facets = journal.facets()
    assert facets.total == 2
    assert {f.value: f.count for f in facets.tags} == {"cryo": 1, "iv": 1, "sis": 1}
    (ref,) = journal.tables("#iv")
    assert ref.entry_id == entry.id and ref.table.units == ("mV", "uA")
    assert journal.tables("#cryo") == []


def test_saving_keeps_history_and_unchanged_saves_nothing(journal):
    entry = journal.new_entry("Запись", "текст\n")
    assert journal.save(entry) == entry
    assert journal.history(entry.id) == []
    changed = journal.save(replace(entry, body="другой текст\n"))
    (version,) = journal.history(entry.id)
    assert journal.version(entry.id, version.name).body == "текст\n"
    assert journal.entry(entry.id).body == changed.body


def test_sync_sees_files_changed_elsewhere(journal):
    first = journal.new_entry("Первая")
    second = journal.new_entry("Вторая")
    assert not journal.sync()

    file = journal.entry_file(first.id)
    times = {
        path: path.stat().st_mtime_ns for path in (file, journal.entry_file(second.id))
    }
    file.write_text(
        file.read_text(encoding="utf-8").replace("Первая", "Изменённая"),
        encoding="utf-8",
    )
    journal.entry_file(second.id).write_text(
        "---\ntitle: [unclosed\n---\n", encoding="utf-8"
    )
    # Changed within one tick of the file system's clock, as Windows may keep it
    for path, ns in times.items():
        os.utime(path, ns=(ns, ns))
    changes = journal.sync()
    assert set(changes.changed) == {first.id, second.id}
    assert [b.entry_id for b in changes.broken] == [second.id]
    assert [h.entry.title for h in journal.search()] == ["Изменённая"]

    journal.delete(first.id)
    assert journal.search() == []
    assert (journal.root / ".trash" / "entries" / first.id).exists()


def test_reindex_builds_the_index_from_files(journal, photo):
    entry = digitized_entry(journal, photo)
    journal.close()  # Windows deletes no file a connection holds open
    (journal.root / ".thzlab" / "index.sqlite").unlink()
    reopened = open_journal(journal.root, simulate=True)
    assert [h.entry.id for h in reopened.search("смеситель")] == [entry.id]
    assert reopened.reindex().added == (entry.id,)
    reopened.close()


def test_a_failed_model_marks_a_new_entry_failed(journal, photo, monkeypatch):
    items = journal.add_to_inbox([photo("a.jpg", TAKEN)])
    entry = journal.create_entry(items)

    class Refusing:
        model = "broken"
        server = "nowhere"

        def digitize(self, pages, context):
            raise DigitizeError("nowhere refused the key (401)")

    monkeypatch.setattr(journal, "_digitizer", lambda provider: Refusing())
    with pytest.raises(DigitizeError, match="401"):
        journal.digitize(entry.id)
    assert journal.entry(entry.id).status is Status.FAILED
    (attempt,) = journal.attempts(entry.id)
    assert attempt.error == "nowhere refused the key (401)" and attempt.answer is None


def test_propose_leaves_the_entry_as_it_is(journal, photo):
    entry = digitized_entry(journal, photo)
    edited = journal.save(replace(journal.accept(entry.id), body="правка\n"))
    proposal = journal.propose(entry.id, hint="две колонки")
    assert proposal.body != edited.body
    assert journal.entry(entry.id).body == "правка\n"
    assert [a.hint for a in journal.attempts(entry.id)] == ["", "две колонки"]


def test_one_photo_with_two_dates_makes_two_entries(journal, photo, monkeypatch):
    monkeypatch.setattr(journal, "_digitizer", lambda provider: SimulatedDigitizer(2))
    items = journal.add_to_inbox([photo("a.jpg", TAKEN)])
    entry = journal.create_entry(items)
    first, later = journal.digitize(entry.id)
    assert first.id == entry.id and first.date == date(2026, 12, 8)
    assert later.id != entry.id and later.date == date(2026, 12, 9)
    assert later.status is Status.DRAFT and later.title == "Охлаждение криостата"
    assert later.images == ("pages/p1.jpg",)
    assert journal.page_path(later.id, later.images[0]).is_file()
    assert journal.page_path(entry.id, first.images[0]).is_file()
    assert [a.model for a in journal.attempts(later.id)] == ["simulated"]
    assert journal.count("status:draft") == 2
    # Read again, each entry gets what the model read under its own date
    assert journal.propose(later.id).title == "Охлаждение криостата"
    assert journal.propose(entry.id).title == first.title


def test_reading_an_entry_again_makes_no_new_entries(journal, photo, monkeypatch):
    """Only the first reading splits the photos into entries; read again, an entry gets
    what the model read under its own date, and the photos' other entries, entries of
    their own already, are not made again."""
    monkeypatch.setattr(journal, "_digitizer", lambda provider: SimulatedDigitizer(2))
    entry = journal.create_entry(journal.add_to_inbox([photo("a.jpg", TAKEN)]))
    first, later = journal.digitize(entry.id)
    journal.accept(first.id)
    journal.save(replace(journal.accept(later.id), body="правка\n"))

    (again,) = journal.digitize(later.id)
    assert again.id == later.id and again.title == "Охлаждение криостата"
    assert again.status is Status.DRAFT and again.body != "правка\n"
    assert journal.history(later.id)  # the reviewed text is kept
    (again,) = journal.digitize(first.id)
    assert again.id == first.id and again.date == date(2026, 12, 8)
    assert journal.count() == 2


def test_the_model_uses_only_the_journals_tags_unless_let(journal, photo):
    journal.add_tag("IV")
    (draft,) = journal.digitize(
        journal.create_entry(journal.add_to_inbox([photo("a.jpg", TAKEN)])).id
    )
    assert draft.tags == ("iv",)
    journal.update_info(replace(journal.info, model_tags=True))
    assert journal.propose(draft.id).tags == ("iv", "sis")


def test_tags_made_renamed_and_deleted_by_hand(journal):
    journal.add_tag("Cryo")
    assert [(f.value, f.count) for f in journal.tags()] == [("cryo", 0)]
    first = journal.save(replace(journal.new_entry("Первая"), tags=("cryo", "iv")))
    journal.save(replace(journal.new_entry("Вторая"), tags=("iv",)))
    assert [(f.value, f.count) for f in journal.tags()] == [("iv", 2), ("cryo", 1)]

    assert journal.rename_tag("cryo", "IV") == (first.id,)  # two tags become one
    assert journal.entry(first.id).tags == ("iv",)
    assert journal.info.tags == ("iv",)
    assert journal.history(first.id)  # an entry changed keeps its version

    assert len(journal.delete_tag("iv")) == 2
    assert journal.tags() == [] and journal.info.tags == ()
    assert journal.entry(first.id).tags == ()
    with pytest.raises(JournalError):
        journal.add_tag(" # ")


def test_attachments_are_kept_as_written_and_told_as_they_are(tmp_path, monkeypatch):
    # A home of its own: Windows keeps the temporary folders in the person's home
    home = tmp_path / "home"
    home.mkdir()
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("USERPROFILE", str(home))  # Windows' home
    journal = init_journal(tmp_path / "journal", "SIS lab", simulate=True)
    measurement = home / "measurement-not-there"
    inside = journal.root / "data" / "2026-12-08"
    (inside / "plots").mkdir(parents=True)
    (inside / "report.pdf").write_bytes(b"%PDF")
    (inside / "plots" / "iv.PDF").write_bytes(b"%PDF")
    (inside / "1_iv.csv").write_text("v,i\n", encoding="utf-8")
    elsewhere = tmp_path / "elsewhere.pdf"
    elsewhere.write_bytes(b"%PDF")
    entry = journal.new_entry("IV")

    attached = journal.attach(entry.id, [inside, elsewhere, measurement, inside])
    assert attached.attachments == (
        "data/2026-12-08",
        str(elsewhere.resolve()),
        "~/measurement-not-there",
    )
    folder, report, missing = journal.attachments(attached)
    assert folder.kind is Kind.FOLDER and folder.path == inside
    assert [p.name for p in folder.reports] == ["report.pdf", "iv.PDF"]
    assert report.kind is Kind.FILE and report.reports == (elsewhere.resolve(),)
    assert missing.kind is Kind.MISSING and missing.reports == ()

    detached = journal.detach(entry.id, "data/2026-12-08")
    assert detached.attachments == attached.attachments[1:]
    assert inside.is_dir()  # the folder itself stays
    journal.close()


def test_what_is_dropped_on_an_entry_is_sorted_out(journal, tmp_path, photo):
    page = photo("page.jpg", datetime(2026, 12, 8, 14, 30))
    folder = tmp_path / "IV_4K"
    folder.mkdir()
    (folder / "plot.png").write_bytes(b"")  # a folder of pictures is still a folder
    report = tmp_path / "report.pdf"
    report.write_bytes(b"%PDF")
    data = tmp_path / "1_iv.csv"
    data.write_text("v,i\n", encoding="utf-8")

    photos, others = journal.sort_dropped([folder, page, report, data])

    assert photos == [page]
    assert others == [folder, report, data]


def test_saved_searches(journal):
    journal.save_search("IV ноябрь", "#iv date:2026-11")
    journal.save_search("IV ноябрь", "#iv from:2026-11")
    reopened = open_journal(journal.root, simulate=True)
    assert [(s.name, s.query) for s in reopened.info.searches] == [
        ("IV ноябрь", "#iv from:2026-11")
    ]
    reopened.remove_search("IV ноябрь")
    assert reopened.info.searches == ()
    reopened.close()


def test_a_journal_of_an_older_version_opens(journal):
    """Fields of earlier versions are no longer read: `inbox_watch` (the phone's folder)
    and `[[notebooks]]` of `thzlab.toml`, `notebook` and `pages` of an entry. Their files
    open, and the next save drops them."""
    config = journal.root / "thzlab.toml"
    config.write_text(
        config.read_text(encoding="utf-8")
        + 'inbox_watch = "~/Phone"\n[[notebooks]]\nname = "Журнал 3"\n',
        encoding="utf-8",
    )
    entry = journal.new_entry("Старая", "текст\n")
    file = journal.entry_file(entry.id)
    file.write_text(
        file.read_text(encoding="utf-8").replace(
            "\nstatus:", "\nnotebook: Журнал 3\npages: [41, 42]\nstatus:"
        ),
        encoding="utf-8",
    )
    assert "pages: [41, 42]" in file.read_text(encoding="utf-8")
    reopened = open_journal(journal.root, simulate=True)
    reopened.update_info(replace(reopened.info, instructions="Vb — смещение"))
    assert "inbox_watch" not in config.read_text(encoding="utf-8")
    assert "notebooks" not in config.read_text(encoding="utf-8")
    assert reopened.count("текст") == 1
    reopened.save(replace(reopened.entry(entry.id), title="Старая запись"))
    assert "notebook" not in file.read_text(encoding="utf-8")
    assert "pages:" not in file.read_text(encoding="utf-8")
    reopened.close()


def test_digitize_in_a_worker_while_reading(journal, photo):
    items = journal.add_to_inbox([photo("a.jpg", TAKEN)])
    entry = journal.create_entry(items)
    done = []
    worker = threading.Thread(target=lambda: done.append(journal.digitize(entry.id)))
    worker.start()
    while worker.is_alive():
        journal.search("смеситель")
        journal.facets()
    worker.join()
    assert done[0][0].status is Status.DRAFT
    assert journal.summary(entry.id).status is Status.DRAFT
