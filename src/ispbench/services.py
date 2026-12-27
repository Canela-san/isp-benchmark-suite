"""What the app's screens ask of the data, without Qt (docs/plano/05-arquitetura.md, 5.2).

The screens only format what comes from here, so the numbers on a screen are the same ones the
command line and the report show, and they can be tested without a window.
"""

from __future__ import annotations

import statistics
from collections import defaultdict
from collections.abc import Sequence
from dataclasses import dataclass, replace
from datetime import UTC, date, datetime, timedelta

from ispbench import textfmt
from ispbench.analysis.dns_advice import DnsAdvice, dns_advice
from ispbench.analysis.metrics import RunMetrics, run_metrics
from ispbench.analysis.stats import percentile
from ispbench.analysis.verdicts import Level, Verdict, builtin_thresholds, verdicts
from ispbench.domain import Medium, Profile, Run, RunBundle, Scenario, WifiStandard
from ispbench.domain import flags as run_flags
from ispbench.domain.clock import format_utc, parse_utc
from ispbench.i18n import N_, tr
from ispbench.labels import STANDARD_LABELS
from ispbench.netinfo import NetContext
from ispbench.storage import Database
from ispbench.targets import DNS_SYSTEM_NEW


@dataclass(frozen=True, slots=True)
class ScenarioInfo:
    scenario: Scenario
    runs: int
    last_at: datetime | None


def scenario_infos(db: Database, *, include_archived: bool = False) -> list[ScenarioInfo]:
    stats = db.runs.stats()
    found = []
    for scenario in db.scenarios.list(include_archived=include_archived):
        count, last = stats.get(scenario.id, (0, None))
        found.append(ScenarioInfo(scenario, count, parse_utc(last) if last else None))
    return found


@dataclass(frozen=True, slots=True)
class Measured:
    """A run with its numbers, ready for a list or a chart."""

    run: Run
    metrics: RunMetrics
    bundle: RunBundle


def measured(
    db: Database,
    *,
    scenario_id: str | None = None,
    days: float | None = None,
    limit: int | None = None,
    lan: bool = False,
) -> list[Measured]:
    """Runs newest first, with their metrics. Without samples: summaries are enough here.
    ``lan`` includes the tests against a partner computer, which say nothing about the internet."""
    since = format_utc(datetime.now(UTC) - timedelta(days=days)) if days else None
    skip = () if lan else (Profile.LAN,)
    runs = db.runs.select(scenario_id=scenario_id, since=since, limit=limit, skip=skip)
    # What was measured never changes once saved (only the title and the notes do), so each run is
    # read and summarized once, however many times the screens refresh.
    known = db.summaries
    for bundle in db.runs.bundles([r.id for r in runs if r.id not in known], routes=False):
        known[bundle.run.id] = (bundle, run_metrics(bundle))
    found = []
    for run in runs:
        entry = known.get(run.id)
        if entry is not None:
            found.append(Measured(run, entry[1], replace(entry[0], run=run)))
    return found


def run_verdicts(metrics: Sequence[RunMetrics], bundles: Sequence[RunBundle] = ()) -> list[Verdict]:
    nat = nat_type(bundles)
    return verdicts(metrics, builtin_thresholds().uses, nat_type=nat)


def nat_type(bundles: Sequence[RunBundle]) -> str | None:
    for bundle in bundles:
        nat = bundle.run.context.get("nat")
        if isinstance(nat, dict) and nat.get("type"):
            return str(nat["type"])
    return None


DNS_RUNS = 5
DNS_MIN_RUNS = 3
"""One run may catch a bad moment; three in a row are the DNS."""


@dataclass(frozen=True, slots=True)
class DnsNotice:
    server: str
    """Address of the DNS in use: hiding the notice is about this one, not about the next."""
    advice: DnsAdvice


def dns_notice(items: Sequence[Measured]) -> DnsNotice | None:
    """What the last runs (newest first) say about the DNS in use, if it is worth changing. Only
    runs with the same DNS count, so the notice goes away once the person changes it."""
    server: str | None = None
    same: list[RunMetrics] = []
    for item in items:
        if run_flags.VPN in item.run.flags:
            continue  # the DNS of the VPN, not of this connection
        used = next((s.address for s in item.bundle.latency if s.target_id == DNS_SYSTEM_NEW), None)
        if used is None:
            continue
        if server is None:
            server = used
        if used != server or len(same) == DNS_RUNS:
            break
        same.append(item.metrics)
    if server is None or len(same) < DNS_MIN_RUNS:
        return None
    advice = dns_advice(same)
    return None if advice is None else DnsNotice(server, advice)


def summary_sentence(found: Sequence[Verdict]) -> str:
    return " ".join(part for part in summary_parts(found) if part)


def summary_parts(found: Sequence[Verdict]) -> tuple[str, str]:
    """The headline (``Sua conexão está boa para tudo.``, ``... exceto jogos online.``) and, when
    some use could not be rated, which."""
    rated = [v for v in found if v.level is not None]
    if not rated:
        return tr("Não deu para avaliar esta conexão: faltaram dados."), ""
    weak = [v for v in rated if v.level is not None and v.level <= Level.FAIR]
    unrated = [v for v in found if v.level is None]
    if len(weak) == len(rated):
        sentence = (
            tr("Sua conexão está fraca para todos os usos.")
            if not unrated
            else tr("Sua conexão está fraca para o que deu para avaliar.")
        )
    elif weak:
        sentence = tr("Sua conexão está boa para quase tudo, exceto {uses}.").format(
            uses=_joined(weak)
        )
    elif unrated:
        # "Good for everything" would vouch for uses nobody measured.
        sentence = tr("Sua conexão está boa para {uses}.").format(uses=_joined(rated))
    else:
        sentence = tr("Sua conexão está boa para tudo.")
    missing = ""
    if unrated:
        missing = tr("Faltaram dados para avaliar {uses}.").format(uses=_joined(unrated))
    return sentence, missing


def _joined(found: Sequence[Verdict]) -> str:
    names = [tr(v.rule.label) for v in found]
    names = [n[0].lower() + n[1:] for n in names]
    return names[0] if len(names) == 1 else ", ".join(names[:-1]) + tr(" e ") + names[-1]


def plan_share(value: float | None, plan: float | None) -> float | None:
    if value is None or not plan:
        return None
    return 100 * value / plan


# --- days and hours ---------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class Day:
    day: date
    runs: int
    download_mbps: float | None
    download_low: float | None
    download_high: float | None
    latency_ms: float | None


def daily(items: Sequence[RunMetrics], days: int = 7, today: date | None = None) -> list[Day]:
    """One entry per calendar day, oldest first; days without runs stay, with ``runs=0``."""
    end = today or datetime.now().astimezone().date()
    by_day: dict[date, list[RunMetrics]] = defaultdict(list)
    for m in items:
        by_day[m.local_time.date()].append(m)
    found = []
    for offset in range(days - 1, -1, -1):
        current = end - timedelta(days=offset)
        runs = by_day.get(current, [])
        downloads = [v for m in runs if (v := m.download_mbps) is not None]
        latencies = [v for m in runs if (v := m.latency_ms) is not None]
        found.append(
            Day(
                current,
                len(runs),
                statistics.median(downloads) if downloads else None,
                min(downloads) if downloads else None,
                max(downloads) if downloads else None,
                statistics.median(latencies) if latencies else None,
            )
        )
    return found


def week_cells(
    items: Sequence[RunMetrics], plan_down_mbps: float | None
) -> tuple[dict[tuple[int, int], tuple[float, int]], float | None]:
    """``cells[(weekday, hour)] = (score, runs)``: the median download of that hour against the
    plan (or, without a plan, against the best downloads of the scenario). Shared with the report.
    """
    downloads = [m.download_mbps for m in items if m.download_mbps is not None]
    if not downloads:
        return {}, None
    reference = plan_down_mbps or percentile(downloads, 90) or 1.0
    by_cell: dict[tuple[int, int], list[float]] = defaultdict(list)
    for m in items:
        if m.download_mbps is not None:
            by_cell[(m.local_time.weekday(), m.local_time.hour)].append(m.download_mbps)
    cells = {
        key: (min(1.0, statistics.median(values) / reference), len(values))
        for key, values in by_cell.items()
    }
    return cells, reference


# --- the connection now -----------------------------------------------------------------------

SIGNAL_WORDS = (
    (-55.0, N_("excelente")),
    (-67.0, N_("bom")),
    (-75.0, N_("fraco")),
)


def signal_word(rssi_dbm: float | None) -> str | None:
    if rssi_dbm is None:
        return None
    for limit, word in SIGNAL_WORDS:
        if rssi_dbm >= limit:
            return tr(word)
    return tr("muito fraco")


def band_text(band_ghz: float | None) -> str:
    if band_ghz is None:
        return ""
    return f"{textfmt.number(band_ghz, 1 if band_ghz % 1 else 0)} GHz"


def connection_sentence(context: NetContext) -> str:
    """``Você está no Wi-Fi 6 (5 GHz), sinal bom.`` or ``Você está no cabo, a 1.000 Mbps.``"""
    if not context.connected:
        return tr("Não encontrei uma conexão de rede ativa.")
    if context.iface_kind is Medium.WIFI and context.wifi is not None:
        wifi = context.wifi
        name = STANDARD_LABELS[wifi.standard] if wifi.standard else tr("Wi-Fi")
        band = band_text(wifi.band_ghz)
        text = tr("Você está no {name}").format(name=name)
        if band:
            text += f" ({band})"
        word = signal_word(wifi.rssi_dbm)
        if word:
            text += tr(", sinal {word}").format(word=word)
        return text + "."
    if context.iface_kind is Medium.ETHERNET:
        if context.link_mbps:
            return tr("Você está no cabo, a {speed}.").format(speed=textfmt.mbps(context.link_mbps))
        return tr("Você está no cabo de rede.")
    if context.iface_kind is Medium.CELLULAR:
        return tr("Você está numa conexão de celular.")
    return tr("Você está conectado.")


def suggest_title(
    *,
    isp: str | None,
    plan_down_mbps: float | None,
    medium: Medium,
    standard: WifiStandard | None = None,
    band_ghz: float | None = None,
    location: str | None = None,
) -> str:
    """``Claro 500 Mega · Wi-Fi 6 · Sala``: what the scenario is, short enough for a list."""
    parts = []
    head = (isp or "").strip()
    if plan_down_mbps:
        mega = tr("{n} Mega").format(n=f"{plan_down_mbps:g}")
        head = f"{head} {mega}".strip()
    if head:
        parts.append(head)
    if medium is Medium.WIFI:
        name = STANDARD_LABELS[standard] if standard else tr("Wi-Fi")
        if band_ghz and not standard:
            name += f" {band_text(band_ghz)}"
        parts.append(name)
    elif medium is Medium.ETHERNET:
        parts.append(tr("Cabo"))
    elif medium is Medium.CELLULAR:
        parts.append(tr("Celular"))
    if location and location.strip():
        parts.append(location.strip())
    return " · ".join(parts) or tr("Minha internet")


__all__ = [
    "Day",
    "DnsNotice",
    "Measured",
    "ScenarioInfo",
    "band_text",
    "connection_sentence",
    "daily",
    "dns_notice",
    "measured",
    "nat_type",
    "plan_share",
    "run_verdicts",
    "scenario_infos",
    "signal_word",
    "suggest_title",
    "summary_sentence",
    "week_cells",
]
