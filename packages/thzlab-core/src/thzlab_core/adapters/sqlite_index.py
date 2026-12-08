"""The search index in SQLite (`.thzlab/index.sqlite`): FTS5 over titles, summaries,
bodies and labels; tags, devices, pages and tables beside it for filters and facets.

It is derived: a schema of another version is dropped and built again from the files.
Every thread gets its own connection; WAL lets a window read while another process or a
worker thread writes.
"""

from __future__ import annotations

import json
import sqlite3
import threading
from datetime import date, datetime
from pathlib import Path

from thzlab_core.domain.entry import Entry, EntrySummary, Status, summarize
from thzlab_core.domain.markdown import Table, plain
from thzlab_core.domain.query import Facet, Facets, Has, Hit, Query, TableRef

SCHEMA_VERSION = 2  # 2: stamps are text (adapters/files.py)
_MARK_START = ""  # private-use characters around matched words of a snippet
_MARK_END = ""
_SNIPPET_TOKENS = 16
# bm25 weights of the FTS columns: title, summary, body, labels
_RANK = "bm25(search, 5.0, 2.0, 1.0, 3.0)"

_SCHEMA = """
CREATE TABLE entries(
    n INTEGER PRIMARY KEY,
    id TEXT NOT NULL UNIQUE,
    stamp TEXT NOT NULL,
    title TEXT NOT NULL,
    date TEXT,
    day TEXT NOT NULL,
    created TEXT NOT NULL,
    updated TEXT NOT NULL,
    status TEXT NOT NULL,
    notebook TEXT NOT NULL,
    notebook_key TEXT NOT NULL,
    pages TEXT NOT NULL,
    tags TEXT NOT NULL,
    devices TEXT NOT NULL,
    summary TEXT NOT NULL,
    first_line TEXT NOT NULL,
    image TEXT,
    tables INTEGER NOT NULL,
    diagrams INTEGER NOT NULL,
    doubts INTEGER NOT NULL
);
CREATE INDEX entries_day ON entries(day, created);
CREATE TABLE labels(n INTEGER NOT NULL, kind TEXT NOT NULL, value TEXT NOT NULL);
CREATE INDEX labels_value ON labels(kind, value);
CREATE INDEX labels_n ON labels(n);
CREATE TABLE pages(n INTEGER NOT NULL, page INTEGER NOT NULL);
CREATE INDEX pages_n ON pages(n);
CREATE TABLE entry_tables(n INTEGER NOT NULL, i INTEGER NOT NULL, data TEXT NOT NULL);
CREATE INDEX entry_tables_n ON entry_tables(n);
CREATE VIRTUAL TABLE search USING fts5(
    title, summary, body, labels, tokenize='unicode61 remove_diacritics 2'
);
"""
_TABLES = ("entries", "labels", "pages", "entry_tables", "search")
_TAG = "tag"
_DEVICE = "device"


class SqliteIndex:
    def __init__(self, path: Path):
        self._path = path
        self._connections: dict[int, sqlite3.Connection] = {}
        self._lock = threading.Lock()
        path.parent.mkdir(parents=True, exist_ok=True)
        self._ensure_schema()

    def stamps(self) -> dict[str, str]:
        return dict(self._db().execute("SELECT id, stamp FROM entries").fetchall())

    def put(self, entry: Entry, stamp: str) -> None:
        summary = summarize(entry)
        db = self._db()
        with db:
            self._remove(db, entry.id)
            n = db.execute(
                "INSERT INTO entries(id, stamp, title, date, day, created, updated, status,"
                " notebook, notebook_key, pages, tags, devices, summary, first_line, image,"
                " tables, diagrams, doubts) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (
                    entry.id,
                    stamp,
                    entry.title,
                    entry.date.isoformat() if entry.date else None,
                    entry.day.isoformat(),
                    entry.created.isoformat(),
                    entry.updated.isoformat(),
                    entry.status.value,
                    entry.notebook,
                    entry.notebook.casefold(),
                    json.dumps(entry.pages),
                    json.dumps(entry.tags, ensure_ascii=False),
                    json.dumps(entry.devices, ensure_ascii=False),
                    entry.summary,
                    summary.first_line,
                    summary.image,
                    summary.tables,
                    summary.diagrams,
                    summary.doubts,
                ),
            ).lastrowid
            db.executemany(
                "INSERT INTO labels(n, kind, value) VALUES (?, ?, ?)",
                [(n, _TAG, t) for t in entry.tags]
                + [(n, _DEVICE, d) for d in entry.devices],
            )
            db.executemany(
                "INSERT INTO pages(n, page) VALUES (?, ?)",
                [(n, p) for p in entry.pages],
            )
            db.executemany(
                "INSERT INTO entry_tables(n, i, data) VALUES (?, ?, ?)",
                [(n, i, _table_json(t)) for i, t in enumerate(entry.tables)],
            )
            db.execute(
                "INSERT INTO search(rowid, title, summary, body, labels) VALUES (?,?,?,?,?)",
                (
                    n,
                    entry.title,
                    entry.summary,
                    plain(entry.body),
                    " ".join(entry.tags + entry.devices),
                ),
            )

    def remove(self, entry_id: str) -> None:
        db = self._db()
        with db:
            self._remove(db, entry_id)

    def clear(self) -> None:
        db = self._db()
        with db:
            for table in _TABLES:
                db.execute(f"DELETE FROM {table}")

    def search(self, query: Query, limit: int, offset: int) -> list[Hit]:
        source, where, params = _matching(query)
        snippet = (
            f"snippet(search, -1, '{_MARK_START}', '{_MARK_END}', '…', {_SNIPPET_TOKENS})"
            if query.has_text
            else "''"
        )
        order = (
            f"{_RANK}, e.day DESC" if query.has_text else "e.day DESC, e.created DESC"
        )
        rows = self._db().execute(
            f"SELECT e.*, {snippet} AS snippet FROM {source} WHERE {where}"
            f" ORDER BY {order} LIMIT ? OFFSET ?",
            (*params, limit, offset),
        )
        return [_hit(row) for row in rows]

    def summary(self, entry_id: str) -> EntrySummary | None:
        row = (
            self._db()
            .execute("SELECT * FROM entries WHERE id = ?", (entry_id,))
            .fetchone()
        )
        return _summary(row) if row else None

    def count(self, query: Query) -> int:
        source, where, params = _matching(query)
        return (
            self._db()
            .execute(f"SELECT COUNT(*) FROM {source} WHERE {where}", params)
            .fetchone()[0]
        )

    def facets(self, query: Query) -> Facets:
        source, where, params = _matching(query)
        matched = f"SELECT e.n FROM {source} WHERE {where}"
        db = self._db()

        def counts(sql: str) -> tuple[Facet, ...]:
            return tuple(
                Facet(value, count) for value, count in db.execute(sql, params)
            )

        def labels(kind: str) -> tuple[Facet, ...]:
            return counts(
                f"SELECT value, COUNT(*) FROM labels WHERE kind = '{kind}' AND n IN ({matched})"
                " GROUP BY value ORDER BY COUNT(*) DESC, value"
            )

        def grouped(column: str, order: str) -> tuple[Facet, ...]:
            return counts(
                f"SELECT {column} AS v, COUNT(*) FROM entries WHERE n IN ({matched})"
                f" AND {column} != '' GROUP BY v ORDER BY {order}"
            )

        return Facets(
            total=db.execute(f"SELECT COUNT(*) FROM ({matched})", params).fetchone()[0],
            tags=labels(_TAG),
            devices=labels(_DEVICE),
            notebooks=grouped("notebook", "COUNT(*) DESC, v"),
            statuses=grouped("status", "COUNT(*) DESC, v"),
            months=grouped("substr(day, 1, 7)", "v DESC"),
            days=grouped("day", "v DESC"),
        )

    def tables(self, query: Query) -> list[TableRef]:
        source, where, params = _matching(query)
        rows = self._db().execute(
            "SELECT e.id, e.title, e.day, t.i, t.data FROM entry_tables t"
            " JOIN entries e ON e.n = t.n"
            f" WHERE t.n IN (SELECT e.n FROM {source} WHERE {where})"
            " ORDER BY e.day DESC, e.created DESC, t.i",
            params,
        )
        return [
            TableRef(entry_id, title, date.fromisoformat(day), i, _table(data))
            for entry_id, title, day, i, data in rows
        ]

    def pages(self, notebook: str) -> dict[int, tuple[str, ...]]:
        found: dict[int, list[str]] = {}
        rows = self._db().execute(
            "SELECT p.page, e.id FROM pages p JOIN entries e ON e.n = p.n"
            " WHERE e.notebook_key = ? ORDER BY p.page, e.day, e.created",
            (notebook.casefold(),),
        )
        for page, entry_id in rows:
            found.setdefault(page, []).append(entry_id)
        return {page: tuple(ids) for page, ids in found.items()}

    def close(self) -> None:
        with self._lock:
            for connection in self._connections.values():
                connection.close()
            self._connections.clear()

    def _db(self) -> sqlite3.Connection:
        thread = threading.get_ident()
        with self._lock:
            connection = self._connections.get(thread)
            if connection is None:
                # Used by its own thread only; a dead thread's id may be given to a new one
                connection = sqlite3.connect(
                    self._path, timeout=10, check_same_thread=False
                )
                connection.row_factory = sqlite3.Row
                connection.execute("PRAGMA journal_mode=WAL")
                self._connections[thread] = connection
            return connection

    def _ensure_schema(self) -> None:
        db = self._db()
        if db.execute("PRAGMA user_version").fetchone()[0] == SCHEMA_VERSION:
            return
        with db:
            for table in _TABLES:
                db.execute(f"DROP TABLE IF EXISTS {table}")
            db.executescript(_SCHEMA)
            db.execute(f"PRAGMA user_version = {SCHEMA_VERSION}")

    @staticmethod
    def _remove(db: sqlite3.Connection, entry_id: str) -> None:
        row = db.execute("SELECT n FROM entries WHERE id = ?", (entry_id,)).fetchone()
        if row is None:
            return
        for table in ("labels", "pages", "entry_tables"):
            db.execute(f"DELETE FROM {table} WHERE n = ?", (row[0],))
        db.execute("DELETE FROM search WHERE rowid = ?", (row[0],))
        db.execute("DELETE FROM entries WHERE n = ?", (row[0],))


def _matching(query: Query) -> tuple[str, str, list]:
    """FROM and WHERE of the entries a query finds, and their parameters."""
    source = "entries e"
    clauses: list[str] = []
    params: list = []
    expression = _fts(query)
    if expression:
        source = "entries e JOIN search ON search.rowid = e.n"
        clauses.append("search MATCH ?")
        params.append(expression)
    for kind, values in ((_TAG, query.tags), (_DEVICE, query.devices)):
        for value in values:
            clauses.append(
                f"e.n IN (SELECT n FROM labels WHERE kind = '{kind}' AND value = ?)"
            )
            params.append(value)
    if query.notebook:
        clauses.append("e.notebook_key = ?")
        params.append(query.notebook.casefold())
    if query.date_from:
        clauses.append("e.day >= ?")
        params.append(query.date_from.isoformat())
    if query.date_to:
        clauses.append("e.day <= ?")
        params.append(query.date_to.isoformat())
    for has in query.has:
        clauses.append(
            {
                Has.TABLE: "e.tables > 0",
                Has.DIAGRAM: "e.diagrams > 0",
                Has.DOUBT: "e.doubts > 0",
            }[has]
        )
    if query.status:
        clauses.append("e.status = ?")
        params.append(query.status.value)
    if query.page is not None:
        clauses.append("e.n IN (SELECT n FROM pages WHERE page = ?)")
        params.append(query.page)
    return source, " AND ".join(clauses) or "1", params


def _fts(query: Query) -> str:
    """The FTS5 expression of the query's words and phrases: each quoted, the last word
    a prefix while it is typed. Words of punctuation alone find nothing and are left out."""
    words = [w for w in query.words if any(ch.isalnum() for ch in w)]
    terms = [_quoted(p) for p in query.phrases if any(ch.isalnum() for ch in p)]
    for i, word in enumerate(words):
        last = i == len(words) - 1 and query.prefix and query.words[-1] == word
        terms.append(_quoted(word) + ("*" if last else ""))
    return " ".join(terms)


def _quoted(text: str) -> str:
    return '"' + text.replace('"', '""') + '"'


def _hit(row: sqlite3.Row) -> Hit:
    text = []
    marks = []
    start = 0
    for ch in row["snippet"]:
        if ch == _MARK_START:
            start = len(text)
        elif ch == _MARK_END:
            marks.append((start, len(text)))
        else:
            text.append(ch)
    # One line: newlines become spaces, so the marks stay where they are
    return Hit(_summary(row), "".join(text).replace("\n", " "), tuple(marks))


def _summary(row: sqlite3.Row) -> EntrySummary:
    return EntrySummary(
        id=row["id"],
        title=row["title"],
        date=date.fromisoformat(row["date"]) if row["date"] else None,
        created=datetime.fromisoformat(row["created"]),
        updated=datetime.fromisoformat(row["updated"]),
        status=Status(row["status"]),
        notebook=row["notebook"],
        pages=tuple(json.loads(row["pages"])),
        tags=tuple(json.loads(row["tags"])),
        devices=tuple(json.loads(row["devices"])),
        summary=row["summary"],
        first_line=row["first_line"],
        image=row["image"],
        tables=row["tables"],
        diagrams=row["diagrams"],
        doubts=row["doubts"],
    )


def _table_json(table: Table) -> str:
    return json.dumps(
        {
            "title": table.title,
            "columns": table.columns,
            "units": table.units,
            "rows": table.rows,
        },
        ensure_ascii=False,
    )


def _table(data: str) -> Table:
    loaded = json.loads(data)
    return Table(
        title=loaded["title"],
        columns=tuple(loaded["columns"]),
        units=tuple(loaded["units"]),
        rows=tuple(tuple(row) for row in loaded["rows"]),
    )
