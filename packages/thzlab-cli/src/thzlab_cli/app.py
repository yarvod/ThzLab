"""`thzlab`: the journal from a terminal and from scripts.

    thzlab init ~/journal --name "SIS lab"
    thzlab add IMG_0412.HEIC IMG_0413.HEIC --digitize --one-entry
    thzlab search "#iv from:2026-11 смеситель"
    thzlab tables "#iv" --csv > iv.csv

The journal is the one `--journal` names, else `$THZLAB_JOURNAL`, else the one the
current folder is in.
"""

from __future__ import annotations

import argparse
import getpass
import os
import sys
from collections.abc import Sequence
from importlib.metadata import entry_points
from pathlib import Path

from thzlab_cli import output
from thzlab_core.application.errors import DigitizeError, JournalError
from thzlab_core.application.journal import Journal
from thzlab_core.compose import find_journal, init_journal, open_journal, open_providers

JOURNAL_VARIABLE = "THZLAB_JOURNAL"
GUI_ENTRY = "thzlab-gui"  # the window's console script, found by its entry point


def main(argv: Sequence[str] | None = None) -> int:
    # The journal is Unicode; Windows gives a pipe its ANSI code page (cp1252,
    # no Cyrillic): the command writes UTF-8 wherever its output goes
    for stream in (sys.stdout, sys.stderr):
        stream.reconfigure(encoding="utf-8")
    args = _parser().parse_args(argv)
    try:
        return args.run(args)
    except JournalError as error:
        print(f"thzlab: {error}", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        return 130


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="thzlab",
        description="ThzLab: a lab journal digitized from photographed pages",
    )
    parser.add_argument("--journal", type=Path, help="the journal's folder")
    parser.add_argument(
        "--simulate",
        action="store_true",
        help="read pages with a simulated model (no network)",
    )
    parser.add_argument("--json", action="store_true", help="JSON instead of lines")
    commands = parser.add_subparsers(dest="command", required=True, metavar="command")

    init = commands.add_parser("init", help="make a journal in a folder")
    init.add_argument("folder", nargs="?", type=Path, default=Path("."))
    init.add_argument(
        "--name", default="", help="the journal's name (the folder's by default)"
    )
    init.set_defaults(run=_init)

    add = commands.add_parser(
        "add", help="put photos (or folders of them) into the inbox"
    )
    add.add_argument("photos", nargs="+", type=Path)
    add.add_argument(
        "--digitize", action="store_true", help="make entries of them and read them"
    )
    add.add_argument(
        "--one-entry",
        action="store_true",
        help="all photos are one entry (else: by when taken)",
    )
    add.add_argument(
        "--provider", help="the model server (the default one if not given)"
    )
    add.add_argument("--hint", default="", help="a hint for the model")
    add.set_defaults(run=_add)

    inbox = commands.add_parser("inbox", help="photos waiting to become entries")
    inbox.set_defaults(run=_inbox)

    digitize = commands.add_parser(
        "digitize", help="read an entry's pages with a model"
    )
    digitize.add_argument("id")
    digitize.add_argument(
        "--provider", help="the model server (the default one if not given)"
    )
    digitize.add_argument("--hint", default="", help="a hint for the model")
    digitize.set_defaults(run=_digitize)

    for name, text in (
        ("list", "entries, the newest first"),
        ("search", "find entries"),
    ):
        command = commands.add_parser(name, help=text)
        command.add_argument(
            "query", nargs="*", help='words and filters: #tag @device "phrase"…'
        )
        command.add_argument("--limit", type=int, default=50)
        command.set_defaults(run=_search, snippets=name == "search")

    show = commands.add_parser("show", help="an entry")
    show.add_argument("id")
    show.add_argument("--md", action="store_true", help="its entry.md as it is")
    show.set_defaults(run=_show)

    tables = commands.add_parser("tables", help="tables of the entries a query finds")
    tables.add_argument("query", nargs="*")
    tables.add_argument("--csv", action="store_true")
    tables.set_defaults(run=_tables)

    reindex = commands.add_parser("reindex", help="build the search index again")
    reindex.set_defaults(run=_reindex)

    providers = commands.add_parser(
        "providers", help="model servers (OpenAI-compatible APIs)"
    )
    which = providers.add_subparsers(dest="action", required=True, metavar="action")
    which.add_parser("list", help="the servers").set_defaults(run=_providers_list)
    add_provider = which.add_parser("add", help="add a server or change one")
    add_provider.add_argument("name")
    add_provider.add_argument(
        "--url", required=True, help="e.g. https://api.openai.com/v1"
    )
    add_provider.add_argument("--model", required=True)
    keys = add_provider.add_mutually_exclusive_group()
    keys.add_argument(
        "--ask-key", action="store_true", help="type the API key (not echoed)"
    )
    keys.add_argument(
        "--key-stdin", action="store_true", help="read the API key from stdin"
    )
    add_provider.add_argument(
        "--default", action="store_true", help="make it the default"
    )
    add_provider.set_defaults(run=_providers_add)
    remove = which.add_parser("remove", help="remove a server and its key")
    remove.add_argument("name")
    remove.set_defaults(run=_providers_remove)
    default = which.add_parser("default", help="choose the default server")
    default.add_argument("name")
    default.set_defaults(run=_providers_default)
    test = which.add_parser(
        "test", help="ask a server's model a tiny question with a picture"
    )
    test.add_argument("name", nargs="?")
    test.set_defaults(run=_providers_test)

    gui = commands.add_parser("gui", help="open the window")
    gui.set_defaults(run=_gui)
    return parser


def _journal(args: argparse.Namespace) -> Journal:
    folder = args.journal or os.environ.get(JOURNAL_VARIABLE) or find_journal()
    if folder is None:
        raise JournalError(
            "no journal here: run `thzlab init`, or name one with --journal or $THZLAB_JOURNAL"
        )
    return open_journal(folder, simulate=args.simulate)


def _init(args: argparse.Namespace) -> int:
    journal = init_journal(args.folder, args.name, simulate=args.simulate)
    print(f"journal {journal.info.name!r} in {journal.root}")
    return 0


def _add(args: argparse.Namespace) -> int:
    journal = _journal(args)
    added = journal.add_to_inbox(args.photos)
    print(f"{len(added)} photo(s) in the inbox")
    if not args.digitize or not added:
        return 0
    groups = [tuple(added)] if args.one_entry else journal.suggest_groups(added)
    failures = 0
    for group in groups:
        entry = journal.create_entry(group)
        try:
            entry = journal.digitize(entry.id, args.provider, args.hint)
        except DigitizeError as error:
            failures += 1
            print(f"{entry.id}  failed: {error}", file=sys.stderr)
            continue
        print(output.entry_line(journal.summary(entry.id)))
    return 1 if failures else 0


def _inbox(args: argparse.Namespace) -> int:
    journal = _journal(args)
    items = journal.inbox()
    if args.json:
        print(output.to_json(items))
    elif items:
        print("\n".join(output.inbox_lines(journal.suggest_groups(items))))
    else:
        print("the inbox is empty")
    return 0


def _digitize(args: argparse.Namespace) -> int:
    journal = _journal(args)
    journal.digitize(args.id, args.provider, args.hint)
    attempt = journal.attempts(args.id)[-1]
    print(output.entry_line(journal.summary(args.id)))
    print(f"    {attempt.model} @ {attempt.server}, {attempt.seconds} s")
    return 0


def _search(args: argparse.Namespace) -> int:
    journal = _journal(args)
    hits = journal.search(" ".join(args.query), limit=args.limit)
    if args.json:
        print(output.to_json(hits if args.snippets else [hit.entry for hit in hits]))
        return 0
    color = output.color_wanted()
    for hit in hits:
        lines = (
            output.hit_lines(hit, color)
            if args.snippets
            else [output.entry_line(hit.entry)]
        )
        print("\n".join(lines))
    if not hits:
        print("nothing found")
    return 0


def _show(args: argparse.Namespace) -> int:
    journal = _journal(args)
    entry = journal.entry(args.id)
    if args.md:
        print(journal.entry_file(args.id).read_text(encoding="utf-8"), end="")
        return 0
    if args.json:
        print(output.to_json(entry))
    else:
        photos = [journal.page_path(entry.id, image) for image in entry.images]
        print(output.entry_text(entry, photos), end="")
    return 0


def _tables(args: argparse.Namespace) -> int:
    journal = _journal(args)
    refs = journal.tables(" ".join(args.query))
    if args.json:
        print(output.to_json([output.table_json(ref) for ref in refs]))
    elif args.csv:
        print(output.tables_csv(refs), end="")
    elif refs:
        print("\n\n".join(output.table_text(ref) for ref in refs))
    else:
        print("no tables found")
    return 0


def _reindex(args: argparse.Namespace) -> int:
    changes = _journal(args).reindex()
    print(f"{len(changes.added)} entries indexed")
    for broken in changes.broken:
        print(f"skipped: {broken}", file=sys.stderr)
    return 1 if changes.broken else 0


def _providers_list(args: argparse.Namespace) -> int:
    providers = open_providers()
    found = providers.all()
    if args.json:
        print(output.to_json(found))
        return 0
    default = providers.default()
    for provider in found:
        mark = "*" if default and provider.name == default.name else " "
        key = "key" if provider.has_key else "no key"
        print(f"{mark} {provider.name}  {provider.model}  {provider.base_url}  ({key})")
    if not found:
        print(
            "no model servers: `thzlab providers add NAME --url URL --model MODEL --ask-key`"
        )
    return 0


def _providers_add(args: argparse.Namespace) -> int:
    key = None
    if args.ask_key:
        key = getpass.getpass(f"API key of {args.name}: ")
    elif args.key_stdin:
        key = sys.stdin.readline().strip()
    provider = open_providers().add(
        args.name, args.url, args.model, key or None, args.default
    )
    print(f"{provider.name}: {provider.model} at {provider.base_url}")
    return 0


def _providers_remove(args: argparse.Namespace) -> int:
    open_providers().remove(args.name)
    return 0


def _providers_default(args: argparse.Namespace) -> int:
    open_providers().set_default(args.name)
    return 0


def _providers_test(args: argparse.Namespace) -> int:
    print(open_providers().check(args.name))
    return 0


def _gui(args: argparse.Namespace) -> int:
    found = entry_points(group="console_scripts", name=GUI_ENTRY)
    if not found:
        raise JournalError("the window is not installed: uv tool install 'thzlab[gui]'")
    folder = args.journal or os.environ.get(JOURNAL_VARIABLE) or find_journal()
    sys.argv = [GUI_ENTRY]
    if folder:
        sys.argv += ["--journal", str(folder)]
    if args.simulate:
        sys.argv.append("--simulate")
    return next(iter(found)).load()() or 0


if __name__ == "__main__":
    sys.exit(main())
