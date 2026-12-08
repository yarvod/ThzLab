import os
import threading
from dataclasses import replace
from datetime import datetime, timedelta

import pytest

from thzlab_core.application.errors import DigitizeError, JournalError, NotAJournal
from thzlab_core.compose import find_journal, init_journal, open_journal
from thzlab_core.domain.entry import Status
from thzlab_core.domain.info import Notebook

TAKEN = datetime(2026, 12, 8, 14, 31).astimezone()


def digitized_entry(journal, photo, name="p.jpg", taken=TAKEN):
    items = journal.add_to_inbox([photo(name, taken)])
    entry = journal.create_entry(items)
    return journal.digitize(entry.id)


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
    journal.update_info(replace(journal.info, notebooks=(Notebook("Журнал 3", 200),)))
    items = journal.add_to_inbox(
        [
            photo("a.jpg", TAKEN),
            photo("b.jpg", TAKEN + timedelta(minutes=1), color=(9, 9, 9)),
        ]
    )
    (group,) = journal.suggest_groups()
    entry = journal.create_entry(group)
    assert entry.status is Status.DIGITIZING
    assert entry.notebook == "Журнал 3"
    assert journal.inbox() == []

    draft = journal.digitize(entry.id)
    assert draft.status is Status.DRAFT
    assert draft.pages == (41, 42)
    assert (
        len(draft.tables) == 1 and len(draft.diagrams) == 1 and len(draft.doubts) == 1
    )
    assert journal.count("status:draft") == 1
    (attempt,) = journal.attempts(entry.id)
    assert attempt.model == "simulated" and attempt.answer.title == draft.title

    reviewed = journal.accept(entry.id)
    assert reviewed.status is Status.REVIEWED
    assert journal.count("status:draft") == 0
    pages = journal.notebook_pages("Журнал 3")
    assert pages.entries == {41: (entry.id,), 42: (entry.id,)}
    assert pages.pages == 200 and 1 in pages.missing()
    assert len(items) == 2


def test_search_filters_facets_and_tables(journal, photo):
    entry = digitized_entry(journal, photo)
    note = journal.new_entry("Охлаждение", "Залили гелий в 10:40.\n")
    journal.save(replace(note, tags=("cryo",)))

    assert [h.entry.id for h in journal.search("смесит")] == [entry.id]
    (hit,) = journal.search("гелий")
    start, end = hit.marks[0]
    assert hit.snippet[start:end] == "гелий"
    assert [h.entry.id for h in journal.search("#cryo")] == [note.id]
    assert journal.count("@sr830 has:table has:diagram has:doubt") == 1
    assert journal.count("date:2026-12-08") == 2
    assert journal.count("date:2025") == 0
    assert journal.count("page:41") == 1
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


def test_import_watched_copies_from_the_phone_folder(journal, photo):
    phone = photo("IMG_1.jpg", TAKEN).parent
    journal.update_info(replace(journal.info, inbox_watch=phone))
    assert [i.name for i in journal.import_watched()] == ["IMG_1.jpg"]
    assert journal.import_watched() == []
    assert (phone / "IMG_1.jpg").exists()
    journal.discard(journal.inbox())
    assert journal.inbox() == []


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
    assert done[0].status is Status.DRAFT
    assert journal.summary(entry.id).status is Status.DRAFT
