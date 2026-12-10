"""What every model that reads pages is told: the program's instructions with the
journal's own, the rules of this digitizing, and the answer's schema when the model is
not held to it otherwise. One place, so an API, Codex and the simulator tell the same.
"""

from __future__ import annotations

import json
from collections.abc import Sequence
from importlib import resources

from thzlab_core.domain.digitized import DigitizeContext, schema


def prompt() -> str:
    return (resources.files("thzlab_core") / "prompts" / "digitize.md").read_text(
        encoding="utf-8"
    )


def system_text(context: DigitizeContext) -> str:
    """The model's instructions: the program's, then the journal's own."""
    text = prompt()
    if context.instructions.strip():
        text += (
            "\nThe journal's own instructions:\n\n"
            + context.instructions.strip()
            + "\n"
        )
    return text


def told(context: DigitizeContext, pages: int) -> str:
    """What the model is told besides the photos."""
    lines = [
        f"The {pages} photo(s) are pages of the paper journal, numbered from 1 in the "
        "order photographed; a photo that is no page (the set-up, a device, a "
        "screen) goes in `photos` of the entry it belongs to. Split them into "
        "entries, one per date written, each with the photos it is on.",
        context.tags_rule(),
    ]
    if context.hint:
        lines.append("A hint from the person: " + context.hint)
    return "\n".join(lines)


def caption(number: int) -> str:
    """What goes before a photo: its number, as `pages` and `page_order` name it."""
    return f"Photo {number}:"


def schema_in_prompt() -> str:
    return (
        "\nAnswer with one JSON object only, matching this JSON schema:\n\n"
        + json.dumps(schema(), ensure_ascii=False)
        + "\n"
    )


def shown(system: str, user: str, pages: Sequence[bytes]) -> str:
    """What the model is told, to be read by a person: the photos by size."""
    photos = "\n".join(
        f"[photo {i}: JPEG, {len(page) // 1024} KB]" for i, page in enumerate(pages, 1)
    )
    return f"{system}\n---\n{user}\n{photos}\n"
