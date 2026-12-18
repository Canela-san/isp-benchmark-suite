"""Verdicts by use: browsing, 4K video, calls, games, remote work (docs/plano/03-metodologia.md,
3.13, and 11-expansao.md, 11.5 and 11.6).

Each verdict says which criterion decided it ("Regular para jogos: perda de 2,1% à noite"). The
limits live in ``data/thresholds.toml``, each use with its source, and are applied when showing,
so changing them never changes stored data.
"""

from __future__ import annotations

import tomllib
from collections.abc import Sequence
from dataclasses import dataclass
from enum import IntEnum
from functools import cache
from importlib import resources
from typing import Any

from ispbench import textfmt
from ispbench.analysis.emodel import call_mos
from ispbench.analysis.metrics import RunMetrics
from ispbench.analysis.periods import LABELS as PERIOD_LABELS
from ispbench.analysis.periods import Period, period_of
from ispbench.analysis.stats import mean, median, percentile

MIN_RUNS = 10
"""Fewer runs than this and the verdict carries "poucos dados" (3.11)."""
MIN_RUNS_PER_PERIOD = 3


class Level(IntEnum):
    POOR = 0
    FAIR = 1
    GOOD = 2
    GREAT = 3

    @property
    def label(self) -> str:
        return ("Ruim", "Regular", "Bom", "Ótimo")[self.value]


NAT_SCORES = {"open": 3.0, "cone": 2.0, "symmetric": 1.0}
NAT_LABELS = {
    "open": "sem NAT",
    "cone": "NAT que facilita (cone)",
    "symmetric": "NAT estrito (simétrico)",
    "blocked": "STUN bloqueado",
    "unknown": "NAT não identificado",
}

METRIC_TEXT: dict[str, tuple[str, str]] = {
    "download_p10_mbps": ("download nos piores momentos", "Mbps"),
    "upload_p10_mbps": ("upload nos piores momentos", "Mbps"),
    "upload_p50_mbps": ("upload típico", "Mbps"),
    "latency_p95_ms": ("latência p95", "ms"),
    "jitter_ms": ("jitter", "ms"),
    "loss_pct": ("perda", "%"),
    "games_p95_ms": ("latência p95 até os servidores de jogos", "ms"),
    "games_jitter_ms": ("jitter até os servidores de jogos", "ms"),
    "games_loss_pct": ("perda até os servidores de jogos", "%"),
    "bufferbloat_ms": ("latência a mais com a rede ocupada", "ms"),
    "call_mos": ("nota de chamada", "nota"),
    "call_mos_upload": ("nota de chamada enquanto envia", "nota"),
    "nat_score": ("tipo de NAT", "nat"),
}


@dataclass(frozen=True, slots=True)
class Criterion:
    metric: str
    great: float
    good: float
    fair: float

    @property
    def higher_is_better(self) -> bool:
        return self.great > self.good

    def level(self, value: float) -> Level:
        if self.higher_is_better:
            if value >= self.great:
                return Level.GREAT
            if value >= self.good:
                return Level.GOOD
            return Level.FAIR if value >= self.fair else Level.POOR
        if value <= self.great:
            return Level.GREAT
        if value <= self.good:
            return Level.GOOD
        return Level.FAIR if value <= self.fair else Level.POOR


@dataclass(frozen=True, slots=True)
class Rule:
    id: str
    label: str
    criteria: tuple[Criterion, ...]
    source: str


@dataclass(frozen=True, slots=True)
class Thresholds:
    version: int
    uses: tuple[Rule, ...]
    games: tuple[Rule, ...]
    calls: tuple[Rule, ...]


def _rules(items: list[dict[str, Any]]) -> tuple[Rule, ...]:
    rules = []
    for item in items:
        criteria = tuple(
            Criterion(
                metric=str(c["metric"]),
                great=float(c["great"]),
                good=float(c["good"]),
                fair=float(c["fair"]),
            )
            for c in item["criteria"]
        )
        for criterion in criteria:
            if criterion.metric not in METRIC_TEXT:
                raise ValueError(f"unknown metric in thresholds: {criterion.metric}")
        rules.append(Rule(str(item["id"]), str(item["label"]), criteria, str(item["source"])))
    return tuple(rules)


def parse_thresholds(text: str) -> Thresholds:
    data = tomllib.loads(text)
    return Thresholds(
        version=int(data["version"]),
        uses=_rules(data.get("use", [])),
        games=_rules(data.get("game", [])),
        calls=_rules(data.get("call", [])),
    )


@cache
def builtin_thresholds() -> Thresholds:
    text = resources.files("ispbench.data").joinpath("thresholds.toml").read_text("utf-8")
    return parse_thresholds(text)


# --- aggregates over a set of runs ----------------------------------------------------------------


def _values(metrics: Sequence[RunMetrics], name: str) -> list[float]:
    return [v for m in metrics if (v := m.get(name)) is not None]


def aggregates(
    metrics: Sequence[RunMetrics], nat_type: str | None = None
) -> dict[str, float | None]:
    downloads = _values(metrics, "download_mbps")
    uploads = _values(metrics, "upload_mbps")
    latency = median(_values(metrics, "latency_ms"))
    jitter = median(_values(metrics, "jitter_ms"))
    loss = mean(_values(metrics, "loss_pct"))
    loaded_up = median(_values(metrics, "loaded_upload_ms"))
    return {
        "download_p10_mbps": percentile(downloads, 10),
        "upload_p10_mbps": percentile(uploads, 10),
        "upload_p50_mbps": percentile(uploads, 50),
        "latency_p95_ms": median(_values(metrics, "latency_p95_ms")),
        "jitter_ms": jitter,
        "loss_pct": loss,
        "games_p95_ms": median(_values(metrics, "games_p95_ms")),
        "games_jitter_ms": median(_values(metrics, "games_jitter_ms")),
        "games_loss_pct": mean(_values(metrics, "games_loss_pct")),
        "bufferbloat_ms": median(_values(metrics, "bufferbloat_ms")),
        "call_mos": call_mos(latency, jitter, loss),
        "call_mos_upload": call_mos(loaded_up, jitter, loss),
        "nat_score": NAT_SCORES.get(nat_type or ""),
    }


def describe_value(metric: str, value: float) -> str:
    label, unit = METRIC_TEXT[metric]
    if unit == "nat":
        name = next((k for k, v in NAT_SCORES.items() if v == value), "unknown")
        return NAT_LABELS[name]
    if unit == "nota":
        return f"{label} {textfmt.number(value, 1)}"
    return f"{label} de {textfmt.unit(value, unit)}"


@dataclass(frozen=True, slots=True)
class CriterionResult:
    criterion: Criterion
    value: float | None
    level: Level | None


@dataclass(frozen=True, slots=True)
class Verdict:
    rule: Rule
    level: Level | None
    """``None`` when no criterion could be evaluated (nothing measured for this use)."""
    results: tuple[CriterionResult, ...]
    runs: int
    enough_data: bool
    worst_period: Period | None = None
    worst_period_level: Level | None = None
    worst_period_reason: str | None = None

    @property
    def deciding(self) -> list[CriterionResult]:
        if self.level is None:
            return []
        return [r for r in self.results if r.level == self.level and r.value is not None]

    @property
    def reason(self) -> str:
        """The criteria that set the level, in words."""
        if self.level is None:
            return "sem dados para avaliar"
        parts = [
            describe_value(r.criterion.metric, r.value)
            for r in self.deciding
            if r.value is not None
        ]
        return ", ".join(parts)

    @property
    def sentence(self) -> str:
        """``Regular para jogos online: perda de 2,1% (à noite, ruim: perda de 3,4%).``"""
        if self.level is None:
            return f"{self.rule.label}: sem dados para avaliar."
        text = f"{self.level.label} para {self.rule.label.lower()}: {self.reason}"
        if self.worst_period is not None and self.worst_period_level is not None:
            text += (
                f" (à {PERIOD_LABELS[self.worst_period]}, "
                f"{self.worst_period_level.label.lower()}: {self.worst_period_reason})"
            )
        if not self.enough_data:
            text += " (poucos dados)"
        return text + "."


def evaluate(
    rule: Rule, values: dict[str, float | None]
) -> tuple[Level | None, tuple[CriterionResult, ...]]:
    results = []
    for criterion in rule.criteria:
        value = values.get(criterion.metric)
        level = None if value is None else criterion.level(value)
        results.append(
            CriterionResult(criterion, None if value is None else round(value, 3), level)
        )
    levels = [r.level for r in results if r.level is not None]
    return (min(levels) if levels else None), tuple(results)


def verdicts(
    metrics: Sequence[RunMetrics],
    rules: Sequence[Rule],
    *,
    nat_type: str | None = None,
) -> list[Verdict]:
    overall = aggregates(metrics, nat_type)
    by_period: dict[Period, list[RunMetrics]] = {}
    for m in metrics:
        by_period.setdefault(period_of(m.local_time), []).append(m)
    period_values = {
        p: aggregates(runs, nat_type)
        for p, runs in by_period.items()
        if len(runs) >= MIN_RUNS_PER_PERIOD
    }
    found = []
    for rule in rules:
        level, results = evaluate(rule, overall)
        worst: tuple[Period, Level, str] | None = None
        if level is not None:
            for period, values in period_values.items():
                period_level, period_results = evaluate(rule, values)
                if period_level is None or period_level >= level:
                    continue
                if worst is None or period_level < worst[1]:
                    reason = ", ".join(
                        describe_value(r.criterion.metric, r.value)
                        for r in period_results
                        if r.level == period_level and r.value is not None
                    )
                    worst = (period, period_level, reason)
        found.append(
            Verdict(
                rule=rule,
                level=level,
                results=results,
                runs=len(metrics),
                enough_data=len(metrics) >= MIN_RUNS,
                worst_period=worst[0] if worst else None,
                worst_period_level=worst[1] if worst else None,
                worst_period_reason=worst[2] if worst else None,
            )
        )
    return found
