"""What an entry's Markdown holds besides prose: tables, Mermaid diagrams, doubts.

The body is the one source of all three: GFM tables (units in the column's header,
`Vb, mV` or `Vb (mV)`), ```` ```mermaid ```` blocks and the model's doubts written as
`⟦?text⟧`. Everything here reads them back; nothing is stored apart from the body.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

DOUBT_OPEN = "⟦?"
DOUBT_CLOSE = "⟧"
_DOUBT = re.compile(r"⟦\?(.*?)⟧", re.S)

_FENCE = re.compile(r"^ {0,3}(`{3,}|~{3,})\s*([^`\s]*)")
_HEADING = re.compile(r"^ {0,3}#{1,6}\s+(.*?)\s*#*\s*$")
_DELIMITER = re.compile(r"^\s*\|?\s*:?-+:?\s*(\|\s*:?-+:?\s*)*\|?\s*$")
_CELL_SPLIT = re.compile(r"(?<!\\)\|")
_UNIT_BRACKETS = re.compile(r"^(.*?\S)\s*[(\[]\s*([^()\[\]]{1,12}?)\s*[)\]]$")
_UNIT_COMMA = re.compile(r"^(.*?\S)\s*,\s*([^\s,]{1,10})$")
_LIST_MARK = re.compile(r"^\s*(?:[-*+>]|\d+[.)])\s+")
_EMPHASIS = re.compile(r"[*_`]+")
_POWER = re.compile(r"\s*[·×x*]\s*10\^?\(?([+-]?\d+)\)?$")
_NUMBER = re.compile(r"^[+-]?(\d+\.?\d*|\.\d+)([eE][+-]?\d+)?$")
_DIGIT_SPACES = re.compile(r"(?<=\d)[\s   ](?=\d)")

FIRST_LINE_LENGTH = 200


@dataclass(frozen=True)
class Doubt:
    """A reading the model was not sure of: `text` stood between `⟦?` and `⟧`."""

    start: int  # of `⟦?` in the body
    end: int  # after `⟧`
    text: str


@dataclass(frozen=True)
class Table:
    """A GFM table of the body; cells as written, doubt marks kept."""

    title: str
    columns: tuple[str, ...]
    units: tuple[str, ...]  # "" where the header names none
    rows: tuple[tuple[str, ...], ...]

    def values(self) -> tuple[tuple[float | str | None, ...], ...]:
        """Cells typed: a number where it reads as one (decimal comma too), else text,
        None where empty; doubt marks dropped."""
        return tuple(tuple(_value(cell) for cell in row) for row in self.rows)

    def doubtful(self) -> tuple[tuple[int, int], ...]:
        """(row, column) of every cell with a doubt."""
        return tuple(
            (r, c)
            for r, row in enumerate(self.rows)
            for c, cell in enumerate(row)
            if _DOUBT.search(cell)
        )


@dataclass(frozen=True)
class Diagram:
    title: str  # the nearest heading above it
    mermaid: str


def doubts(body: str) -> tuple[Doubt, ...]:
    return tuple(Doubt(m.start(), m.end(), m.group(1)) for m in _DOUBT.finditer(body))


def unmark(body: str, doubt: Doubt) -> str:
    """The body with one doubt resolved: its text stays, its marks go."""
    return body[: doubt.start] + doubt.text + body[doubt.end :]


def strip_doubts(text: str) -> str:
    return _DOUBT.sub(r"\1", text)


def number(cell: str) -> float | None:
    """`2,8`, `−0.5`, `1 234,5`, `1.2·10^-3` → a float; anything else → None."""
    text = _EMPHASIS.sub("", strip_doubts(cell)).strip()
    text = text.replace("−", "-").replace("–", "-")
    text = _DIGIT_SPACES.sub("", text)
    if "," in text and "." not in text:
        text = text.replace(",", ".")
    exponent = _POWER.search(text)
    if exponent:
        text = f"{text[: exponent.start()]}e{exponent.group(1)}"
    return float(text) if _NUMBER.match(text) else None


def tables(body: str) -> tuple[Table, ...]:
    lines, fenced = _lines(body)
    found = []
    i = 0
    while i < len(lines) - 1:
        if (
            not fenced[i]
            and not fenced[i + 1]
            and "|" in lines[i]
            and _DELIMITER.match(lines[i + 1])
        ):
            header = _cells(lines[i])
            end = i + 2
            while (
                end < len(lines)
                and not fenced[end]
                and "|" in lines[end]
                and lines[end].strip()
            ):
                end += 1
            names, units = zip(*(_unit(cell) for cell in header))
            rows = tuple(_fit(_cells(line), len(header)) for line in lines[i + 2 : end])
            found.append(Table(_table_title(lines, fenced, i), names, units, rows))
            i = end
        else:
            i += 1
    return tuple(found)


def diagrams(body: str) -> tuple[Diagram, ...]:
    lines, fenced = _lines(body)
    found = []
    i = 0
    while i < len(lines):
        opening = _FENCE.match(lines[i]) if not fenced[i] else None
        if opening is None:
            i += 1
            continue
        end = i + 1
        while end < len(lines) and fenced[end]:
            end += 1
        if opening.group(2).lower() == "mermaid":
            code = "\n".join(lines[i + 1 : end]).strip("\n")
            found.append(Diagram(_heading_above(lines, fenced, i), code))
        i = end + 1
    return tuple(found)


def first_line(body: str) -> str:
    """The first line of prose, cleaned of Markdown, for a list; else the first heading."""
    lines, fenced = _lines(body)
    heading = ""
    for line, inside in zip(lines, fenced):
        if inside or not line.strip() or _FENCE.match(line):
            continue
        if line.lstrip().startswith("|") or _DELIMITER.match(line):
            continue
        title = _HEADING.match(line)
        if title:
            heading = heading or _clean(title.group(1))
            continue
        return _clean(_LIST_MARK.sub("", line))[:FIRST_LINE_LENGTH]
    return heading[:FIRST_LINE_LENGTH]


def plain(body: str) -> str:
    """The body as words to search and to quote: no heading marks, table rules, pipes,
    fences, emphasis or doubt marks; one line per line of text, blank ones dropped."""
    lines, fenced = _lines(body)
    kept = []
    for line, inside in zip(lines, fenced):
        if not inside and (_FENCE.match(line) or _DELIMITER.match(line)):
            continue
        heading = _HEADING.match(line) if not inside else None
        text = heading.group(1) if heading else line
        if "|" in text and not inside:
            text = " ".join(cell for cell in _cells(text) if cell)
        text = _clean(text)
        if text:
            kept.append(text)
    return "\n".join(kept)


def _lines(body: str) -> tuple[list[str], list[bool]]:
    """The body's lines and, for each, whether it is inside a fenced block (the fence
    lines themselves are not)."""
    lines = body.splitlines()
    fenced = []
    opener = None
    for line in lines:
        mark = _FENCE.match(line)
        if opener is None:
            fenced.append(False)
            if mark:
                opener = mark.group(1)
        elif (
            mark
            and mark.group(1)[0] == opener[0]
            and len(mark.group(1)) >= len(opener)
            and not mark.group(2)
        ):
            fenced.append(False)
            opener = None
        else:
            fenced.append(True)
    return lines, fenced


def _cells(line: str) -> list[str]:
    inner = line.strip()
    if inner.startswith("|"):
        inner = inner[1:]
    if inner.endswith("|") and not inner.endswith("\\|"):
        inner = inner[:-1]
    return [cell.strip().replace("\\|", "|") for cell in _CELL_SPLIT.split(inner)]


def _fit(cells: list[str], width: int) -> tuple[str, ...]:
    return tuple((cells + [""] * width)[:width])


def _unit(header: str) -> tuple[str, str]:
    for pattern in (_UNIT_BRACKETS, _UNIT_COMMA):
        match = pattern.match(header)
        if match:
            return match.group(1).strip(), match.group(2).strip()
    return header, ""


def _value(cell: str) -> float | str | None:
    text = strip_doubts(cell).strip()
    if not text:
        return None
    value = number(text)
    return text if value is None else value


def _table_title(lines: list[str], fenced: list[bool], start: int) -> str:
    """The heading or the short line just above a table, else the nearest heading."""
    i = start - 1
    while i >= 0 and not lines[i].strip() and not fenced[i]:
        i -= 1
    if i >= 0 and not fenced[i] and not _FENCE.match(lines[i]):
        heading = _HEADING.match(lines[i])
        if heading:
            return _clean(heading.group(1))
        text = _clean(_LIST_MARK.sub("", lines[i])).rstrip(":").strip()
        if text and "|" not in lines[i] and len(text) <= 80:
            return text
    return _heading_above(lines, fenced, start)


def _heading_above(lines: list[str], fenced: list[bool], start: int) -> str:
    for i in range(start - 1, -1, -1):
        heading = _HEADING.match(lines[i]) if not fenced[i] else None
        if heading:
            return _clean(heading.group(1))
    return ""


def _clean(text: str) -> str:
    return _EMPHASIS.sub("", strip_doubts(text)).strip()
