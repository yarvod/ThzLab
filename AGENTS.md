# Repository Guidelines

ThzLab is an electronic lab journal: pages of a paper lab journal are photographed, a vision
model turns them into Markdown (GFM tables, Mermaid diagrams), metadata and JSON, and every
entry keeps its original photos, and photos of the set-up apart from its pages. What the
model read goes straight into the journal; a person corrects it beside the photos when they
like. See `docs/architecture.md` for the design,
`docs/interface.md` for the window and its flows, `docs/backlog.md` for ideas not taken up yet.

## Project Structure & Module Organization

A uv workspace of five packages; dependencies point one way: gui → core ← cli, bot → core,
and `thzlab` (the PyPI meta-package) → core, cli. Clients never import each other (the
window starts the bot by its command) and only the bot imports aiogram. `uv run
lint-imports` checks it (contracts in the root `pyproject.toml`).

- `packages/thzlab-core` (`thzlab_core`): the journal without a window. No Qt, no threads of
  its own. Layers `compose.py` → `adapters/` → `application/` → `domain/`:
  - `domain/`: `entry.py` (`Entry`, `Status`, `EntrySummary`), `attachment.py` (what is
    attached to an entry and what is there now: folder, file, missing; its PDF reports),
    `ids.py` (entry ids from a time
    and randomness given from outside), `markdown.py` (the body read: GFM tables as typed
    `Table` with units from the header, Mermaid blocks as `Diagram`, doubts `⟦?…⟧`, plain text,
    `unmark`), `query.py` (the search language → `Query`; `toggle`/`token_for` for the
    sidebar's chips), `digitized.py` (the model's answer `Digitized` as a msgspec Struct: one
    `DigitizedEntry` per date written with the photos it is on (`pages`), cut at its start
    or end (`begins_before`, `goes_on`), and the page order the model found; its JSON
    schema generated from it; `Attempt` (one question: the photos given, which part of
    which reading, what the model was told and its raw answer); `found_in`/`combined`
    (a reading's entries with their photos, parts joined), `kept_as`, `ReadingNotes` of
    the last reading against the pages now; `DigitizeContext` with the tags rule and how
    many new tags, `Digitization`), `grouping.py` (when a photo was taken by its name,
    `time_in_name`; the inbox in that order), `info.py` (the journal's `thzlab.toml`:
    name, tags, `model_tags` and `model_tags_limit`, instructions, saved searches).
  - `application/`: `ports.py` (`EntryStore`, `SearchIndex`, `Digitizer`, `Images`,
    `Attachments`, `Clock`),
    `journal.py` (`Journal`: every use case, synchronous; writes under one lock, reads from
    any thread; `digitize` reads `PAGES_PER_READING` photos a question and gives every
    entry found its own photos), `digitizing.py` (the parts of a reading, the attempts
    kept, what the model is told),
    `providers.py` (models that read pages, `Kind` API or Codex, and the chosen one; its own
    ports `ProviderStore`, `Keys`), `bot.py` (the Telegram bot's `BotSettings`: its token
    in the keyring, the usernames it talks to, `BotSetup.admits`, `username`; the events
    its process tells the window, `Ready`/`Reading`/`Read`, one JSON line each),
    `errors.py` (`JournalError`, `DigitizeError`, `ProviderError`, `BotError`).
  - `adapters/`: `files.py` (`entry.md` with YAML front matter in a fixed order, `data.json`
    derived on every save, `pages/`, `photos/`, `.history/`, `.trash/`, `inbox/`), `sqlite_index.py`
    (FTS5 `unicode61 remove_diacritics 2`, WAL, a connection per thread, facets, tables,
    rebuilt by mtime), `prompting.py` (what the model is told, and the same for a person),
    `openai_digitizer.py` (OpenAI-compatible `chat/completions` with base64 images and
    `response_format: json_schema`, falling back to `json_object`), `codex_digitizer.py`
    (Codex through its ACP adapter `npx -y @agentclientprotocol/codex-acp` and the SDK
    `agent-client-protocol`: a process per reading, a read-only session in an empty folder,
    the schema in the prompt, every permission refused; the only module importing the SDK,
    loaded by `compose.py` only when Codex reads), the model adapters log what is sent and
    the raw answer to `thzlab_core.model`, `simulated.py` (the model of `--simulate` and
    tests; `dates` entries per reading), `attachments.py` (attachments as files: how an
    entry spells a path, what is there, PDFs two levels down), `images.py` (Pillow + pillow-heif:
    EXIF orientation and time (else the name's), thumbnails, JPEG for the model,
    sha256 against re-imports),
    `config.py` (`thzlab.toml`; the program's `providers.toml` and `bot.toml` in
    `platformdirs.user_config_dir("ThzLab")`; keys in `keyring`, service `thzlab`, the
    bot's token under `thzlab-bot`; the program's log file `program_log_file()`),
    `atomic.py` (files written whole, for watchers and other processes), `clock.py`.
  - `compose.py`: the one place adapters become a `Journal`: `open_journal`, `init_journal`,
    `find_journal` (up from a folder), `open_providers`, `digitizer_for` (a provider's model
    by its kind), `open_bot_settings`.
  - `prompts/digitize.md`: the model's instructions (package data; the journal's own
    instructions are appended).
- `packages/thzlab-cli` (`thzlab_cli`): the command `thzlab` (`app.py`, argparse; `output.py`
  its plain and `--json` output): `init`, `add [--digitize]` (the photos together), `inbox`,
  `digitize`, `list`, `search`, `show [--md]`, `tables [--csv]`, `reindex`,
  `tags list|add|rename|remove|model on|off [--limit N]`, `attach`, `detach`,
  `providers list|add [--codex]|remove|default|test`, `bot show|token|admins|run`, `gui`;
  global `--journal`,
  `--simulate`, `--json`, `-v` (the log to stderr: what the model was sent and answered);
  `$THZLAB_JOURNAL`, `$THZLAB_CONFIG_DIR`. It finds the window and the bot by their entry
  points, never by import.
- `packages/thzlab-bot` (`thzlab_bot`): the Telegram bot on aiogram 3, a client of the core
  like the command line: `app.py` (`thzlab-bot [--journal] [--simulate] [-v] [--child]`,
  `serve`, `dispatcher_for`; `python -m thzlab_bot` is how the window starts it),
  `parent.py` (`Parent`: events on stdout, stop when stdin closes; `Alone`: a terminal,
  stopped by a signal), `access.py` (an outer middleware: only its people's updates reach
  a handler, others get no answer), `batches.py` (a chat's photos gathered until
  «Распознать»: Telegram never says an album ended), `reading.py` (photos → inbox → one
  entry → `digitize`; what the chat and the window are told of it), `chat.py` (the router:
  private chats, photos and photo files, the buttons).
- `packages/thzlab-gui` (`thzlab_gui`): the window on PySide6 (+ QtWebEngine for the entry's
  text), laid out as `docs/interface.md` describes:
  - `app.py`: `main(argv)` with `--journal`, `--simulate`, `--quit-after N` (the release's
    smoke test); picks the journal (`--journal`, `$THZLAB_JOURNAL`, the last one, the one up
    from here, else the welcome) and swaps the welcome and the main window (a QObject: Qt's
    signals of a window it replaces never reach a collected Python object).
  - `main_window.py`: only assembles: header with the search, three columns, the stack of
    screens (`screens.py`), menus, status bar, drag and drop of photos.
  - `colors.py`, `theme.py`: the palette (dark, orange accent; teal only for "digitized")
    and the style sheet driven by widget properties, qtawesome icons; `settings.py`: every
    QSettings key (`QSettings.IniFormat`, user scope); `programs.py` (other programs: the
    system's for a folder or a file, VS Code for a folder; how the bot starts,
    `bot_command`).
  - `render.py` (no Qt): Markdown → HTML with markdown-it-py: GFM tables, doubts and search
    words highlighted, Mermaid drawn only by the local `web/vendor/mermaid.min.js`, else
    shown as code; dark CSS.
  - `models/` (QtCore only): `workers.py` (the thread pool; a job reports through its
    owner's signal and holds no QObject), `journal.py` (the open journal, its watchers on
    `entries/` and `inbox/` → `sync()`; `written_elsewhere` for entries the bot says it
    wrote), `bot.py` (`BotModel`: the bot's settings and its process, a `QProcess` child of
    the window over its journal; stopped by closing its stdin, cut off after `STOP_MS`), `search.py` (the query line),
    `navigation.py` (a place = a screen + a query), `entries.py` (the list by day with
    snippets), `inbox.py`, `thumbnails.py`, `digitizing.py` (the queue: progress, Pause,
    Resume, Stop, Retry; reading again for the editor apart), `editor.py` (one entry
    corrected beside its photos, Ctrl+S saves), `tables.py`, `providers.py`,
    `update_check.py`, `log.py` (`LogBook`: the program's log to its file and to the window).
  - `widgets/`: `flow.py`, `chips.py` (chips with completion), `drops.py` (dropped paths;
    the photo filter of file dialogs; views that pass drops on to the widget they are
    in), `html_view.py` (QtWebEngine,
    or a QTextBrowser where it cannot run, e.g. offscreen), `image_viewer.py` (zoom, pan,
    Fit, 1:1, rotation, page strip, a page moved earlier or later, taken out or made a
    photo of the set-up and back, photos added; `Words` for pages or photos),
    `photo_grid.py` (photos as a grid of pictures: the inbox, the picker),
    `pdf_view.py` (a PDF by width, the whole page or zoomed: Ctrl+wheel, a pinch,
    dragged),
    `markdown_editor.py` (highlighting, doubts, F8 /
    Shift+F8, Ctrl+. unmarks one).
  - `views/`: `sidebar.py`, `search_bar.py` (Ctrl+K, tags completed after `#`),
    `cards.py` + `entry_list.py`, `entry_view.py` (Текст / Оригинал / Рядом / Фото /
    Отчёты; pages moved earlier or later, turned, taken out (back to the inbox when no
    other entry has them) or added; folders and files dropped on it are attached, photos
    become its pages, or on Фото its photos of the set-up),
    `attachments_view.py` (the entry's attachments under its title), `report_view.py` (PDF
    reports in the window, QtPdf, zoomed), `inbox_view.py` (the photos in order, Digitize all or those chosen), `queue_view.py` (the
    model's queue above the inbox), `editor_view.py` + `proposal.py` (the entry's date in
    the header; what the model found of the pages, a button each: another order,
    a page missing after or before, a reading out of date; pages moved there;
    Re-digitize shown against the current text; an entry with no date joins the entry it
    goes on from; a photo given by mistake taken out, one added and read again),
    `photo_picker.py` (photos to add: of the inbox or from disk),
    `attempts_view.py` (what the model was told and answered),
    `log_view.py` (Help → the program's log), `tables_view.py`, `calendar_view.py`,
    `settings_dialog.py` (models, journal, tags, Telegram, updates), `update_dialog.py`,
    `welcome.py`.
  - `updates.py` (the latest GitHub release: check, download, start the updater) and
    `updater.py` (standalone `updater.exe`: swaps the installed folder and restarts);
    `version.py` (the program's version as the tag spells it, `REPO_SLUG`).
- `packages/thzlab` (`thzlab`): the PyPI meta-package: `from thzlab import open_journal`,
  the command `thzlab`; extras `gui`, `bot`, `all`.
- Root: `main.py` (the built window's entry), `cli_main.py` (the built `thzlab-cli`),
  `bot_main.py` (the built `thzlab-bot`),
  `updater.py` (the built `updater.exe`), `ThzLab.spec`, `build.sh`/`build.bat`,
  `release.py`, `check_packages.py`, `scripts/fetch_web_assets.py` (a pinned mermaid.js into
  `thzlab_gui/web/vendor/`, never committed), `assets/` (the pixel icon drawn by
  `assets/make_icon.py`; rerun it after changing the drawing), `tests/` (the whole
  repository: one version and exact pins across packages).

## The journal on disk

A journal is a folder; its files are the truth and the SQLite index is derived:
`thzlab.toml`, `inbox/`, `entries/<id>/` (`entry.md`, `data.json`, `pages/`, `photos/`
(the set-up, never read into text), `digitized.json` with every attempt, `.history/`),
`.trash/`, `.thzlab/` (index, thumbnails, hashes; not in git). An entry's id
(`2026-12-08-7f3a9c`) never changes. Text, tables and diagrams live only in `entry.md`;
`data.json` is rewritten from it on every save and never edited. What the model read is an
entry of the journal at once (`status: digitizing` → `ready`, or `failed`); a day is one
entry. Deleting moves to `.trash/`.

## Architecture Rules — Required

Fix the design, not the symptom. A change that only works with a hack is not done:
restructure, or stop and ask.

- **One-way dependencies, no cycles.** Between packages gui → core ← cli; inside core
  compose → adapters → application → domain; inside the GUI the entry point → the window
  (it only assembles) → views → widgets and view models → `theme.py`, `settings.py`. A lower
  module never imports a higher one; it tells through Qt signals or callbacks it is given.
- **One owner per responsibility.** A concept lives in one place (the search language in
  `domain/query.py`, the file format in `adapters/files.py`, the model's answer in
  `domain/digitized.py`, settings keys in `thzlab_gui/settings.py`); never parse or rebuild
  it elsewhere.
- **One source per fact.** The entry's text, tables and diagrams come from `entry.md`;
  indexes, `data.json` and thumbnails are derived and rebuilt, never edited.
- **The domain touches no files, clocks, network or threads**; the application reaches them
  through ports; only `compose.py` assembles adapters.
- **Polymorphism over branching.** What differs by kind is an object asked for its answer,
  not `if kind == …` chains spread over callers.
- **State in models, widgets are views.** View models in `thzlab_gui/models/` are QObjects on
  QtCore that call `Journal`; they never import QtWidgets. Widgets never read another
  widget's labels to learn state.
- **Schemas are generated, never written by hand** (the model's JSON schema from
  `Digitized`).
- **No hacks.** No flags that silence a path for one caller, no sleeps or timers to "let it
  settle", no retries, no catch-all `except` hiding a failure, no dead code. A workaround
  for a third-party library lives in the module that wraps it, with a comment naming the
  behaviour.
- **Prove it.** A bug fix reproduces the bug first (a test, or a script on the simulated
  model) and checks the fix against it.

## Build, Test, and Development Commands

- `uv sync` creates or updates `.venv`; `uv lock` after changing any `pyproject.toml`.
- `uv run thzlab-gui --journal <folder> --simulate` runs the window on the simulated model
  (no key, no network); `uv run thzlab init <folder>` makes a journal.
- `uv run thzlab [--simulate] [--journal <folder>] add <photos…> --digitize`, `list`,
  `search "<query>"`, `show <id> --md`, `tables "<query>" --csv`.
- `uv run thzlab providers add <name> --url <url> --model <model> --ask-key [--default]`
  adds a model server (the key typed without echo, or `--key-stdin`, kept in the system
  keyring); `providers add codex --codex [--model M] [--command C]` adds Codex (no key:
  `codex login`); `providers test` checks it.
- `uv run thzlab bot token` (typed without echo, or `--stdin`), `bot admins @alice @bob`,
  `bot run` set up and run the Telegram bot without the window; in the window: Settings →
  Telegram.
- `uv run pytest` runs all tests (GUI tests offscreen); `uv run pytest packages/thzlab-core`
  for one package.
- `uv run lint-imports` checks the boundaries; `uvx pre-commit run --all-files` runs Black,
  autoflake, hygiene hooks and `lint-imports` before committing.
- `uv run python scripts/fetch_web_assets.py` puts mermaid.js into the viewer (the build and
  CI run it; without it diagrams show as code).
- `sh build.sh` / `build.bat` build the PyInstaller distribution into `dist/ThzLab/`:
  `ThzLab` (the window), `thzlab-cli` (console) and `thzlab-bot` (the window's Telegram
  bot) over one `_internal`, and `updater`.
  `ThzLab.spec` keeps out what PyInstaller's PySide6 hooks bring and no window loads (QML
  plugins and the Qt modules they link, Qt's translations, Chromium's locales but en-US
  and ru, its devtools, the PDF and virtual-keyboard plugins); QtWebEngine's own libraries
  stay.
- `uv run python check_viewer.py [dist/ThzLab]` starts the window (from sources or a
  build) on a journal of one entry and asks its viewer over Chromium's debugging port
  whether the entry's table and Mermaid diagram are drawn (needs a display; the release
  runs it on the build).
- `uv run python release.py X.Y.Z` (or `X.Y.Z-beta.N`, a pre-release on GitHub and PyPI)
  stamps one version on the program (`thzlab_gui/version.py`, as the tag spells it) and on
  every package (PEP 440, exact pins between them), runs `uv lock`, commits, tags `vX.Y.Z` and
  pushes (`--again` moves an existing tag after fixes). `.github/workflows/release.yml` then
  tests, builds the Windows x64 zip, publishes the GitHub release that Help → Check for
  updates installs (`thzlab_gui/updates.py`, standalone `thzlab_gui/updater.py` built as
  `updater.exe`) and the packages on PyPI (repository secret `PYPI_API_TOKEN`).
  `.github/workflows/ci.yml` runs the tests on every push.
- `uv build --all-packages -o dist/packages` builds the packages;
  `uv run --package thzlab-core python check_packages.py dist/packages` installs them into
  clean environments as a user gets them.

## RTK (Rust Token Killer) — Required

RTK is installed and available on `PATH`. Agents use RTK for every supported shell command
(`rtk git status|diff|log|add|commit|push|pull`, `rtk rg`, `rtk read`, `rtk ls`, `rtk find`,
`rtk test uv run pytest …`); the raw command only when exact unfiltered output is needed or
RTK fails.

## Python and uv — Required

All Python environment and command interactions go through `uv`: `uv sync`,
`uv add`/`uv remove` (with `--package <member>` for workspace packages), `uv run …`. Never
`pip` directly, never a hand-made virtual environment. Every `pyproject.toml` and `uv.lock`
stays committed and in sync.

## Coding Style & Naming Conventions

Python 3.12, 4-space indentation, Black; autoflake removes unused imports. Dates are ISO
(`2026-12-08`), times with their offset; the model's answer, operation arguments and files
are typed (msgspec Structs, dataclasses), never loose dicts passed around. Keep comments
short and for the non-obvious (a model's or a library's behaviour, a file-format choice).

## Testing Guidelines

Tests live next to each package (`packages/*/tests`, `test_*.py`, pytest); `tests/` at the
root checks the whole repository. Tests never touch the network or the real keyring: the
simulated model, a local fake API for `openai_digitizer`, a fake ACP agent
(`packages/thzlab-core/tests/fake_acp.py`) for `codex_digitizer`, a Telegram of the tests
(an aiogram session, `packages/thzlab-bot/tests/conftest.py`) for the bot, a fake bot
program (`packages/thzlab-gui/tests/fake_bot.py`) for the window's child process,
`tmp_path` journals; other programs (`thzlab_gui.programs`) are never started. GUI tests run
offscreen and keep QtWebEngine out (the HTML of `render.py` is tested instead). Waits are on
a condition, never on a fixed time.

During work run the tests of what you touched (its test files); run the full suite only
before a merge, and say in the report which you ran.

## Commit & Pull Request Guidelines

Short imperative messages, optionally with a conventional prefix (`feat:`, `fix:`,
`docs:`). Pull requests describe the affected package, list manual test steps (journal,
simulated or a real model) and include screenshots for visible UI changes.

No AI attribution anywhere in the history: commit messages, tags, pull requests and release
notes carry no `Co-Authored-By` trailer for an AI assistant, no "Generated with …" line and
no other mention of the assistant or model. The author of every commit is the repository
owner. This rule overrides any default attribution an agent or tool would add.

## Security & Configuration Tips

Keys of model servers live only in the system keyring, never in files, profiles or logs.
Do not commit credentials, a personal journal or machine-specific settings; keep generated
outputs (`dist/`, `build/`, `web/vendor/`, `.thzlab/`) out of review.
