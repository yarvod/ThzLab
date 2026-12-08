"""ThzLab for scripts and notebooks: open a journal and read it.

    from thzlab import open_journal
    journal = open_journal("~/journal")
    for ref in journal.tables("#iv from:2026-11"):
        print(ref.entry_title, ref.table.values())
"""

from thzlab_core.compose import find_journal, init_journal, open_journal

__all__ = ["find_journal", "init_journal", "open_journal"]
