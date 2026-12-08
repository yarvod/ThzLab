"""A model for `--simulate` and tests: a plausible answer at once, without a network."""

from __future__ import annotations

from collections.abc import Sequence

from thzlab_core.domain.digitized import (
    DigitizeContext,
    Digitization,
    Digitized,
    DoubtNote,
)

FIRST_PAGE = 41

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


class SimulatedDigitizer:
    model = "simulated"
    server = "simulated"

    def digitize(
        self, pages: Sequence[bytes], context: DigitizeContext
    ) -> Digitization:
        answer = Digitized(
            title="IV-кривые смесителя №4",
            date="2026-12-08",
            notebook_pages=list(range(FIRST_PAGE, FIRST_PAGE + len(pages))),
            tags=["sis", "iv"],
            devices=["sr830", "keithley-2400"],
            summary="Сняли IV смесителя №4 при 4.2 K; щель около 2.8 мВ.",
            markdown=_BODY,
            doubts=[DoubtNote(text="41", reason="последняя цифра смазана")],
        )
        return Digitization(
            answer=answer, model=self.model, server=self.server, seconds=0.0
        )

    def check(self) -> str:
        return "OK (simulated)"
