"""What an ISP costs for what it delivers. The money is the person's own: nothing here knows one
currency from the other."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass

from ispbench.analysis.metrics import RunMetrics
from ispbench.analysis.periods import PEAK_HOURS
from ispbench.analysis.scoreboard import _middle

YEAR = 12


@dataclass(frozen=True, slots=True)
class Price:
    month: float
    setup: float = 0.0
    peak_mbps: float | None = None
    """What the download delivers when everyone is at home."""

    @property
    def first_year(self) -> float:
        return self.month * YEAR + self.setup

    @property
    def of_each_mbps(self) -> float | None:
        """A month of it, for each Mbps that arrives at the peak."""
        return None if not self.peak_mbps else self.month / self.peak_mbps


def peak_download(runs: Sequence[RunMetrics]) -> float | None:
    """The usual download at the peak; without a run at the peak, there is no answer."""
    values = [m.download_mbps for m in runs
              if m.download_mbps is not None and m.local_time.hour in PEAK_HOURS]  # fmt: skip
    return _middle(values) if values else None


def price(month: float | None, setup: float | None, runs: Sequence[RunMetrics]) -> Price | None:
    return None if month is None else Price(month, setup or 0.0, peak_download(runs))


@dataclass(frozen=True, slots=True)
class Change:
    """Going from one ISP to the other."""

    month: float
    """What changes in each bill: under zero, it gets cheaper."""
    first_year: float
    pays_off_in: int | None = None
    """Months until a cheaper bill pays the installation. ``None``: it never does, or there is
    nothing to pay off."""


def change(now: Price, then: Price) -> Change:
    month = then.month - now.month
    months = None
    if month < 0 and then.setup > 0:
        months = -int(-then.setup // -month)
    return Change(month, then.first_year - now.month * YEAR, months)


__all__ = ["Change", "Price", "change", "peak_download", "price"]
