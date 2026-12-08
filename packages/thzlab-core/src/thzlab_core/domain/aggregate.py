"""Tables of many entries put together: those with the same columns become one table,
each row saying the entry and the day it came from."""

from __future__ import annotations

import csv
import io
import json
from dataclasses import dataclass

from thzlab_core.domain.query import TableRef

ENTRY_COLUMN = "entry"
DATE_COLUMN = "date"


@dataclass(frozen=True)
class TableGroup:
    """Tables with the same columns and units, in the order found."""

    columns: tuple[str, ...]
    units: tuple[str, ...]
    sources: tuple[TableRef, ...]

    @property
    def title(self) -> str:
        """The title most of its tables have."""
        titles = [ref.table.title for ref in self.sources if ref.table.title]
        return max(titles, key=titles.count) if titles else ""

    def header(self) -> tuple[str, ...]:
        """Entry, date, then each column with its unit: `Vb, mV`."""
        named = (f"{c}, {u}" if u else c for c, u in zip(self.columns, self.units))
        return (ENTRY_COLUMN, DATE_COLUMN, *named)

    def rows(self) -> tuple[tuple[float | str | None, ...], ...]:
        """Every row of its tables, typed, after the entry and the day it came from."""
        return tuple(
            (ref.entry_id, ref.day.isoformat(), *values)
            for ref in self.sources
            for values in ref.table.values()
        )

    def sources_of_rows(self) -> tuple[TableRef, ...]:
        """For each row of `rows()`, the table it came from."""
        return tuple(ref for ref in self.sources for _ in ref.table.rows)


def group_tables(refs: list[TableRef]) -> list[TableGroup]:
    """Tables grouped by their columns and units (case and spaces aside), each group in
    the order its first table was found."""
    groups: dict[tuple, list[TableRef]] = {}
    for ref in refs:
        groups.setdefault(_signature(ref), []).append(ref)
    return [
        TableGroup(found[0].table.columns, found[0].table.units, tuple(found))
        for found in groups.values()
    ]


def single(ref: TableRef) -> TableGroup:
    """One table as a group of its own."""
    return TableGroup(ref.table.columns, ref.table.units, (ref,))


def to_csv(group: TableGroup) -> str:
    out = io.StringIO()
    writer = csv.writer(out, lineterminator="\n")
    writer.writerow(group.header())
    for row in group.rows():
        writer.writerow(["" if value is None else value for value in row])
    return out.getvalue()


def to_tsv(group: TableGroup) -> str:
    """Tab-separated, as a spreadsheet pastes it."""
    lines = ["\t".join(group.header())]
    for row in group.rows():
        lines.append("\t".join("" if v is None else str(v) for v in row))
    return "\n".join(lines) + "\n"


def to_json(group: TableGroup) -> str:
    data = {
        "title": group.title,
        "columns": list(group.header()),
        "rows": [list(row) for row in group.rows()],
    }
    return json.dumps(data, ensure_ascii=False, indent=2) + "\n"


def _signature(ref: TableRef) -> tuple:
    def norm(text: str) -> str:
        return " ".join(text.lower().split())

    return tuple(map(norm, ref.table.columns)), tuple(map(norm, ref.table.units))
