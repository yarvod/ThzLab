"""An entry's Markdown as an HTML page for the viewer: GFM tables, Mermaid diagrams, the
model's doubts and the words a search found highlighted, in the window's dark colours.

No Qt: the viewer (a web view, or a text browser where there is none) only shows the page.
Mermaid draws diagrams from `web/vendor/mermaid.min.js` when the build fetched it
(scripts/fetch_web_assets.py), never from the network; without it a diagram is its code.
"""

from __future__ import annotations

import re
from collections.abc import Sequence
from dataclasses import dataclass
from html import escape
from pathlib import Path

from markdown_it import MarkdownIt
from markdown_it.rules_core import StateCore
from markdown_it.token import Token
from thzlab_core.domain.markdown import DOUBT_CLOSE, DOUBT_OPEN, strip_doubts

from thzlab_gui import colors

WEB = Path(__file__).parent / "web"
MERMAID_JS = WEB / "vendor" / "mermaid.min.js"
DOUBT_TIP = "Модель не уверена"
EMPTY = "Пока пусто"
DIAGRAM_CAPTION = "Диаграмма Mermaid"

CSS = f"""
html, body {{ background: {colors.BASE}; color: {colors.TEXT}; }}
body {{
    font-family: -apple-system, "Segoe UI", "Helvetica Neue", Arial, sans-serif;
    font-size: 14px; line-height: 1.55; margin: 0; padding: 14px 22px 40px 22px;
}}
h1, h2, h3, h4 {{ color: {colors.TEXT}; margin: 1.1em 0 0.4em 0; line-height: 1.3; }}
h1 {{ font-size: 1.5em; }}
h2 {{ font-size: 1.25em; border-bottom: 1px solid {colors.BORDER}; padding-bottom: 3px; }}
h3 {{ font-size: 1.1em; color: {colors.ACCENT}; }}
p {{ margin: 0.5em 0; }}
a {{ color: {colors.ACCENT}; }}
table {{ border-collapse: collapse; margin: 0.6em 0 1em 0; }}
th, td {{ border: 1px solid {colors.BORDER}; padding: 4px 10px; }}
th {{ background: {colors.PANEL}; border-bottom: 2px solid {colors.ACCENT}; }}
tr:nth-child(even) td {{ background: {colors.ALTERNATE}; }}
code, pre {{ font-family: Menlo, Consolas, "DejaVu Sans Mono", monospace; font-size: 12.5px; }}
code {{ background: {colors.PANEL}; padding: 1px 4px; border-radius: 3px; }}
pre {{ background: {colors.ALTERNATE}; border: 1px solid {colors.BORDER}; padding: 8px 10px;
       border-radius: 4px; overflow-x: auto; }}
pre code {{ background: transparent; padding: 0; }}
pre.mermaid {{ background: transparent; border: none; text-align: center; }}
.diagram {{ margin: 0.6em 0 1em 0; }}
.diagram .caption {{ color: {colors.MUTED}; font-size: 12px; margin-bottom: 2px; }}
blockquote {{ border-left: 3px solid {colors.ACCENT_DARK}; margin: 0.5em 0; padding: 0 12px;
              color: {colors.MUTED}; }}
mark.doubt {{ background: {colors.DOUBT_BACKGROUND}; color: {colors.DOUBT_TEXT};
              border-bottom: 1px dashed {colors.DOUBT_TEXT}; padding: 0 2px; }}
mark.hit {{ background: {colors.ACCENT}; color: {colors.ON_ACCENT}; padding: 0 1px; }}
.empty {{ color: {colors.MUTED}; font-style: italic; }}
hr {{ border: none; border-top: 1px solid {colors.BORDER}; }}
"""


@dataclass(frozen=True)
class Page:
    """An HTML document and the folder its relative URLs (the script) resolve against."""

    html: str
    base: Path


def mermaid_script() -> Path | None:
    """The local mermaid.js, when the build fetched it."""
    return MERMAID_JS if MERMAID_JS.is_file() else None


def render(
    body: str, *, marks: Sequence[str] = (), mermaid: Path | None = None
) -> Page:
    """The page of an entry's body; `marks` are the words a search found (as prefixes of
    words, any case), `mermaid` the script that draws diagrams."""
    content = _markdown().render(body, {"marks": tuple(marks), "mermaid": mermaid})
    if not content.strip():
        content = f'<p class="empty">{EMPTY}</p>'
    script = ""
    if mermaid is not None:
        script = (
            f'<script src="{mermaid.as_uri()}"></script>'
            "<script>mermaid.initialize({startOnLoad: true, theme: 'dark', "
            "securityLevel: 'strict'});</script>"
        )
    html = (
        '<!DOCTYPE html><html><head><meta charset="utf-8">'
        f"<style>{CSS}</style>{script}</head><body>{content}</body></html>"
    )
    return Page(html, (mermaid or MERMAID_JS).parent)


def _markdown() -> MarkdownIt:
    md = MarkdownIt("commonmark", {"html": False, "breaks": True})
    md.enable(["table", "strikethrough"])
    md.core.ruler.push("thzlab_marks", _highlight)
    md.add_render_rule("fence", _fence)
    return md


def _fence(self, tokens: list[Token], idx: int, options, env) -> str:
    token = tokens[idx]
    language = token.info.strip().split(maxsplit=1)[0].lower() if token.info else ""
    if language != "mermaid":
        return f"<pre><code>{escape(token.content)}</code></pre>\n"
    code = escape(strip_doubts(token.content))
    if env.get("mermaid") is not None:
        return f'<pre class="mermaid">{code}</pre>\n'
    return (
        f'<div class="diagram"><div class="caption">{DIAGRAM_CAPTION}</div>'
        f"<pre><code>{code}</code></pre></div>\n"
    )


_DOUBT_MARKS = re.compile(f"({re.escape(DOUBT_OPEN)}|{re.escape(DOUBT_CLOSE)})")


def _highlight(state: StateCore) -> None:
    """Doubts `⟦?…⟧` and the words a search found become <mark>s in the text of each
    paragraph, heading and table cell; code is left as written. A doubt may span
    emphasis (`⟦?x*y*⟧`): its marks are tracked across the pieces of a line."""
    words = _words(state.env.get("marks") or ())
    for token in state.tokens:
        if token.type != "inline" or not token.children:
            continue
        children: list[Token] = []
        inside = False
        for child in token.children:
            if child.type != "text":
                children.append(child)
                continue
            for piece in _DOUBT_MARKS.split(child.content):
                if piece == DOUBT_OPEN and not inside:
                    inside = True
                    children.append(_html(f'<mark class="doubt" title="{DOUBT_TIP}">'))
                elif piece == DOUBT_CLOSE and inside:
                    inside = False
                    children.append(_html("</mark>"))
                elif piece:
                    children.extend(_found(piece, words))
        if inside:
            children.append(_html("</mark>"))
        token.children = children


def _words(marks: Sequence[str]) -> re.Pattern | None:
    words = sorted({w for w in marks if w.strip()}, key=len, reverse=True)
    if not words:
        return None
    return re.compile(
        r"(?<!\w)(" + "|".join(re.escape(w) for w in words) + ")", re.IGNORECASE
    )


def _found(text: str, words: re.Pattern | None) -> list[Token]:
    if words is None:
        return [_text(text)]
    tokens = []
    last = 0
    for match in words.finditer(text):
        if match.start() > last:
            tokens.append(_text(text[last : match.start()]))
        tokens.append(_html(f'<mark class="hit">{escape(match.group(0))}</mark>'))
        last = match.end()
    if last < len(text):
        tokens.append(_text(text[last:]))
    return tokens


def _text(content: str) -> Token:
    token = Token("text", "", 0)
    token.content = content
    return token


def _html(content: str) -> Token:
    token = Token("html_inline", "", 0)
    token.content = content
    return token
