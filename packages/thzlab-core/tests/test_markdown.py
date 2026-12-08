from thzlab_core.domain import markdown

BODY = """\
## IV при 4.2 K

IV-кривая:
| Vb, mV | I (uA) | note |
|-------:|------:|------|
| 0,5    | 0.1   | ok   |
| 2,8    | ⟦?41⟧ |      |
| −1 234,5 | 1.2·10^-3 | a \\| b |

Щель ⟦?2.8⟧ мВ.

```text
| not | a table |
|-----|---------|
| 1   | 2       |
```

```mermaid
flowchart LR
  LO --> Mixer
```
"""


def test_tables_with_units_titles_and_numbers():
    (table,) = markdown.tables(BODY)
    assert table.title == "IV-кривая"
    assert table.columns == ("Vb", "I", "note")
    assert table.units == ("mV", "uA", "")
    assert table.rows[2] == ("−1 234,5", "1.2·10^-3", "a | b")
    assert table.values() == (
        (0.5, 0.1, "ok"),
        (2.8, 41.0, None),
        (-1234.5, 1.2e-3, "a | b"),
    )
    assert table.doubtful() == ((1, 1),)


def test_a_table_without_a_line_above_takes_the_heading():
    body = "# Охлаждение\n\nДолгий абзац текста, который описывает охлаждение криостата, залив гелия и всё прочее подробно.\n\n| T, K |\n|---|\n| 4.2 |\n"
    assert markdown.tables(body)[0].title == "Охлаждение"


def test_ragged_rows_fit_the_header():
    (table,) = markdown.tables("| a | b |\n|---|---|\n| 1 |\n| 1 | 2 | 3 |\n")
    assert table.rows == (("1", ""), ("1", "2"))


def test_diagrams_only_from_mermaid_fences():
    (diagram,) = markdown.diagrams(BODY)
    assert diagram.mermaid == "flowchart LR\n  LO --> Mixer"
    assert diagram.title == "IV при 4.2 K"


def test_doubts_and_unmark():
    found = markdown.doubts(BODY)
    assert [d.text for d in found] == ["41", "2.8"]
    resolved = markdown.unmark(BODY, found[1])
    assert "Щель 2.8 мВ." in resolved
    assert [d.text for d in markdown.doubts(resolved)] == ["41"]


def test_numbers():
    assert markdown.number("2,8") == 2.8
    assert markdown.number("**3**") == 3.0
    assert markdown.number("1,2×10^(-3)") == 1.2e-3
    assert markdown.number("~5") is None
    assert markdown.number("2.8.1") is None


def test_first_line_skips_headings_and_tables():
    assert markdown.first_line(BODY) == "IV-кривая:"
    assert markdown.first_line("# Только заголовок\n") == "Только заголовок"
    assert markdown.first_line("- **Залили** гелий в 10:40\n") == "Залили гелий в 10:40"


def test_plain_text_for_search():
    text = markdown.plain(BODY)
    assert "## " not in text and "|-------:|" not in text and "⟦" not in text
    assert "| not | a table |" in text  # a code block stays as written
    assert "Vb, mV I (uA) note" in text
    assert "flowchart LR" in text
