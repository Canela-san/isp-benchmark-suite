"""Whether the plan fits the home: what everyone does at the same time, against what arrives when
they do it (docs/metodologia.md, "O plano serve?")."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass

from ispbench.analysis.metrics import RunMetrics
from ispbench.analysis.periods import PEAK_HOURS
from ispbench.analysis.stats import percentile
from ispbench.analysis.verdicts import Level
from ispbench.i18n import N_

MOST = 20
"""Of each thing at the same time."""


@dataclass(frozen=True, slots=True)
class Need:
    key: str
    name: str
    icon: str
    down: float
    up: float
    source: str
    """Where the numbers come from."""


NEEDS = (
    Need("video_4k", N_("Filme ou série em 4K"), "monitor", 25, 0.5,
         N_("A Netflix pede 15 Mbps; com folga, 25.")),
    Need("video_hd", N_("Vídeo em Full HD"), "play", 5, 0.3, N_("A Netflix pede 5 Mbps.")),
    Need("call", N_("Chamada de vídeo"), "video", 3, 3.8,
         N_("O Zoom pede 3,0 Mbps para receber e 3,8 para enviar em grupo, em 1080p.")),
    Need("work", N_("Trabalho ou estudo"), "book-open", 10, 2,
         N_("Páginas, arquivos na nuvem e música, com folga.")),
    Need("phone", N_("Celular em redes sociais"), "smartphone", 5, 1,
         N_("Vídeos curtos em sequência.")),
    Need("game", N_("Jogo online"), "gamepad-2", 3, 1,
         N_("A partida gasta menos de 1 Mbps; o resto é folga. O que conta é a latência.")),
    Need("live", N_("Transmitir ao vivo"), "radio-tower", 1, 8,
         N_("A Twitch recomenda 6 Mbps em 1080p; com folga, 8.")),
    Need("camera", N_("Câmera na nuvem"), "eye", 0, 2, N_("Uma câmera em 1080p envia cerca de 2.")),
)  # fmt: skip
BY_KEY = {need.key: need for need in NEEDS}
USUAL = {"video_4k": 1, "work": 1, "phone": 2}
"""To start from, for who has not said anything."""
PLANS = (50, 100, 200, 300, 400, 500, 600, 700, 800, 1000, 2000)
"""What ISPs usually sell, in Mbps."""
SLACK = 1.3
"""A plan just as big as the use has no room for an update that starts by itself."""


@dataclass(frozen=True, slots=True)
class Fit:
    need_down: float
    need_up: float
    down: float | None
    """What the download reaches in 9 of 10 runs, at the hours that count."""
    up: float | None
    at_peak: bool
    runs: int
    smallest: int | None = None
    """The smallest plan that would do, if the ISP goes on delivering the same share of it."""

    @staticmethod
    def _room(there: float | None, need: float) -> float | None:
        return None if there is None else (float("inf") if need <= 0 else there / need)

    @property
    def room(self) -> float | None:
        """How many times the home would fit."""
        rooms = [r for r in (self._room(self.down, self.need_down),
                             self._room(self.up, self.need_up)) if r is not None]  # fmt: skip
        return min(rooms, default=None)

    @property
    def upload_is_short(self) -> bool:
        down, up = self._room(self.down, self.need_down), self._room(self.up, self.need_up)
        return up is not None and down is not None and up < down

    @property
    def level(self) -> Level | None:
        room = self.room
        if room is None:
            return None
        steps = ((2.0, Level.GREAT), (SLACK, Level.GOOD), (1.0, Level.FAIR))
        return next((level for least, level in steps if room >= least), Level.POOR)


def total(needs: Mapping[str, int]) -> tuple[float, float]:
    """Download and upload of everything at once."""
    asked = [(BY_KEY[key], count) for key, count in needs.items() if key in BY_KEY]
    return sum(n.down * c for n, c in asked), sum(n.up * c for n, c in asked)


def fit(
    needs: Mapping[str, int], runs: Sequence[RunMetrics], *, plan_down: float | None = None
) -> Fit:
    need_down, need_up = total(needs)
    busy = [m for m in runs if m.local_time.hour in PEAK_HOURS and m.download_mbps is not None]
    at_peak = len(busy) >= 3
    used = busy if at_peak else [m for m in runs if m.download_mbps is not None]
    downs = [m.download_mbps for m in used if m.download_mbps is not None]
    ups = [m.upload_mbps for m in used if m.upload_mbps is not None]
    down = percentile(downs, 10) if downs else None
    smallest = None
    if plan_down and down and need_down:
        share = min(1.0, down / plan_down)
        smallest = next((p for p in PLANS if p * share >= need_down * SLACK), None)
    return Fit(need_down, need_up, down, percentile(ups, 10) if ups else None, at_peak, len(used),
               smallest)  # fmt: skip


def hours_to_download(gigabytes: float, mbps: float | None) -> float | None:
    """Of a large game, for instance."""
    return None if not mbps else gigabytes * 8000 / mbps / 3600


__all__ = ["BY_KEY", "MOST", "NEEDS", "USUAL", "Fit", "Need", "fit", "hours_to_download", "total"]
