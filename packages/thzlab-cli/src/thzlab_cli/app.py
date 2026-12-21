"""`thzlab`: the journal from a terminal and from scripts.

    thzlab init ~/journal --name "SIS lab"
    thzlab add ~/Pictures/journal-2026-12-08/ --digitize
    thzlab search "#iv from:2026-11 смеситель"
    thzlab tables "#iv" --csv > iv.csv
    thzlab attach 2026-12-08-7f3a9c ~/ThzDAQ/data/2026-12-08
    thzlab bot token && thzlab bot admins @alice && thzlab bot run

The journal is the one `--journal` names, else `$THZLAB_JOURNAL`, else the one the
current folder is in.
"""

from __future__ import annotations

import argparse
import getpass
import logging
import os
import sys
from collections.abc import Sequence
from dataclasses import replace
from importlib.metadata import entry_points
from pathlib import Path

from thzlab_cli import output
from thzlab_core.application.errors import DigitizeError, JournalError, ProviderError
from thzlab_core.application.journal import Journal
from thzlab_core.application.providers import Kind
from thzlab_core.compose import (
    find_journal,
    init_journal,
    open_bot_settings,
    open_journal,
    open_providers,
)
from thzlab_core.domain.entry import normalize_label

JOURNAL_VARIABLE = "THZLAB_JOURNAL"
GUI_ENTRY = "thzlab-gui"  # the window's console script, found by its entry point
BOT_ENTRY = "thzlab-bot"  # the Telegram bot's, likewise


def main(argv: Sequence[str] | None = None) -> int:
    # The journal is Unicode; Windows gives a pipe its ANSI code page (cp1252,
    # no Cyrillic): the command writes UTF-8 wherever its output goes
    for stream in (sys.stdout, sys.stderr):
        stream.reconfigure(encoding="utf-8")
    args = _parser().parse_args(argv)
    if args.verbose:
        # What is sent to the model and what it answers (thzlab_core.model)
        logging.basicConfig(
            level=logging.INFO, format="%(levelname)s %(name)s: %(message)s"
        )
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
    parser.add_argument(
        "-v",
        "--verbose",
        action="store_true",
        help="tell what goes to the model and what it answers (stderr)",
    )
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
        "--digitize",
        action="store_true",
        help="read them together: the model makes as many entries as it finds, "
        "each with its own photos",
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
            "query", nargs="*", help='words and filters: #tag date:2026-11 "phrase"…'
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

    tags = commands.add_parser("tags", help="the journal's tags")
    tag_action = tags.add_subparsers(dest="action", required=True, metavar="action")
    tag_action.add_parser("list", help="tags and their entries").set_defaults(
        run=_tags_list
    )
    tag_add = tag_action.add_parser("add", help="a tag before any entry has it")
    tag_add.add_argument("name")
    tag_add.set_defaults(run=_tags_add)
    tag_rename = tag_action.add_parser("rename", help="rename a tag in every entry")
    tag_rename.add_argument("old")
    tag_rename.add_argument("new")
    tag_rename.set_defaults(run=_tags_rename)
    tag_remove = tag_action.add_parser("remove", help="take a tag out of every entry")
    tag_remove.add_argument("name")
    tag_remove.set_defaults(run=_tags_remove)
    tag_model = tag_action.add_parser(
        "model", help="whether the model may make tags of its own"
    )
    tag_model.add_argument("allowed", choices=("on", "off"))
    tag_model.add_argument(
        "--limit", type=int, help="at most this many new tags an entry (1 if not given)"
    )
    tag_model.set_defaults(run=_tags_model)

    attach = commands.add_parser(
        "attach", help="attach folders or files (measurement data, reports) to an entry"
    )
    attach.add_argument("id")
    attach.add_argument("paths", nargs="+", type=Path)
    attach.set_defaults(run=_attach)
    detach = commands.add_parser("detach", help="take an attachment off an entry")
    detach.add_argument("id")
    detach.add_argument("attachment", help="as `thzlab show` lists it")
    detach.set_defaults(run=_detach)

    providers = commands.add_parser(
        "providers", help="models that read pages (OpenAI-compatible APIs, Codex)"
    )
    which = providers.add_subparsers(dest="action", required=True, metavar="action")
    which.add_parser("list", help="the servers").set_defaults(run=_providers_list)
    add_provider = which.add_parser(
        "add",
        help="add a server or change one",
        description="An OpenAI-compatible API (--url, --model, a key) or Codex "
        "(--codex: its ACP adapter, signed in by `codex login`; no key).",
    )
    add_provider.add_argument("name")
    add_provider.add_argument("--url", help="e.g. https://api.openai.com/v1")
    add_provider.add_argument(
        "--model", default="", help="for Codex: one it offers (else its own)"
    )
    add_provider.add_argument(
        "--codex", action="store_true", help="Codex through its ACP adapter"
    )
    add_provider.add_argument(
        "--command",
        default="",
        help="how Codex's adapter starts (default: npx -y @agentclientprotocol/codex-acp)",
    )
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

    bot = commands.add_parser(
        "bot",
        help="the Telegram bot: photos sent to it become entries",
        description="Photos of pages sent to the bot become entries of the journal. "
        "It talks only to the Telegram usernames given; anyone else gets no answer.",
    )
    bot_action = bot.add_subparsers(dest="action", required=True, metavar="action")
    bot_action.add_parser(
        "show", help="whether it has a token and who it talks to"
    ).set_defaults(run=_bot_show)
    bot_token = bot_action.add_parser(
        "token", help="the bot's token from @BotFather (typed, not echoed)"
    )
    how = bot_token.add_mutually_exclusive_group()
    how.add_argument("--stdin", action="store_true", help="read the token from stdin")
    how.add_argument("--forget", action="store_true", help="take it out of the keyring")
    bot_token.set_defaults(run=_bot_token)
    bot_admins = bot_action.add_parser(
        "admins", help="the Telegram usernames it talks to (instead of those it had)"
    )
    bot_admins.add_argument("names", nargs="+", metavar="username")
    bot_admins.set_defaults(run=_bot_admins)
    bot_action.add_parser(
        "run", help="run the bot over the journal until Ctrl+C"
    ).set_defaults(run=_bot_run)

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
    if not args.digitize:
        added = journal.add_to_inbox(args.photos)
        print(f"{len(added)} photo(s) in the inbox")
        return 0
    entry = journal.import_entry(args.photos)
    if entry is None:
        print("the journal has these photos already")
        return 0
    print(f"{len(entry.images)} photo(s) to read")
    try:
        read = journal.digitize(entry.id, args.provider, args.hint)
    except DigitizeError as error:
        print(f"{entry.id}  failed: {error}", file=sys.stderr)
        return 1
    for made in read:
        print(output.entry_line(journal.summary(made.id)))
    return 0


def _inbox(args: argparse.Namespace) -> int:
    journal = _journal(args)
    items = journal.inbox()
    if args.json:
        print(output.to_json(items))
    elif items:
        print("\n".join(output.inbox_lines(items)))
    else:
        print("the inbox is empty")
    return 0


def _digitize(args: argparse.Namespace) -> int:
    journal = _journal(args)
    read = journal.digitize(args.id, args.provider, args.hint)
    for made in read:
        print(output.entry_line(journal.summary(made.id)))
    attempt = journal.attempts(read[0].id)[-1]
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
        attachments = journal.attachments(entry)
        print(output.entry_text(entry, photos, attachments), end="")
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


def _tags_list(args: argparse.Namespace) -> int:
    journal = _journal(args)
    tags = journal.tags()
    if args.json:
        info = journal.info
        print(
            output.to_json(
                {
                    "model_tags": info.model_tags,
                    "model_tags_limit": info.model_tags_limit,
                    "tags": tags,
                }
            )
        )
        return 0
    for tag in tags:
        print(f"#{tag.value}  {tag.count}")
    if not tags:
        print("no tags")
    info = journal.info
    print(
        f"(the model may make up to {info.model_tags_limit} tag(s) of its own an entry)"
        if info.model_tags
        else "(the model may not make tags of its own)"
    )
    return 0


def _tags_add(args: argparse.Namespace) -> int:
    print("#" + _journal(args).add_tag(args.name))
    return 0


def _tags_rename(args: argparse.Namespace) -> int:
    changed = _journal(args).rename_tag(args.old, args.new)
    print(f"#{normalize_label(args.new)}: {len(changed)} entries changed")
    return 0


def _tags_remove(args: argparse.Namespace) -> int:
    changed = _journal(args).delete_tag(args.name)
    print(f"#{args.name} taken out of {len(changed)} entries")
    return 0


def _tags_model(args: argparse.Namespace) -> int:
    journal = _journal(args)
    info = replace(journal.info, model_tags=args.allowed == "on")
    if args.limit is not None:
        if args.limit < 1:
            raise JournalError("--limit is 1 or more")
        info = replace(info, model_tags_limit=args.limit)
    journal.update_info(info)
    return 0


def _attach(args: argparse.Namespace) -> int:
    journal = _journal(args)
    entry = journal.attach(args.id, args.paths)
    for attachment in journal.attachments(entry):
        print(output.attachment_line(attachment))
    return 0


def _detach(args: argparse.Namespace) -> int:
    _journal(args).detach(args.id, args.attachment)
    return 0


def _providers_list(args: argparse.Namespace) -> int:
    providers = open_providers()
    found = providers.all()
    if args.json:
        print(output.to_json(found))
        return 0
    default = providers.default()
    for provider in found:
        print(output.provider_line(provider, default))
    if not found:
        print(
            "no model servers: `thzlab providers add NAME --url URL --model MODEL "
            "--ask-key`, or `thzlab providers add codex --codex`"
        )
    return 0


def _providers_add(args: argparse.Namespace) -> int:
    kind = Kind.CODEX if args.codex else Kind.API
    if kind is Kind.API and not (args.url and args.model):
        raise ProviderError("an API needs --url and --model (or --codex for Codex)")
    if kind is Kind.CODEX and (args.url or args.ask_key or args.key_stdin):
        raise ProviderError("Codex takes no --url and no key: it signs in itself")
    key = None
    if args.ask_key:
        key = getpass.getpass(f"API key of {args.name}: ")
    elif args.key_stdin:
        key = sys.stdin.readline().strip()
    provider = open_providers().add(
        args.name,
        args.url or "",
        args.model,
        key or None,
        args.default,
        kind=kind,
        command=args.command,
    )
    print(output.provider_line(provider, None).strip())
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


def _bot_show(args: argparse.Namespace) -> int:
    setup = open_bot_settings().setup()
    if args.json:
        print(output.to_json(setup))
        return 0
    print(f"token: {'in the keyring' if setup.has_token else 'none'}")
    people = ", ".join(f"@{name}" for name in setup.admins)
    print(f"talks to: {people or 'nobody'}")
    return 0


def _bot_token(args: argparse.Namespace) -> int:
    settings = open_bot_settings()
    if args.forget:
        settings.forget_token()
    elif args.stdin:
        settings.set_token(sys.stdin.readline())
    else:
        settings.set_token(getpass.getpass("The bot's token from @BotFather: "))
    return 0


def _bot_admins(args: argparse.Namespace) -> int:
    setup = open_bot_settings().set_admins(args.names)
    print("talks to: " + ", ".join(f"@{name}" for name in setup.admins))
    return 0


def _bot_run(args: argparse.Namespace) -> int:
    found = entry_points(group="console_scripts", name=BOT_ENTRY)
    if not found:
        raise JournalError("the bot is not installed: uv tool install 'thzlab[bot]'")
    folder = args.journal or os.environ.get(JOURNAL_VARIABLE) or find_journal()
    argv = ["--journal", str(folder)] if folder else []
    argv += ["--simulate"] * args.simulate + ["--verbose"] * args.verbose
    return next(iter(found)).load()(argv)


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
