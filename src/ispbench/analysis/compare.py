"""Comparing two scenarios (docs/plano/03-metodologia.md, 3.12).

- **The unit is the day, not the run nor the packet.** Runs of the same day look alike: a day with
  the ISP in trouble is one bad day, whether it was measured 5 times or 48. Taking each run as
  independent makes the margin far too narrow, and two equal ISPs come out "different".
- For each metric: a side is worth the mean of its daily medians, so every day counts the same. The
  difference between the two has a 95% confidence interval by Welch's t, which is wider with few
  days. Checked by simulation: two equal ISPs are called different in 7% of the cases at most, with
  1, 5 or 48 runs a day (tests/unit/test_compare_precision.py).
- Whoever looks at many metrics finds one "different" by luck: the margin of each is wider the more
  metrics there are (the method of Holm), so the 5% is of the whole comparison.
- On the local network the unit is the run: the guided comparison alternates the sides within the
  hour, and the ISP is not in it.
- The verdict in words: "A é melhor" or "B é melhor" when the interval excludes zero and the
  difference passes a practical threshold; "Sem diferença relevante" when the whole interval is
  inside the threshold; "Inconclusivo" otherwise; "Poucos dados" with fewer than 5 days on a side.
- When A and B were measured at different times of day, the comparison warns and also compares
  period by period.
"""

from __future__ import annotations

import math
import statistics
from collections import defaultdict
from collections.abc import Hashable, Mapping, Sequence
from dataclasses import dataclass, field, replace
from datetime import datetime
from enum import StrEnum
from typing import Protocol

from ispbench import textfmt
from ispbench.analysis.metrics import HIGHER_IS_BETTER, LABELS, RunMetrics
from ispbench.analysis.periods import LABELS as PERIOD_LABELS
from ispbench.analysis.periods import Period, distance, dominant, period_of, shares
from ispbench.analysis.student import both_tails, t_point
from ispbench.calm import breathe
from ispbench.i18n import N_, tr, trn

ALPHA = 0.05
"""How often two equal sides may come out "different" by luck, over all the metrics compared."""
MIN_DAYS = 5
"""Days measured on each side before there is a conclusion; on the local network, runs."""
MOST_DAYS = 60
"""Past this, "measure for some more days" is no advice."""
PROVIDER_NAMES = {"cloudflare": "Cloudflare", "ndt7": "M-Lab", "ookla": "Ookla"}
PERIOD_GAP = 0.30
"""Distance between the time-of-day distributions above which the comparison warns."""

DEFAULT_METRICS = (
    "latency_ms",
    "download_mbps",
    "upload_mbps",
    "stability",
    "jitter_ms",
    "loss_pct",
    "bufferbloat_ms",
    "gateway_ms",
    "games_ms",
    "dns_system_ms",
)

RECENT_METRICS = ("dns_system_new_ms", "micro_per_min")
"""Newer than the others (0.3.0, 0.6.0): compared when both sides have it, instead of a row that
says nothing."""

LAN_METRICS = ("lan_download_mbps", "lan_upload_mbps", "partner_ms", "partner_jitter_ms")
"""Compared only when both sides were measured against a partner computer."""

ABSOLUTE_THRESHOLDS = {
    "partner_ms": 1.0,
    "partner_jitter_ms": 1.0,
    "latency_ms": 5.0,
    "latency_p95_ms": 10.0,
    "jitter_ms": 2.0,
    "stability": 5.0,
    "peaks_ms": 10.0,
    "loss_pct": 0.5,
    "bufferbloat_ms": 10.0,
    "micro_per_min": 1.0,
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
    "steadiness_pct": 10.0,
    "plan_down_pct": 10.0,
    "plan_up_pct": 10.0,
    "beyond_home_ms": 5.0,
    "within_isp_ms": 5.0,
    "beyond_isp_ms": 5.0,
    "ipv4_ms": 5.0,
    "ipv6_ms": 5.0,
    "loaded_download_ms": 10.0,
    "loaded_upload_ms": 10.0,
    "max_loss_burst": 3.0,
    "dns_system_new_loss_pct": 2.0,
    "dns_public_new_ms": 20.0,
    "call_mos": 0.2,
    "signal_dbm": 5.0,
    "wifi_use_pct": 10.0,
    "wifi_noise_dbm": 5.0,
    "wifi_busy_pct": 10.0,
    "wifi_retry_pct": 3.0,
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
    """Runs that measured it."""
    days_a: int
    days_b: int
    """Days they are spread over; on the local network, the runs again."""
    value_a: float | None
    value_b: float | None
    """The mean of the daily medians."""
    diff: float | None = None
    """``value_b - value_a``."""
    ci_low: float | None = None
    ci_high: float | None = None
    threshold: float | None = None
    outcome: Outcome = Outcome.NO_DATA
    days_needed: int | None = None
    """When inconclusive: how many days of each side should settle it, from how much they vary."""

    @property
    def label(self) -> str:
        if self.metric in LABELS:
            return tr(LABELS[self.metric][0])
        return self.metric.partition(":")[2] or self.metric

    @property
    def unit(self) -> str:
        return LABELS[self.metric][1] if self.metric in LABELS else "ms"

    def sentence(self, name_a: str = "A", name_b: str = "B") -> str:
        a = textfmt.unit(self.value_a, self.unit)
        b = textfmt.unit(self.value_b, self.unit)
        if self.outcome is Outcome.NO_DATA:
            side = name_a if self.n_a == 0 else name_b
            return tr("{label}: não foi medido em {side}.").format(label=self.label, side=side)
        if self.outcome is Outcome.FEW_DATA:
            text = (
                tr(
                    "{label}: poucos dados ({n_a} medições em {a}, {n_b} em {b}; são precisas "
                    "{minimum} de cada)."
                )
                if self.metric in LAN_METRICS
                else tr(
                    "{label}: poucos dados (medições em {n_a} dias em {a} e em {n_b} em {b}; são "
                    "precisos {minimum} dias de cada)."
                )
            )
            return text.format(
                label=self.label,
                n_a=self.days_a,
                a=name_a,
                n_b=self.days_b,
                b=name_b,
                minimum=MIN_DAYS,
            )
        head = tr("{label}: {value_a} em {a} e {value_b} em {b}").format(
            label=self.label, value_a=a, a=name_a, value_b=b, b=name_b
        )
        if self.diff is None or self.ci_low is None or self.ci_high is None:
            return head + "."
        low, high = signed(self.ci_low, self.unit), signed(self.ci_high, self.unit)
        interval = tr("diferença {diff}, intervalo de 95% de {low} a {high}").format(
            diff=signed(self.diff, self.unit), low=low, high=high
        )
        sentence = f"{head} ({interval}): {self.verdict(name_a, name_b)}."
        return f"{sentence} {more}" if (more := self.what_is_missing()) else sentence

    def what_is_missing(self) -> str:
        """How much more to measure, when the days so far do not settle it."""
        if self.outcome is not Outcome.INCONCLUSIVE:
            return ""
        if self.days_needed is None:
            return tr("Os dois são parecidos demais para separar com mais alguns dias.")
        if self.metric in LAN_METRICS:
            return tr("Com cerca de {n} rodadas de cada lado deve dar para concluir.").format(
                n=self.days_needed
            )
        return tr("Com cerca de {n} dias medidos de cada lado deve dar para concluir.").format(
            n=self.days_needed
        )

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


def signed(value: float, unit: str) -> str:
    sign = "+" if value >= 0 else MINUS
    return sign + textfmt.unit(abs(value), unit)


@dataclass(frozen=True, slots=True)
class Sample:
    """What one side says about a metric: one number for each day."""

    runs: int
    days: tuple[float, ...]

    @property
    def value(self) -> float | None:
        return statistics.fmean(self.days) if self.days else None

    @property
    def spread(self) -> float:
        """The variance between days."""
        return statistics.variance(self.days) if len(self.days) > 1 else 0.0


Points = Sequence[tuple[Hashable, float]]
"""``(day, value)`` of each run; on the local network, ``(run, value)``."""


class Group(Protocol):
    """One side of a comparison: some runs, however they are kept."""

    @property
    def times(self) -> Sequence[datetime]: ...
    @property
    def versions(self) -> set[int]: ...
    @property
    def providers(self) -> set[str]: ...
    def points(self, metric: str) -> Points: ...
    def during(self, period: Period) -> Group: ...


class Runs:
    """A side made of a list of runs."""

    def __init__(self, runs: Sequence[RunMetrics]) -> None:
        self.runs = runs

    @property
    def times(self) -> Sequence[datetime]:
        return [m.local_time for m in self.runs]

    @property
    def versions(self) -> set[int]:
        return {m.method_version for m in self.runs}

    @property
    def providers(self) -> set[str]:
        return {m.speed_provider for m in self.runs if m.speed_provider and not m.approximate}

    def points(self, metric: str) -> Points:
        alone = metric in LAN_METRICS
        return [
            (m.run_id if alone else m.local_time.date(), value)
            for m in self.runs
            if (value := m.get(metric)) is not None
        ]

    def during(self, period: Period) -> Runs:
        return Runs([m for m in self.runs if period_of(m.local_time) is period])


RARE = frozenset({"stability", "loss_pct", "max_loss_burst", "micro_per_min", "outage_s"})
"""What is fine most of the time: the median of a day would hide the run that went wrong."""


def sample(points: Points, metric: str = "") -> Sample:
    """One number for each day: the median of its runs, or the mean of what only goes wrong now
    and then (``RARE``)."""
    breathe()
    by_day: dict[Hashable, list[float]] = defaultdict(list)
    for day, value in points:
        by_day[day].append(value)
    middle = statistics.fmean if metric in RARE else statistics.median
    return Sample(len(points), tuple(middle(values) for values in by_day.values()))


def threshold_of(metric: str, value: float) -> float:
    """The smallest difference from ``value`` that people notice."""
    if metric.startswith("service:"):
        return 5.0
    return ABSOLUTE_THRESHOLDS.get(metric, RELATIVE_THRESHOLD * abs(value))


def _error(a: Sample, b: Sample) -> tuple[float, float]:
    """The standard error of the difference and its degrees of freedom (Welch: the sides may vary
    differently)."""
    part_a, part_b = a.spread / len(a.days), b.spread / len(b.days)
    if part_a + part_b == 0:
        return 0.0, 1.0
    freedom = (part_a + part_b) ** 2 / (
        part_a**2 / (len(a.days) - 1) + part_b**2 / (len(b.days) - 1)
    )
    return math.sqrt(part_a + part_b), freedom


def _chance(a: Sample, b: Sample) -> float:
    """How often two equal sides would come out at least this far apart."""
    breathe()
    if min(len(a.days), len(b.days)) < MIN_DAYS:
        return 1.0
    error, freedom = _error(a, b)
    diff = abs((b.value or 0.0) - (a.value or 0.0))
    if error == 0:
        return 0.0 if diff else 1.0
    return both_tails(diff / error, freedom)


def _shares(chances: Mapping[Hashable, float]) -> dict[Hashable, float]:
    """The part of the 5% each question gets, by the method of Holm: whoever asks twenty questions
    finds one "different" by luck. The clearest difference has to pass a twentieth of it, the next a
    nineteenth, and from the first that does not pass on, all get the same."""
    found: dict[Hashable, float] = {}
    left, share, stopped = len(chances), ALPHA, False
    for key, chance in sorted(chances.items(), key=lambda pair: (pair[1], str(pair[0]))):
        if not stopped:
            share = ALPHA / left
            stopped = chance >= share
            left -= 1
        found[key] = share
    return found


def _days_needed(a: Sample, b: Sample, diff: float, threshold: float, alpha: float) -> int | None:
    """Days of each side for the interval to leave zero out or to fit inside the threshold, if
    they keep varying like the ones so far. ``None``: too many to be worth saying."""
    target = abs(diff) if abs(diff) >= threshold else threshold - abs(diff)
    spread = a.spread + b.spread
    for days in range(min(len(a.days), len(b.days)) + 1, MOST_DAYS + 1):
        if t_point(2 * days - 2, alpha) * math.sqrt(spread / days) < target:
            return days
    return None


def compare_metric(
    metric: str, a_runs: Sequence[RunMetrics], b_runs: Sequence[RunMetrics]
) -> MetricComparison:
    """One metric alone, with the whole 5% for it."""
    return judge(
        metric,
        sample(Runs(a_runs).points(metric), metric),
        sample(Runs(b_runs).points(metric), metric),
    )


def judge(metric: str, a: Sample, b: Sample, alpha: float = ALPHA) -> MetricComparison:
    breathe()
    value_a, value_b = a.value, b.value
    found = MetricComparison(
        metric, a.runs, b.runs, len(a.days), len(b.days), _rounded(value_a), _rounded(value_b)
    )
    if value_a is None or value_b is None:
        return found
    diff = value_b - value_a
    threshold = threshold_of(metric, value_a)
    if min(len(a.days), len(b.days)) < MIN_DAYS:
        return replace(
            found, diff=_rounded(diff), threshold=_rounded(threshold), outcome=Outcome.FEW_DATA
        )
    error, freedom = _error(a, b)
    margin = t_point(freedom, alpha) * error if error else 0.0
    low, high = diff - margin, diff + margin
    needed = None
    if -threshold < low and high < threshold:
        outcome = Outcome.SAME
    elif (low > 0 or high < 0) and abs(diff) >= threshold:
        b_ahead = diff > 0 if metric in HIGHER_IS_BETTER else diff < 0
        outcome = Outcome.B_BETTER if b_ahead else Outcome.A_BETTER
    else:
        outcome = Outcome.INCONCLUSIVE
        needed = _days_needed(a, b, diff, threshold, alpha)
    return replace(
        found,
        diff=_rounded(diff),
        ci_low=_rounded(low),
        ci_high=_rounded(high),
        threshold=_rounded(threshold),
        outcome=outcome,
        days_needed=needed,
    )


def judge_all(
    pairs: Mapping[Hashable, tuple[str, Sample, Sample]],
) -> dict[Hashable, MetricComparison]:
    """Several questions at once, ``key: (metric, a, b)``, each with a wider margin for being one of
    many. A metric measured on only one side is no question."""
    asked = {
        key: _chance(a, b) for key, (_, a, b) in pairs.items() if min(len(a.days), len(b.days))
    }
    shares = _shares(asked)
    return {key: judge(m, a, b, shares.get(key, ALPHA)) for key, (m, a, b) in pairs.items()}


def _rounded(value: float | None) -> float | None:
    return None if value is None else round(value, 3)


@dataclass(frozen=True, slots=True)
class Comparison:
    metrics: tuple[MetricComparison, ...]
    n_a: int
    n_b: int
    days_a: int = 0
    days_b: int = 0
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
        a_wins = [lowered(m.label) for m in self.metrics if m.outcome is Outcome.A_BETTER]
        b_wins = [lowered(m.label) for m in self.metrics if m.outcome is Outcome.B_BETTER]
        if not self.measured:
            return tr("Os dois cenários não têm nenhuma métrica medida em comum.")
        if all(m.outcome is Outcome.FEW_DATA for m in self.measured):
            if all(m.metric in LAN_METRICS for m in self.measured):
                return tr(
                    "Poucos dados para comparar: são precisas pelo menos {minimum} medições de "
                    "cada lado ({a} tem {n_a}, {b} tem {n_b})."
                ).format(minimum=MIN_DAYS, a=name_a, n_a=self.n_a, b=name_b, n_b=self.n_b)
            return tr(
                "Ainda é cedo para concluir: são precisos pelo menos {minimum} dias com medições "
                "de cada lado ({a} tem {days_a}, {b} tem {days_b})."
            ).format(
                minimum=MIN_DAYS,
                a=name_a,
                days_a=trn("{n} dia", "{n} dias", self.days_a).format(n=self.days_a),
                b=name_b,
                days_b=trn("{n} dia", "{n} dias", self.days_b).format(n=self.days_b),
            )
        parts = []
        if b_wins:
            parts.append(tr("{name} é melhor em {what}").format(name=name_b, what=listed(b_wins)))
        if a_wins:
            parts.append(tr("{name} é melhor em {what}").format(name=name_a, what=listed(a_wins)))
        if not parts:
            same = [m for m in self.metrics if m.outcome is Outcome.SAME]
            if same:
                return tr(
                    "Sem diferença relevante entre os dois nas métricas com dados suficientes."
                )
            return tr("Nenhuma diferença clara: os dados ainda não permitem concluir.")
        return "; ".join(parts) + "."


def lowered(label: str) -> str:
    """``Jogos (São Paulo)`` becomes ``jogos (São Paulo)``; ``DNS do sistema`` stays."""
    if len(label) > 1 and label[1].islower():
        return label[0].lower() + label[1:]
    return label


def listed(items: list[str]) -> str:
    if len(items) == 1:
        return items[0]
    return ", ".join(items[:-1]) + tr(" e ") + items[-1]


def asked(a: Group, b: Group, metrics: Sequence[str]) -> tuple[str, ...]:
    """The metrics to compare: the ones given, and those of the local network and the newer ones
    when both sides have them."""
    both = [n for n in (*LAN_METRICS, *RECENT_METRICS) if a.points(n) and b.points(n)]
    lan = [n for n in both if n in LAN_METRICS]
    recent = [n for n in both if n in RECENT_METRICS and n not in metrics]
    return (*lan, *(m for m in metrics if m not in lan), *recent)


def compare(
    a_runs: Sequence[RunMetrics] | Group,
    b_runs: Sequence[RunMetrics] | Group,
    metrics: Sequence[str] = DEFAULT_METRICS,
    *,
    name_a: str = "A",
    name_b: str = "B",
) -> Comparison:
    a: Group = Runs(a_runs) if isinstance(a_runs, Sequence) else a_runs
    b: Group = Runs(b_runs) if isinstance(b_runs, Sequence) else b_runs
    names = asked(a, b, metrics)

    def results(first: Group, second: Group) -> tuple[MetricComparison, ...]:
        pairs: dict[Hashable, tuple[str, Sample, Sample]] = {
            n: (n, sample(first.points(n), n), sample(second.points(n), n)) for n in names
        }
        return tuple(judge_all(pairs).values())

    warning = when_warning(a, b, name_a, name_b)
    by_period: dict[Period, tuple[MetricComparison, ...]] = {}
    if warning is not None:
        for period in Period:
            in_a, in_b = a.during(period), b.during(period)
            if in_a.times and in_b.times:
                by_period[period] = results(in_a, in_b)
    return Comparison(
        metrics=results(a, b),
        n_a=len(a.times),
        n_b=len(b.times),
        days_a=len({t.date() for t in a.times}),
        days_b=len({t.date() for t in b.times}),
        period_warning=warning,
        method_warning=method_warning([a, b]),
        by_period=by_period,
    )


def when_warning(a: Group, b: Group, name_a: str, name_b: str) -> str | None:
    """Whether they were measured at different times of the day."""
    share_a, share_b = shares(a.times), shares(b.times)
    if not a.times or not b.times or distance(share_a, share_b) <= PERIOD_GAP:
        return None
    period_a, pct_a = dominant(share_a)
    period_b, pct_b = dominant(share_b)
    if period_a is period_b:
        when = tr(
            "{pct_a} das medições de {a} foram de {period}, contra {pct_b} das de {b}"
        ).format(
            pct_a=textfmt.pct(100 * pct_a, 0),
            a=name_a,
            period=tr(PERIOD_LABELS[period_a]),
            pct_b=textfmt.pct(100 * share_b[period_a], 0),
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
    return tr(
        "{when}: a hora do dia pode explicar parte da diferença. Compare também período por "
        "período."
    ).format(when=when)


def method_warning(groups: Sequence[Group]) -> str | None:
    """Whether they were measured in different ways."""
    versions = {v for g in groups for v in g.versions}
    providers = {p for g in groups for p in g.providers}
    different = []
    if len(versions) > 1:
        different.append(
            tr(
                "Há medições feitas com formas de medir diferentes (versões {versions} da "
                "metodologia). As da ferramenta antiga (versão 0) usavam a média do ping e o "
                "speedtest-cli."
            ).format(versions=", ".join(str(v) for v in sorted(versions)))
        )
    if len(providers) > 1:
        different.append(
            tr(
                "A velocidade foi medida com testes diferentes ({names}), e cada um dá números "
                "próprios. Para comparar velocidades, use o mesmo teste nos dois lados."
            ).format(names=", ".join(sorted(PROVIDER_NAMES.get(p, p) for p in providers)))
        )
    return " ".join(different) or None
