from thzlab_gui.render import DIAGRAM_CAPTION, DOUBT_TIP, EMPTY, render

BODY = """\
## IV при 4.2 K

IV-кривая
| Vb, mV | I, uA |
|-------:|------:|
| 0,5    | 0,1   |
| 2,8    | ⟦?41⟧ |

```mermaid
flowchart LR
  LO[⟦?Гетеродин⟧] --> Mixer
```
"""


def body_of(html: str) -> str:
    return html.split("<body>", 1)[1]


def test_tables_headings_and_a_caption_line_right_above_the_table():
    html = body_of(render(BODY).html)

    assert "<h2>IV при 4.2 K</h2>" in html
    assert "<p>IV-кривая</p>" in html
    assert '<th style="text-align:right">Vb, mV</th>' in html
    assert '<td style="text-align:right">0,5</td>' in html


def test_doubts_are_marked_in_text_and_cells_but_not_in_code():
    html = body_of(render("смещение ⟦?2,8⟧ мВ, `⟦?x⟧`\n\n" + BODY).html)

    assert f'<mark class="doubt" title="{DOUBT_TIP}">2,8</mark>' in html
    assert f'<mark class="doubt" title="{DOUBT_TIP}">41</mark>' in html
    assert "<code>⟦?x⟧</code>" in html


def test_a_doubt_across_emphasis_is_one_mark():
    html = body_of(render("ток ⟦?**41**⟧ мкА").html)

    assert f'<mark class="doubt" title="{DOUBT_TIP}"><strong>41</strong></mark>' in html


def test_an_unclosed_doubt_mark_is_closed_at_the_line_end():
    html = body_of(render("ток ⟦?41 мкА").html)

    assert html.count("<mark") == html.count("</mark>") == 1


def test_mermaid_without_its_script_is_code_with_a_caption():
    page = render(BODY)

    assert DIAGRAM_CAPTION in page.html
    assert "<script" not in page.html
    # Doubts are taken out of a diagram: mermaid would not read them
    assert "LO[Гетеродин] --&gt; Mixer" in page.html


def test_mermaid_with_its_script_is_drawn_from_the_local_file(tmp_path):
    script = tmp_path / "mermaid.min.js"
    script.write_text("// mermaid", encoding="utf-8")

    page = render(BODY, mermaid=script)

    assert '<pre class="mermaid">flowchart LR' in page.html
    assert f'<script src="{script.as_uri()}"></script>' in page.html
    assert "http" not in page.html.split("<body>")[0].replace(script.as_uri(), "")
    assert page.base == tmp_path


def test_words_a_search_found_are_lit_as_prefixes_any_case():
    html = body_of(render("Смеситель №4, смещение; асмеситель", marks=["смес"]).html)

    assert '<mark class="hit">Смес</mark>итель' in html
    assert "асмеситель" in html  # not at a word's start


def test_html_in_the_text_is_shown_not_run():
    html = body_of(render('<script>alert(1)</script> <b onclick="x">b</b>').html)

    assert "<script>" not in html
    assert "&lt;script&gt;" in html


def test_an_empty_body_says_so():
    assert EMPTY in render("").html


def test_the_page_is_dark():
    html = render("x").html

    assert "background: #1f1f1f" in html
