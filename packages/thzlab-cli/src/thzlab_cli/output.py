"""How the command shows the journal: readable lines, or JSON for scripts."""

from __future__ import annotations

import csv
import dataclasses
import enum
import io
import json
import sys
from datetime import date, datetime
from pathlib import Path

from thzlab_core.application.providers import Kind as ProviderKind
from thzlab_core.application.providers import Provider
from thzlab_core.domain.attachment import Attachment, Kind
from thzlab_core.domain.entry import Entry, EntrySummary
from thzlab_core.domain.grouping import InboxItem
from thzlab_core.domain.query import Hit, TableRef

_BOLD = "\033[1m"
_PLAIN = "\033[0m"


def to_json(value) -> str:
    return json.dumps(_builtins(value), ensure_ascii=False, indent=2)


def entry_line(entry: EntrySummary) -> str:
    """`2026-12-08  2026-12-08-7f3a9c  draft     IV-кривые  #sis #iv  table diagram doubts:1`"""
    marks = [f"#{t}" for t in entry.tags]
    holds = []
    if entry.tables:
        holds.append("table" if entry.tables == 1 else f"tables:{entry.tables}")
    if entry.diagrams:
        holds.append("diagram" if entry.diagrams == 1 else f"diagrams:{entry.diagrams}")
    if entry.doubts:
        holds.append(f"doubts:{entry.doubts}")
    title = entry.title or entry.first_line or "(untitled)"
    parts = [entry.day.isoformat(), entry.id, f"{entry.status.value:<10}", title]
    return "  ".join(
        parts + [" ".join(marks)] * bool(marks) + [" ".join(holds)] * bool(holds)
    )


def hit_lines(hit: Hit, color: bool) -> list[str]:
    lines = [entry_line(hit.entry)]
    if hit.snippet:
        lines.append("    " + highlighted(hit.snippet, hit.marks, color))
    return lines


def highlighted(text: str, marks: tuple[tuple[int, int], ...], color: bool) -> str:
    if not color:
        return text
    out = []
    last = 0
    for start, end in marks:
        out += [text[last:start], _BOLD, text[start:end], _PLAIN]
        last = end
    return "".join(out) + text[last:]


# How a provider signs in, as its line tells
SIGNS_IN = {
    ProviderKind.API: lambda p: "key" if p.has_key else "no key",
    ProviderKind.CODEX: lambda p: "codex login",
}


def provider_line(provider: Provider, default: Provider | None) -> str:
    """`* openai  gpt-4.1  https://api.openai.com/v1  (key)`: * marks the default."""
    mark = "*" if default and provider.name == default.name else " "
    model = provider.model or "(its own model)"
    signs_in = SIGNS_IN[provider.kind](provider)
    return f"{mark} {provider.name}  {model}  {provider.where}  ({signs_in})"


def attachment_line(attachment: Attachment) -> str:
    """`data/2026-12-08  folder, 2 report(s)`: as the entry keeps it, and what is there."""
    what = {
        Kind.FOLDER: "folder",
        Kind.FILE: "file",
        Kind.MISSING: "not found",
    }[attachment.kind]
    if attachment.kind is Kind.FOLDER and attachment.reports:
        what += f", {len(attachment.reports)} report(s)"
    return f"{attachment.text}  {what}"


def entry_text(
    entry: Entry, photos: list[Path], attachments: list[Attachment] = ()
) -> str:
    rows = [
        ("id", entry.id),
        ("date", entry.date.isoformat() if entry.date else ""),
        ("status", entry.status.value),
        ("notebook", entry.notebook),
        ("pages", ", ".join(str(p) for p in entry.pages)),
        ("tags", " ".join(f"#{t}" for t in entry.tags)),
        ("photos", " ".join(str(photo) for photo in photos)),
        ("attached", "\n          ".join(attachment_line(a) for a in attachments)),
        ("summary", entry.summary),
    ]
    head = [entry.title or "(untitled)"] + [f"{k:<9} {v}" for k, v in rows if v]
    return "\n".join(head) + "\n\n" + entry.body.rstrip() + "\n"


def inbox_lines(groups: list[tuple[InboxItem, ...]]) -> list[str]:
    lines = []
    for group in groups:
        first, last = group[0].taken_at, group[-1].taken_at
        span = f"{first:%Y-%m-%d %H:%M}" + (f"–{last:%H:%M}" if last != first else "")
        lines.append(f"{span}  {len(group)} photo(s)")
        lines += [f"    {item.path}" for item in group]
    return lines


def table_text(ref: TableRef) -> str:
    table = ref.table
    title = f"{ref.day.isoformat()} · {ref.entry_title}"
    if table.title:
        title += f" · {table.title}"
    header = [_header(name, unit) for name, unit in zip(table.columns, table.units)]
    rows = [header] + [list(row) for row in table.rows]
    widths = [max(len(row[c]) for row in rows) for c in range(len(header))]
    lines = [f"{title}  ({ref.entry_id})"]
    for i, row in enumerate(rows):
        lines.append(
            "  " + "  ".join(cell.ljust(w) for cell, w in zip(row, widths)).rstrip()
        )
        if i == 0:
            lines.append("  " + "  ".join("-" * w for w in widths))
    return "\n".join(lines)


def tables_csv(refs: list[TableRef]) -> str:
    """Each table under its own header row: entry, day, table, then its columns."""
    out = io.StringIO()
    writer = csv.writer(out, lineterminator="\n")
    for i, ref in enumerate(refs):
        if i:
            writer.writerow([])
        header = [_header(n, u) for n, u in zip(ref.table.columns, ref.table.units)]
        writer.writerow(["entry", "date", "table", *header])
        for row in ref.table.values():
            cells = ["" if v is None else v for v in row]
            writer.writerow(
                [ref.entry_id, ref.day.isoformat(), ref.table.title, *cells]
            )
    return out.getvalue()


def table_json(ref: TableRef) -> dict:
    return {
        "entry_id": ref.entry_id,
        "entry_title": ref.entry_title,
        "date": ref.day.isoformat(),
        "index": ref.index,
        "title": ref.table.title,
        "columns": list(ref.table.columns),
        "units": list(ref.table.units),
        "rows": [list(row) for row in ref.table.values()],
        "doubts": [list(cell) for cell in ref.table.doubtful()],
    }


def color_wanted() -> bool:
    return sys.stdout.isatty()


def _header(name: str, unit: str) -> str:
    return f"{name}, {unit}" if unit else name


def _builtins(value):
    if dataclasses.is_dataclass(value) and not isinstance(value, type):
        return {
            f.name: _builtins(getattr(value, f.name)) for f in dataclasses.fields(value)
        }
    if isinstance(value, enum.Enum):
        return value.value
    if isinstance(value, (datetime, date)):
        return value.isoformat()
    if isinstance(value, Path):
        return str(value)
    if isinstance(value, dict):
        return {str(k): _builtins(v) for k, v in value.items()}
    if isinstance(value, (list, tuple, set, frozenset)):
        return [_builtins(v) for v in value]
    return value
