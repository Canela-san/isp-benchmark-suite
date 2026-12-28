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
from ispbench.i18n import N_, tr

MIN_RUNS = 5
PROVIDER_NAMES = {"cloudflare": "Cloudflare", "ndt7": "M-Lab", "ookla": "Ookla"}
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

RECENT_METRICS = ("dns_system_new_ms",)
"""Measured since 0.3.0: compared when both sides have it, instead of a row that says nothing."""

LAN_METRICS = ("lan_download_mbps", "lan_upload_mbps", "partner_ms", "partner_jitter_ms")
"""Compared only when both sides were measured against a partner computer."""

ABSOLUTE_THRESHOLDS = {
    "partner_ms": 1.0,
    "partner_jitter_ms": 1.0,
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
    "dns_system_new_ms": 20.0,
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
    Outcome.A_BETTER: N_("A é melhor"),
    Outcome.B_BETTER: N_("B é melhor"),
    Outcome.SAME: N_("Sem diferença relevante"),
    Outcome.INCONCLUSIVE: N_("Inconclusivo"),
    Outcome.FEW_DATA: N_("Poucos dados"),
    Outcome.NO_DATA: N_("Não medido"),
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
        return tr(LABELS.get(self.metric, (self.metric, ""))[0])

    @property
    def unit(self) -> str:
        return LABELS.get(self.metric, (self.metric, ""))[1]

    def sentence(self, name_a: str = "A", name_b: str = "B") -> str:
        a = textfmt.unit(self.median_a, self.unit)
        b = textfmt.unit(self.median_b, self.unit)
        if self.outcome is Outcome.NO_DATA:
            side = name_a if self.n_a == 0 else name_b
            return tr("{label}: não foi medido em {side}.").format(label=self.label, side=side)
        if self.outcome is Outcome.FEW_DATA:
            return tr(
                "{label}: poucos dados ({n_a} medições em {a}, {n_b} em {b}; são precisas "
                "{minimum} de cada)."
            ).format(
                label=self.label, n_a=self.n_a, a=name_a, n_b=self.n_b, b=name_b, minimum=MIN_RUNS
            )
        head = tr("{label}: {value_a} em {a} e {value_b} em {b}").format(
            label=self.label, value_a=a, a=name_a, value_b=b, b=name_b
        )
        if self.diff is None or self.ci_low is None or self.ci_high is None:
            return head + "."
        low, high = _signed(self.ci_low, self.unit), _signed(self.ci_high, self.unit)
        interval = tr("diferença {diff}, intervalo de 95% de {low} a {high}").format(
            diff=_signed(self.diff, self.unit), low=low, high=high
        )
        return f"{head} ({interval}): {self.verdict(name_a, name_b)}."

    def verdict(self, name_a: str = "A", name_b: str = "B") -> str:
        """``Cabo é melhor``, ``sem diferença relevante``..."""
        match self.outcome:
            case Outcome.A_BETTER:
                return tr("{name} é melhor").format(name=name_a)
            case Outcome.B_BETTER:
                return tr("{name} é melhor").format(name=name_b)
            case Outcome.SAME:
                return tr("sem diferença relevante")
            case Outcome.FEW_DATA:
                return tr("poucos dados")
            case Outcome.NO_DATA:
                return tr("não medido")
            case _:
                return tr("inconclusivo")


MINUS = "\N{MINUS SIGN}"


def _signed(value: float, unit: str) -> str:
    sign = "+" if value >= 0 else MINUS
    return sign + textfmt.unit(abs(value), unit)


def _resampled_medians(values: list[float], rng: random.Random) -> list[float]:
    """The medians of ``RESAMPLES`` resamples with replacement, without drawing the resamples.

    A resample of ``n`` values picks ``n`` uniform positions of the sorted list, and its median is
    the value at the middle one. The k-th smallest of ``n`` uniform numbers follows a
    Beta(k, n - k + 1), so one draw replaces ``n``: the same distribution, and a cost that does not
    grow with the number of runs. For an even ``n`` the median averages two neighbors; given the
    lower one, the next is the smallest of the ``n - k`` uniforms left above it.
    """
    ordered = sorted(values)
    n = len(ordered)
    k = (n + 1) // 2
    last = n - 1
    medians = []
    for _ in range(RESAMPLES):
        low = rng.betavariate(k, n - k + 1)
        value = ordered[min(last, int(low * n))]
        if n % 2 == 0:
            high = 1 - (1 - low) * rng.random() ** (1 / (n - k))
            value = (value + ordered[min(last, int(high * n))]) / 2
        medians.append(value)
    return medians


def _bootstrap(a: list[float], b: list[float], rng: random.Random) -> tuple[float, float]:
    medians_a, medians_b = _resampled_medians(a, rng), _resampled_medians(b, rng)
    diffs = sorted(y - x for x, y in zip(medians_a, medians_b, strict=True))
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
            return tr("Os dois cenários não têm nenhuma métrica medida em comum.")
        if all(m.outcome is Outcome.FEW_DATA for m in self.measured):
            return tr(
                "Poucos dados para comparar: são precisas pelo menos {minimum} medições de cada "
                "lado ({a} tem {n_a}, {b} tem {n_b})."
            ).format(minimum=MIN_RUNS, a=name_a, n_a=self.n_a, b=name_b, n_b=self.n_b)
        parts = []
        if b_wins:
            parts.append(tr("{name} é melhor em {what}").format(name=name_b, what=_join(b_wins)))
        if a_wins:
            parts.append(tr("{name} é melhor em {what}").format(name=name_a, what=_join(a_wins)))
        if not parts:
            same = [m for m in self.metrics if m.outcome is Outcome.SAME]
            if same:
                return tr(
                    "Sem diferença relevante entre os dois nas métricas com dados suficientes."
                )
            return tr("Nenhuma diferença clara: os dados ainda não permitem concluir.")
        return "; ".join(parts) + "."


def _lower(label: str) -> str:
    """``Jogos (São Paulo)`` becomes ``jogos (São Paulo)``; ``DNS do sistema`` stays."""
    if len(label) > 1 and label[1].islower():
        return label[0].lower() + label[1:]
    return label


def _join(items: list[str]) -> str:
    if len(items) == 1:
        return items[0]
    return ", ".join(items[:-1]) + tr(" e ") + items[-1]


def _any(runs: Sequence[RunMetrics], name: str) -> bool:
    return any(m.get(name) is not None for m in runs)


def compare(
    a_runs: Sequence[RunMetrics],
    b_runs: Sequence[RunMetrics],
    metrics: Sequence[str] = DEFAULT_METRICS,
    *,
    name_a: str = "A",
    name_b: str = "B",
) -> Comparison:
    both = [n for n in (*LAN_METRICS, *RECENT_METRICS) if _any(a_runs, n) and _any(b_runs, n)]
    lan = [n for n in both if n in LAN_METRICS]
    recent = [n for n in both if n in RECENT_METRICS and n not in metrics]
    metrics = (*lan, *(m for m in metrics if m not in lan), *recent)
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
            when = tr(
                "{pct_a} das medições de {a} foram de {period}, contra {pct_b} das de {b}"
            ).format(
                pct_a=textfmt.pct(100 * pct_a, 0),
                a=name_a,
                period=tr(PERIOD_LABELS[period_a]),
                pct_b=textfmt.pct(100 * other, 0),
                b=name_b,
            )
        else:
            when = tr(
                "{a} foi medido mais de {period_a} ({pct_a}) e {b} mais de {period_b} ({pct_b})"
            ).format(
                a=name_a,
                period_a=tr(PERIOD_LABELS[period_a]),
                pct_a=textfmt.pct(100 * pct_a, 0),
                b=name_b,
                period_b=tr(PERIOD_LABELS[period_b]),
                pct_b=textfmt.pct(100 * pct_b, 0),
            )
        warning = tr(
            "{when}: a hora do dia pode explicar parte da diferença. Compare também período "
            "por período."
        ).format(when=when)
        for period in Period:
            in_a = [m for m in a_runs if period_of(m.local_time) is period]
            in_b = [m for m in b_runs if period_of(m.local_time) is period]
            if in_a and in_b:
                by_period[period] = tuple(compare_metric(n, in_a, in_b) for n in metrics)
    versions_a = {m.method_version for m in a_runs}
    versions_b = {m.method_version for m in b_runs}
    different = []
    if len(versions_a | versions_b) > 1:
        different.append(
            tr(
                "Há medições feitas com formas de medir diferentes (versões {versions} da "
                "metodologia). As da ferramenta antiga (versão 0) usavam a média do ping e o "
                "speedtest-cli."
            ).format(versions=", ".join(str(v) for v in sorted(versions_a | versions_b)))
        )
    providers = {
        m.speed_provider for m in (*a_runs, *b_runs) if m.speed_provider and not m.approximate
    }
    if len(providers) > 1:
        different.append(
            tr(
                "A velocidade foi medida com testes diferentes ({names}), e cada um dá números "
                "próprios. Para comparar velocidades, use o mesmo teste nos dois lados."
            ).format(names=", ".join(sorted(PROVIDER_NAMES.get(p, p) for p in providers)))
        )
    return Comparison(
        metrics=results,
        n_a=len(a_runs),
        n_b=len(b_runs),
        period_warning=warning,
        method_warning=" ".join(different) or None,
        by_period=by_period,
    )
