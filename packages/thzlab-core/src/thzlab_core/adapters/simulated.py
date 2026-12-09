"""A model for `--simulate` and tests: a plausible answer at once, without a network."""

from __future__ import annotations

import logging
from collections.abc import Sequence

import msgspec

from thzlab_core.adapters.prompting import shown, system_text, told
from thzlab_core.domain.digitized import (
    DigitizeContext,
    Digitization,
    Digitized,
    DigitizedEntry,
    DoubtNote,
)

log = logging.getLogger("thzlab_core.model")  # as the real model's adapter tells

_BODY = """\
## IV при 4.2 K

Смеситель №4, гетеродин выключен. Развёртка смещения от 0 до 3 мВ.

IV-кривая
| Vb, mV | I, uA |
|-------:|------:|
| 0,5    | 0,1   |
| 1,5    | 0,3   |
| 2,8    | ⟦?41⟧ |
| 3,0    | 55    |

Щель около 2.8 мВ, ток утечки мал.

## Схема

```mermaid
flowchart LR
  LO[Гетеродин] --> Mixer[Смеситель]
  RF[Сигнал] --> Mixer
  Mixer --> IF[ПЧ-усилитель]
```
"""


_LATER = """\
## Охлаждение

Залили гелий в 10:40, через час 4.2 K.
"""


class SimulatedDigitizer:
    """`dates`: how many entries (one per date) it finds on the pages; they share the
    photos in order, one after another, two of them a photo where one ends and the
    next begins."""

    model = "simulated"
    server = "simulated"

    def __init__(self, dates: int = 1):
        self._dates = dates

    def digitize(
        self, pages: Sequence[bytes], context: DigitizeContext
    ) -> Digitization:
        held = [_pages(day, self._dates, len(pages)) for day in range(self._dates)]
        first = DigitizedEntry(
            title="IV-кривые смесителя №4",
            date="2026-12-08",
            tags=["sis", "iv"],
            summary="Сняли IV смесителя №4 при 4.2 K; щель около 2.8 мВ.",
            markdown=_BODY,
            doubts=[DoubtNote(text="41", reason="последняя цифра смазана")],
            pages=held[0],
        )
        later = [
            DigitizedEntry(
                title="Охлаждение криостата",
                date=f"2026-12-{8 + day:02d}",
                tags=["cryo"],
                summary="Залили гелий, криостат остыл до 4.2 K.",
                markdown=_LATER,
                doubts=[],
                pages=held[day],
            )
            for day in range(1, self._dates)
        ]
        answer = Digitized(entries=[first, *later])
        raw = msgspec.json.encode(answer).decode()
        log.info(
            "simulated: %d page(s) → %d entries:\n%s", len(pages), self._dates, raw
        )
        return Digitization(
            answer=answer,
            model=self.model,
            server=self.server,
            seconds=0.0,
            prompt=shown(system_text(context), told(context, len(pages)), pages),
            raw=raw,
        )

    def check(self) -> str:
        return "OK (simulated)"


def _pages(entry: int, entries: int, photos: int) -> list[int]:
    """The photos (from 1) the entry of this place is on, the photos shared in order."""
    first = entry * photos // entries
    last = -(-(entry + 1) * photos // entries)  # rounded up
    return list(range(first + 1, max(last, first + 1) + 1))
