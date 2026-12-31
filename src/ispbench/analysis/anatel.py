"""Anatel-style indicators for fixed broadband (docs/plano/03-metodologia.md, 3.14).

The quality rules of 2011 (Resolution 574) asked that, in the busy period from 10h to 22h, the
instantaneous speed reached at least 40% of the contracted speed in 95% of the measurements, and
that the monthly average reached 80%. These two numbers are computed here over the person's own
runs, month by month.

**They are a yardstick, not the law of today**: Anatel's site marks that resolution as revoked by
Resolution 717/2019 (read on 2026-12-31), whose text has no percentage. Nor is this an official
measurement. It works as a record for talking to the ISP or filing a complaint.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass

from ispbench.analysis.metrics import RunMetrics
from ispbench.analysis.stats import mean
from ispbench.i18n import N_

INSTANT_SHARE = 0.40
INSTANT_TARGET = 0.95
AVERAGE_SHARE = 0.80
BUSY_HOURS = range(10, 22)
MIN_RUNS = 10

DISCLAIMERS = (
    N_("Não é uma medição oficial: a oficial é feita por entidade credenciada pela Anatel."),
    N_("As metas de 40% e 80% são da Resolução 574/2011, que a Anatel marca como revogada pela "
       "717/2019. Elas ficam aqui como referência conhecida, e não como regra em vigor."),
    N_("Serve como registro para conversar com a operadora ou abrir uma reclamação."),
)  # fmt: skip


@dataclass(frozen=True, slots=True)
class MonthIndicators:
    month: str
    """``2026-12``, in local time."""
    runs: int
    """Runs with a successful download between 10h and 22h."""
    instant_ok_share: float | None
    """Share of those runs with at least 40% of the plan."""
    average_mbps: float | None
    average_share: float | None
    instant_met: bool | None
    average_met: bool | None

    @property
    def enough_data(self) -> bool:
        return self.runs >= MIN_RUNS


def monthly(metrics: Sequence[RunMetrics], plan_down_mbps: float | None) -> list[MonthIndicators]:
    """One line per month; empty without a contracted speed in the scenario."""
    if not plan_down_mbps:
        return []
    months: dict[str, list[float]] = {}
    for m in metrics:
        if m.download_mbps is None or m.local_time.hour not in BUSY_HOURS:
            continue
        months.setdefault(m.local_time.strftime("%Y-%m"), []).append(m.download_mbps)
    found = []
    for month in sorted(months):
        speeds = months[month]
        ok_share = sum(s >= INSTANT_SHARE * plan_down_mbps for s in speeds) / len(speeds)
        average = mean(speeds)
        average_share = None if average is None else average / plan_down_mbps
        enough = len(speeds) >= MIN_RUNS
        found.append(
            MonthIndicators(
                month=month,
                runs=len(speeds),
                instant_ok_share=round(ok_share, 4),
                average_mbps=None if average is None else round(average, 2),
                average_share=None if average_share is None else round(average_share, 4),
                instant_met=(ok_share >= INSTANT_TARGET) if enough else None,
                average_met=(average_share >= AVERAGE_SHARE)
                if enough and average_share is not None
                else None,
            )
        )
    return found
