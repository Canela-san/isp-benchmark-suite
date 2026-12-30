"""How steady a connection is, in one number from 0 to 100 (docs/metodologia.md, "Estabilidade").

Speed says how much arrives; this says whether it can be counted on. Each run gets a score for each
thing that makes a connection feel unsteady: packets lost, jitter, peaks of latency, micro-cuts, a
download that comes and goes and, by the cable, a port that dropped its speed. Half of the score is
the average of them and half is the worst one: a single thing going wrong already spoils a call,
however good the others are.

The limits only turn numbers that were measured into a score when it is shown: changing one never
changes a measurement.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass
from itertools import pairwise

from ispbench.analysis.metrics import RunMetrics
from ispbench.analysis.verdicts import Level
from ispbench.domain import flags as run_flags
from ispbench.i18n import N_, tr

Scale = tuple[tuple[float, float], ...]
"""``(value, score)``, in order; between two of them, a straight line."""


@dataclass(frozen=True, slots=True)
class Item:
    key: str
    name: str
    unit: str
    help: str
    scale: Scale
    read: Callable[[RunMetrics], float | None]

    @property
    def title(self) -> str:
        return tr(self.name)

    def score(self, value: float) -> float:
        first, last = self.scale[0], self.scale[-1]
        if value <= first[0]:
            return first[1]
        for (x0, y0), (x1, y1) in pairwise(self.scale):
            if value <= x1:
                return y0 + (value - x0) / (x1 - x0) * (y1 - y0)
        return last[1]


PORT = "port"
_PORT_SCORE = {"slow": 40.0, "dropped": 0.0}
ITEMS = (
    Item(
        "loss_pct", N_("Perda"), "%", N_("Pacotes que não voltaram."),
        ((0, 100), (0.2, 90), (1, 60), (2.5, 30), (5, 0)), lambda m: m.loss_pct,
    ),
    Item(
        "jitter_ms", N_("Jitter"), "ms",
        N_("O quanto a latência varia de um instante para o outro."),
        ((1, 100), (5, 85), (10, 65), (20, 40), (30, 25), (50, 0)), lambda m: m.jitter_ms,
    ),
    Item(
        "peaks_ms", N_("Picos"), "ms",
        N_("Quanto a latência sobe nos piores momentos, além da normal."),
        ((3, 100), (10, 85), (20, 65), (40, 40), (60, 20), (100, 0)), lambda m: m.peaks_ms,
    ),
    Item(
        "micro_per_min", N_("Microcortes"), "",
        N_("Falhas de um décimo de segundo ou mais, por minuto."),
        ((0, 100), (0.5, 75), (1, 60), (3, 30), (6, 0)), lambda m: m.micro_per_min,
    ),
    Item(
        "steadiness_pct", N_("Constância"), "%",
        N_("Quanto a velocidade se mantém durante o teste: 100% é uma linha reta."),
        ((20, 0), (40, 30), (60, 60), (75, 80), (90, 100)), lambda m: m.steadiness_pct,
    ),
)  # fmt: skip
PORT_NAME = N_("Porta do cabo")
PORT_HELP = N_("Se o cabo manteve a velocidade de sempre, ou caiu de gigabit para 100 Mbps.")
WORDS = ((90.0, N_("Muito estável")), (75.0, N_("Estável")), (50.0, N_("Oscila")),
         (0.0, N_("Instável")))  # fmt: skip
UNSTEADY = 50.0
"""Under this, the run is one of the bad ones."""


@dataclass(frozen=True, slots=True)
class Stability:
    score: float
    items: Mapping[str, float]
    """The score of each thing that was measured, by its key."""

    @property
    def worst(self) -> str:
        return min(self.items, key=lambda k: self.items[k])


def port_state(m: RunMetrics) -> str | None:
    """``slow`` (under what it already did), ``dropped`` (during the run) or nothing to say."""
    if run_flags.PORT_SLOWED in m.flags:
        return "dropped"
    return "slow" if run_flags.PORT_BELOW in m.flags else None


def stability(m: RunMetrics) -> Stability | None:
    """``None`` when neither the loss nor the jitter was measured: the others alone say little."""
    if m.loss_pct is None and m.jitter_ms is None:
        return None
    found = {i.key: i.score(value) for i in ITEMS if (value := i.read(m)) is not None}
    if len(found) < 2:
        return None
    if (port := port_state(m)) is not None:
        found[PORT] = _PORT_SCORE[port]
    average, worst = sum(found.values()) / len(found), min(found.values())
    return Stability(round((average + worst) / 2, 1), found)


def word(score: float) -> str:
    return tr(next(name for least, name in WORDS if score >= least))


def level(score: float) -> Level:
    """For the mark beside the word: the same four steps."""
    steps = (Level.GREAT, Level.GOOD, Level.FAIR, Level.POOR)
    return next(step for step, (least, _) in zip(steps, WORDS, strict=True) if score >= least)


def name_of(key: str) -> str:
    return next((i.title for i in ITEMS if i.key == key), tr(PORT_NAME))


__all__ = [
    "ITEMS",
    "PORT",
    "PORT_HELP",
    "PORT_NAME",
    "UNSTEADY",
    "Item",
    "Stability",
    "level",
    "name_of",
    "port_state",
    "stability",
    "word",
]
