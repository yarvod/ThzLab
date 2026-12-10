"""The journal's folders: entries (`entry.md`, `data.json`, `pages/`, `digitized.json`,
`.history/`), the inbox and `.trash/`.

`entry.md` is YAML front matter in a fixed order of fields, then the Markdown body.
`data.json` is derived from it on every write and never read back.
"""

from __future__ import annotations

import json
import shutil
from collections.abc import Iterable, Sequence
from datetime import date, datetime
from pathlib import Path

import msgspec
import yaml

from thzlab_core.adapters.atomic import write_atomic
from thzlab_core.adapters.images import is_image
from thzlab_core.application.errors import BrokenEntry, EntryNotFound
from thzlab_core.domain.digitized import Attempt
from thzlab_core.domain.entry import Entry, Status, Version

ENTRIES = "entries"
INBOX = "inbox"
TRASH = ".trash"
DERIVED = ".thzlab"  # index, thumbnails: built again from the files at any time
ENTRY_FILE = "entry.md"
DATA_FILE = "data.json"
DIGITIZED_FILE = "digitized.json"
PAGES = "pages"
HISTORY = ".history"

# The front matter's fields in the order they are written
FIELDS = (
    "id",
    "title",
    "date",
    "created",
    "updated",
    "status",
    "tags",
    "attachments",
    "images",
    "rotations",
    "summary",
)
_VERSION_TIME = "%Y-%m-%dT%H-%M-%S"


class _Attempts(msgspec.Struct):
    attempts: list[Attempt]


class FileStore:
    """Entries as folders under `entries/`."""

    def __init__(self, root: Path):
        self._root = root
        self._entries = root / ENTRIES

    def stamps(self) -> dict[str, str]:
        if not self._entries.is_dir():
            return {}
        return {
            folder.name: _stamp(folder / ENTRY_FILE)
            for folder in self._entries.iterdir()
            if (folder / ENTRY_FILE).is_file()
        }

    def exists(self, entry_id: str) -> bool:
        return (self._entries / entry_id).exists()

    def read(self, entry_id: str) -> Entry:
        file = self.entry_file(entry_id)
        try:
            text = file.read_text(encoding="utf-8")
        except FileNotFoundError:
            raise EntryNotFound(entry_id) from None
        modified = datetime.fromtimestamp(file.stat().st_mtime).astimezone()
        return parse_entry(entry_id, text, modified)

    def write(self, entry: Entry, keep_history: bool) -> str:
        file = self.entry_file(entry.id)
        if keep_history and file.exists():
            self._keep(file)
        write_atomic(file, render_entry(entry).encode("utf-8"))
        data = json.dumps(derived_data(entry), ensure_ascii=False, indent=2) + "\n"
        write_atomic(file.with_name(DATA_FILE), data.encode("utf-8"))
        return _stamp(file)

    def entry_dir(self, entry_id: str) -> Path:
        return self._entries / entry_id

    def entry_file(self, entry_id: str) -> Path:
        return self._entries / entry_id / ENTRY_FILE

    def add_pages(self, entry_id: str, files: Sequence[Path]) -> tuple[str, ...]:
        return self._put_pages(entry_id, files, shutil.move)

    def copy_pages(self, entry_id: str, files: Sequence[Path]) -> tuple[str, ...]:
        return self._put_pages(entry_id, files, shutil.copy2)

    def _put_pages(self, entry_id: str, files: Sequence[Path], put) -> tuple[str, ...]:
        """Photos into the entry's `pages/` as p1, p2…, after those it has."""
        pages = self.entry_dir(entry_id) / PAGES
        pages.mkdir(parents=True, exist_ok=True)
        taken = [int(p.stem[1:]) for p in pages.iterdir() if p.stem[1:].isdigit()]
        number = max(taken, default=0)
        names = []
        for source in files:
            number += 1
            target = pages / f"p{number}{source.suffix.lower()}"
            put(source, target)
            names.append(f"{PAGES}/{target.name}")
        return tuple(names)

    def remove_pages(self, entry_id: str, images: Sequence[str]) -> None:
        folder = self.entry_dir(entry_id)
        for image in images:
            (folder / image).unlink()

    def page_files(self) -> list[Path]:
        if not self._entries.is_dir():
            return []
        return [p for p in self._entries.glob(f"*/{PAGES}/*") if is_image(p)]

    def attempts(self, entry_id: str) -> list[Attempt]:
        file = self.entry_dir(entry_id) / DIGITIZED_FILE
        if not file.exists():
            return []
        return msgspec.json.decode(file.read_bytes(), type=_Attempts).attempts

    def add_attempt(self, entry_id: str, attempt: Attempt) -> None:
        attempts = [*self.attempts(entry_id), attempt]
        data = msgspec.json.format(msgspec.json.encode(_Attempts(attempts)), indent=2)
        write_atomic(self.entry_dir(entry_id) / DIGITIZED_FILE, data + b"\n")

    def versions(self, entry_id: str) -> list[Version]:
        folder = self.entry_dir(entry_id) / HISTORY
        if not folder.is_dir():
            return []
        names = sorted((p.stem for p in folder.glob("*.md")), reverse=True)
        return [
            Version(name, datetime.strptime(name[:19], _VERSION_TIME).astimezone())
            for name in names
        ]

    def read_version(self, entry_id: str, name: str) -> Entry:
        file = self.entry_dir(entry_id) / HISTORY / f"{name}.md"
        try:
            text = file.read_text(encoding="utf-8")
        except FileNotFoundError:
            raise EntryNotFound(f"{entry_id} (version {name})") from None
        return parse_entry(
            entry_id, text, datetime.fromtimestamp(file.stat().st_mtime).astimezone()
        )

    def trash(self, entry_id: str) -> None:
        folder = self.entry_dir(entry_id)
        if not folder.exists():
            raise EntryNotFound(entry_id)
        shutil.move(folder, unique(self._root / TRASH / ENTRIES / entry_id))

    def _keep(self, file: Path) -> None:
        """The current `entry.md` into `.history/`, named by when it was written."""
        written = datetime.fromtimestamp(file.stat().st_mtime)
        target = unique(file.parent / HISTORY / f"{written:{_VERSION_TIME}}.md")
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(file, target)


class InboxFolder:
    """Photos in `inbox/` that are no entry's pages yet."""

    def __init__(self, root: Path):
        self._root = root
        self._folder = root / INBOX

    def files(self) -> list[Path]:
        return self.photos([self._folder])

    def photos(self, paths: Iterable[Path]) -> list[Path]:
        found = []
        for path in paths:
            if path.is_dir():
                found.extend(
                    sorted(p for p in path.iterdir() if p.is_file() and is_image(p))
                )
            elif self.is_photo(path):
                found.append(path)
        return found

    def is_photo(self, path: Path) -> bool:
        return path.is_file() and is_image(path)

    def add(self, source: Path) -> Path:
        target = unique(self._folder / source.name)
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(source, target)
        return target

    def trash(self, path: Path) -> None:
        target = unique(self._root / TRASH / INBOX / path.name)
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.move(path, target)


def _stamp(file: Path) -> str:
    """What tells that a file changed: its time and its size. The time alone misses
    a change within one tick of the file system's clock (Windows may keep it)."""
    stat = file.stat()
    return f"{stat.st_mtime_ns}:{stat.st_size}"


def unique(path: Path) -> Path:
    """`path`, or `name-2.ext`, `name-3.ext`… when it is taken."""
    candidate = path
    number = 1
    while candidate.exists():
        number += 1
        candidate = path.with_name(f"{path.stem}-{number}{path.suffix}")
    return candidate


def render_entry(entry: Entry) -> str:
    lines = [
        "---",
        *(f"{name}: {_yaml(_field(entry, name))}" for name in FIELDS),
        "---",
    ]
    body = (
        entry.body if entry.body.endswith("\n") or not entry.body else entry.body + "\n"
    )
    return "\n".join(lines) + "\n\n" + body


def parse_entry(entry_id: str, text: str, modified: datetime) -> Entry:
    """An entry from its `entry.md`; one without front matter (written by hand) gets
    what can be told of it. The folder's name is its id. Raises BrokenEntry."""
    meta, body = _split(entry_id, text)
    try:
        return Entry(
            id=entry_id,
            title=str(meta.get("title") or ""),
            date=_date(meta.get("date")),
            created=_datetime(meta.get("created"), modified),
            updated=_datetime(meta.get("updated"), modified),
            status=Status(meta.get("status") or Status.REVIEWED),
            tags=_strings(meta.get("tags")),
            attachments=_strings(meta.get("attachments")),
            images=_strings(meta.get("images")),
            rotations=_rotations(meta.get("rotations")),
            summary=str(meta.get("summary") or ""),
            body=body,
        )
    except (TypeError, ValueError) as error:
        raise BrokenEntry(entry_id, f"front matter: {error}") from error


def derived_data(entry: Entry) -> dict:
    """`data.json`: the entry's metadata and its tables with numbers, for scripts."""
    return {
        "id": entry.id,
        "title": entry.title,
        "date": entry.date.isoformat() if entry.date else None,
        "status": entry.status.value,
        "tags": list(entry.tags),
        "attachments": list(entry.attachments),
        "summary": entry.summary,
        "tables": [
            {
                "title": table.title,
                "columns": list(table.columns),
                "units": list(table.units),
                "rows": [list(row) for row in table.values()],
                "doubts": [list(cell) for cell in table.doubtful()],
            }
            for table in entry.tables
        ],
        "diagrams": [{"title": d.title, "mermaid": d.mermaid} for d in entry.diagrams],
        "doubts": [d.text for d in entry.doubts],
    }


def _split(entry_id: str, text: str) -> tuple[dict, str]:
    if not text.startswith("---\n"):
        return {}, text
    end = text.find("\n---", 3)
    if end < 0:
        raise BrokenEntry(entry_id, "the front matter has no closing ---")
    try:
        meta = yaml.safe_load(text[4:end]) or {}
    except yaml.YAMLError as error:
        raise BrokenEntry(entry_id, f"front matter: {error}") from error
    if not isinstance(meta, dict):
        raise BrokenEntry(entry_id, "the front matter is not a mapping of fields")
    rest = text[end + len("\n---") :].removeprefix("\n")  # the closing line's end
    return meta, rest.removeprefix("\n")  # and the blank line after it


def _field(entry: Entry, name: str):
    """A field as the front matter writes it: the turned pages as a mapping."""
    value = getattr(entry, name)
    return dict(value) if name == "rotations" else value


def _yaml(value) -> str:
    if value is None:
        return "null"
    if isinstance(value, Status):
        return value.value
    if isinstance(value, datetime):
        return value.isoformat(timespec="seconds")
    if isinstance(value, date):
        return value.isoformat()
    if isinstance(value, tuple):
        return _dump(list(value), default_flow_style=True)
    if isinstance(value, dict):
        return _dump(value, default_flow_style=True, sort_keys=False)
    if isinstance(value, str) and "\n" in value:
        return _dump(value, default_style='"')
    return _dump(value)


def _dump(value, **style) -> str:
    text = yaml.safe_dump(value, allow_unicode=True, width=1_000_000, **style)
    return text.removesuffix("\n...\n").strip()


def _date(value) -> date | None:
    if value is None or value == "":
        return None
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    return date.fromisoformat(str(value))


def _datetime(value, default: datetime) -> datetime:
    if value is None or value == "":
        return default
    if isinstance(value, datetime):
        moment = value
    elif isinstance(value, date):
        moment = datetime(value.year, value.month, value.day)
    else:
        moment = datetime.fromisoformat(str(value))
    return moment if moment.tzinfo else moment.astimezone()


def _rotations(value) -> tuple[tuple[str, int], ...]:
    if value is None:
        return ()
    if not isinstance(value, dict):
        raise ValueError("rotations are pages and their degrees")
    return tuple((str(image), int(degrees)) for image, degrees in value.items())


def _strings(value) -> tuple[str, ...]:
    if value is None:
        return ()
    if isinstance(value, str):
        return (value,)
    return tuple(str(item) for item in value)
