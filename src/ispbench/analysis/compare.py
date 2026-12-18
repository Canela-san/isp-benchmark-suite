"""Comparing two scenarios (docs/plano/03-metodologia.md, 3.12).

- **The unit is the run, not the packet.** Probes of one run are not independent; treating 1,800
  pings as 1,800 observations gives a false sense of certainty.
- For each metric: the difference between the medians of the runs of B and of A, with a 95%
  confidence interval by bootstrap (resampling the runs; seeded, so the same data gives the same
  interval).
- The verdict in words: "A é melhor" or "B é melhor" when the interval excludes zero and the
  difference passes a practical threshold; "Sem diferença relevante" when the whole interval is
  inside the threshold; "Inconclusivo" otherwise; "Poucos dados" with fewer than 5 runs on a side.
- When A and B were measured at different times of day, the comparison warns and also compares
  period by period.
"""

from __future__ import annotations

import random
import statistics
from collections.abc import Sequence
from dataclasses import dataclass, field
from enum import StrEnum

from ispbench import textfmt
from ispbench.analysis.metrics import HIGHER_IS_BETTER, LABELS, RunMetrics
from ispbench.analysis.periods import LABELS as PERIOD_LABELS
from ispbench.analysis.periods import Period, distance, dominant, period_of, shares

MIN_RUNS = 5
RESAMPLES = 2000
SEED = 20261218
PERIOD_GAP = 0.30
"""Distance between the time-of-day distributions above which the comparison warns."""

DEFAULT_METRICS = (
    "download_mbps",
    "upload_mbps",
    "latency_ms",
    "jitter_ms",
    "loss_pct",
    "bufferbloat_ms",
    "gateway_ms",
    "games_ms",
    "dns_system_ms",
)

ABSOLUTE_THRESHOLDS = {
    "latency_ms": 5.0,
    "latency_p95_ms": 10.0,
    "jitter_ms": 2.0,
    "loss_pct": 0.5,
    "bufferbloat_ms": 10.0,
    "gateway_ms": 2.0,
    "isp_edge_ms": 5.0,
    "games_ms": 5.0,
    "games_p95_ms": 10.0,
    "dns_system_ms": 5.0,
    "dns_public_ms": 5.0,
    "web_ms": 20.0,
    "international_ms": 10.0,
    "outage_s": 5.0,
}
RELATIVE_THRESHOLD = 0.10
"""Speeds: a difference under 10% of A's median is not worth noticing."""


class Outcome(StrEnum):
    A_BETTER = "a_better"
    B_BETTER = "b_better"
    SAME = "same"
    INCONCLUSIVE = "inconclusive"
    FEW_DATA = "few_data"
    NO_DATA = "no_data"
    """One of the sides never measured this metric (the old tool had no jitter, for one)."""


OUTCOME_LABELS = {
    Outcome.A_BETTER: "A é melhor",
    Outcome.B_BETTER: "B é melhor",
    Outcome.SAME: "Sem diferença relevante",
    Outcome.INCONCLUSIVE: "Inconclusivo",
    Outcome.FEW_DATA: "Poucos dados",
    Outcome.NO_DATA: "Não medido",
}


@dataclass(frozen=True, slots=True)
class MetricComparison:
    metric: str
    n_a: int
    n_b: int
    median_a: float | None
    median_b: float | None
    diff: float | None
    """``median_b - median_a``."""
    ci_low: float | None
    ci_high: float | None
    threshold: float | None
    outcome: Outcome

    @property
    def label(self) -> str:
        return LABELS.get(self.metric, (self.metric, ""))[0]

    @property
    def unit(self) -> str:
        return LABELS.get(self.metric, (self.metric, ""))[1]

    def sentence(self, name_a: str = "A", name_b: str = "B") -> str:
        a = textfmt.unit(self.median_a, self.unit)
        b = textfmt.unit(self.median_b, self.unit)
        if self.outcome is Outcome.NO_DATA:
            side = name_a if self.n_a == 0 else name_b
            return f"{self.label}: não foi medido em {side}."
        if self.outcome is Outcome.FEW_DATA:
            return (
                f"{self.label}: poucos dados ({self.n_a} medições em {name_a}, {self.n_b} em "
                f"{name_b}; são precisas {MIN_RUNS} de cada)."
            )
        head = f"{self.label}: {a} em {name_a} e {b} em {name_b}"
        if self.diff is None or self.ci_low is None or self.ci_high is None:
            return head + "."
        low, high = _signed(self.ci_low, self.unit), _signed(self.ci_high, self.unit)
        interval = f"diferença {_signed(self.diff, self.unit)}, intervalo de 95% de {low} a {high}"
        match self.outcome:
            case Outcome.A_BETTER:
                verdict = f"{name_a} é melhor"
            case Outcome.B_BETTER:
                verdict = f"{name_b} é melhor"
            case Outcome.SAME:
                verdict = "sem diferença relevante"
            case _:
                verdict = "inconclusivo"
        return f"{head} ({interval}): {verdict}."


MINUS = "\N{MINUS SIGN}"


def _signed(value: float, unit: str) -> str:
    sign = "+" if value >= 0 else MINUS
    return sign + textfmt.unit(abs(value), unit)


def _bootstrap(a: list[float], b: list[float], rng: random.Random) -> tuple[float, float]:
    diffs = []
    choices = rng.choices
    for _ in range(RESAMPLES):
        diffs.append(
            statistics.median(choices(b, k=len(b))) - statistics.median(choices(a, k=len(a)))
        )
    diffs.sort()
    low = diffs[int(0.025 * (RESAMPLES - 1))]
    high = diffs[int(0.975 * (RESAMPLES - 1))]
    return low, high


def compare_metric(
    metric: str, a_runs: Sequence[RunMetrics], b_runs: Sequence[RunMetrics]
) -> MetricComparison:
    a = [v for m in a_runs if (v := m.get(metric)) is not None]
    b = [v for m in b_runs if (v := m.get(metric)) is not None]
    median_a = statistics.median(a) if a else None
    median_b = statistics.median(b) if b else None
    if not a or not b:
        return MetricComparison(
            metric, len(a), len(b), median_a, median_b, None, None, None, None, Outcome.NO_DATA
        )
    if len(a) < MIN_RUNS or len(b) < MIN_RUNS or median_a is None or median_b is None:
        return MetricComparison(
            metric, len(a), len(b), median_a, median_b,
            None if median_a is None or median_b is None else median_b - median_a,
            None, None, None, Outcome.FEW_DATA,
        )  # fmt: skip
    rng = random.Random(f"{SEED}|{metric}")  # noqa: S311 - statistics, not secrets
    low, high = _bootstrap(a, b, rng)
    diff = median_b - median_a
    threshold = ABSOLUTE_THRESHOLDS.get(metric, RELATIVE_THRESHOLD * abs(median_a))
    higher_better = metric in HIGHER_IS_BETTER
    if -threshold < low and high < threshold:
        outcome = Outcome.SAME
    elif (low > 0 or high < 0) and abs(diff) >= threshold:
        b_ahead = diff > 0 if higher_better else diff < 0
        outcome = Outcome.B_BETTER if b_ahead else Outcome.A_BETTER
    else:
        outcome = Outcome.INCONCLUSIVE
    return MetricComparison(
        metric, len(a), len(b), round(median_a, 3), round(median_b, 3), round(diff, 3),
        round(low, 3), round(high, 3), round(threshold, 3), outcome,
    )  # fmt: skip


@dataclass(frozen=True, slots=True)
class Comparison:
    metrics: tuple[MetricComparison, ...]
    n_a: int
    n_b: int
    period_warning: str | None = None
    method_warning: str | None = None
    by_period: dict[Period, tuple[MetricComparison, ...]] = field(default_factory=dict)

    @property
    def measured(self) -> tuple[MetricComparison, ...]:
        """The metrics both sides measured."""
        return tuple(m for m in self.metrics if m.outcome is not Outcome.NO_DATA)

    @property
    def not_measured(self) -> tuple[MetricComparison, ...]:
        return tuple(m for m in self.metrics if m.outcome is Outcome.NO_DATA)

    def summary(self, name_a: str = "A", name_b: str = "B") -> str:
        """The overall picture in one sentence."""
        a_wins = [_lower(m.label) for m in self.metrics if m.outcome is Outcome.A_BETTER]
        b_wins = [_lower(m.label) for m in self.metrics if m.outcome is Outcome.B_BETTER]
        if not self.measured:
            return "Os dois cenários não têm nenhuma métrica medida em comum."
        if all(m.outcome is Outcome.FEW_DATA for m in self.measured):
            return (
                f"Poucos dados para comparar: são precisas pelo menos {MIN_RUNS} medições de "
                f"cada cenário ({name_a} tem {self.n_a}, {name_b} tem {self.n_b})."
            )
        parts = []
        if b_wins:
            parts.append(f"{name_b} é melhor em {_join(b_wins)}")
        if a_wins:
            parts.append(f"{name_a} é melhor em {_join(a_wins)}")
        if not parts:
            same = [m for m in self.metrics if m.outcome is Outcome.SAME]
            if same:
                return "Sem diferença relevante entre os dois nas métricas com dados suficientes."
            return "Nenhuma diferença clara: os dados ainda não permitem concluir."
        return "; ".join(parts) + "."


def _lower(label: str) -> str:
    """``Jogos (São Paulo)`` becomes ``jogos (São Paulo)``; ``DNS do sistema`` stays."""
    if len(label) > 1 and label[1].islower():
        return label[0].lower() + label[1:]
    return label


def _join(items: list[str]) -> str:
    if len(items) == 1:
        return items[0]
    return ", ".join(items[:-1]) + " e " + items[-1]


def compare(
    a_runs: Sequence[RunMetrics],
    b_runs: Sequence[RunMetrics],
    metrics: Sequence[str] = DEFAULT_METRICS,
    *,
    name_a: str = "A",
    name_b: str = "B",
) -> Comparison:
    results = tuple(compare_metric(name, a_runs, b_runs) for name in metrics)
    share_a = shares(m.local_time for m in a_runs)
    share_b = shares(m.local_time for m in b_runs)
    warning = None
    by_period: dict[Period, tuple[MetricComparison, ...]] = {}
    if a_runs and b_runs and distance(share_a, share_b) > PERIOD_GAP:
        period_a, pct_a = dominant(share_a)
        period_b, pct_b = dominant(share_b)
        if period_a is period_b:
            other = share_b[period_a]
            when = (
                f"{textfmt.pct(100 * pct_a, 0)} das medições de {name_a} foram de "
                f"{PERIOD_LABELS[period_a]}, contra {textfmt.pct(100 * other, 0)} das de {name_b}"
            )
        else:
            when = (
                f"{name_a} foi medido mais de {PERIOD_LABELS[period_a]} "
                f"({textfmt.pct(100 * pct_a, 0)}) e {name_b} mais de "
                f"{PERIOD_LABELS[period_b]} ({textfmt.pct(100 * pct_b, 0)})"
            )
        warning = (
            f"{when}: a hora do dia pode explicar parte da diferença. "
            "Compare também período por período."
        )
        for period in Period:
            in_a = [m for m in a_runs if period_of(m.local_time) is period]
            in_b = [m for m in b_runs if period_of(m.local_time) is period]
            if in_a and in_b:
                by_period[period] = tuple(compare_metric(n, in_a, in_b) for n in metrics)
    versions_a = {m.method_version for m in a_runs}
    versions_b = {m.method_version for m in b_runs}
    method_warning = None
    if versions_a | versions_b and len(versions_a | versions_b) > 1:
        method_warning = (
            "Há medições feitas com formas de medir diferentes (versões "
            f"{', '.join(str(v) for v in sorted(versions_a | versions_b))} da metodologia). "
            "As da ferramenta antiga (versão 0) usavam a média do ping e o speedtest-cli."
        )
    return Comparison(
        metrics=results,
        n_a=len(a_runs),
        n_b=len(b_runs),
        period_warning=warning,
        method_warning=method_warning,
        by_period=by_period,
    )
