"""The HTML report: one self-contained file that opens in any browser and prints well
(docs/plano/06-aplicativo.md, "Relatórios").

Everything is inside the file: styles, charts (SVG) and the icon. It loads nothing from the
internet, so opening it reveals nothing to anyone, and it keeps working offline years later.
"""

from __future__ import annotations

import base64
import statistics
from collections import Counter
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from datetime import datetime
from importlib import resources

from jinja2 import Environment, select_autoescape
from markupsafe import Markup

from ispbench import METHOD_VERSION, __version__, textfmt
from ispbench.analysis import anatel
from ispbench.analysis.compare import OUTCOME_LABELS, Comparison, compare
from ispbench.analysis.metrics import RunMetrics, bufferbloat_grade
from ispbench.analysis.periods import HOURS as PERIOD_HOURS
from ispbench.analysis.periods import LABELS as PERIOD_LABELS
from ispbench.analysis.stats import percentile
from ispbench.analysis.verdicts import (
    NAT_LABELS,
    PERIOD_PHRASES,
    Verdict,
    builtin_thresholds,
    verdicts,
)
from ispbench.domain import Milestone, Profile, Scenario
from ispbench.domain import flags as run_flags
from ispbench.events import moment, when_text
from ispbench.i18n import language, tr, trn
from ispbench.labels import describe
from ispbench.reports import charts
from ispbench.services import Measured, RoomSide, room_sides, sides, week_cells
from ispbench.storage import Database
from ispbench.watch import service as watch


def font_face() -> str:
    """The @font-face rule with Instrument Sans inside it: the report stays one file that opens
    the same anywhere, with no request to the internet."""
    data = resources.files("ispbench.data").joinpath("fonts/instrument-sans.woff2").read_bytes()
    encoded = base64.b64encode(data).decode("ascii")
    return (
        '@font-face { font-family: "Instrument Sans"; font-weight: 400 700; font-style: normal;'
        f' font-display: swap; src: url(data:font/woff2;base64,{encoded}) format("woff2"); }}'
    )


ICON_SVG = (
    '<svg viewBox="0 0 256 256" aria-hidden="true"><rect width="256" height="256" rx="56" '
    'fill="#FFC21A"/><path d="M60 182L106 120L146 150L190 80" fill="none" stroke="#18223A" '
    'stroke-width="16" stroke-linecap="round" stroke-linejoin="round"/><circle cx="60" cy="182" '
    'r="16" fill="#18223A"/><circle cx="106" cy="120" r="16" fill="#18223A"/><circle cx="146" '
    'cy="150" r="16" fill="#18223A"/><circle cx="190" cy="80" r="20" fill="#FFC21A" '
    'stroke="#18223A" stroke-width="12"/></svg>'
)


@dataclass(frozen=True, slots=True)
class Number:
    label: str
    value: str
    detail: str = ""


@dataclass(frozen=True, slots=True)
class WatchView:
    """What the outage watch saw, whatever the connection."""

    isp_pct: str
    watched: str
    falls: str
    split: str
    longest: list[tuple[str, str, str]]
    """The longest ones: when, for how long and where."""


MOST_FALLS = 15
Maps = Callable[[Scenario, Sequence[Measured]], list[tuple[str, str]]]
"""Pictures of the home with the colors of what was measured: ``(what it says, address of the
picture, with it inside)``. Whoever can draw gives it: the command line has no letters to draw
with."""


@dataclass(frozen=True, slots=True)
class ComplaintView:
    """What the person sends to the ISP, and each time they talked to it."""

    letter: str
    weak: tuple[str, ...]
    contacts: list[tuple[str, str, str, str, str]]
    """When, who, by which way, the protocol and what they said."""


@dataclass(slots=True)
class ScenarioSection:
    scenario: Scenario
    title: str
    """Of the scenario, or of one of its connections."""
    summary: str
    runs: list[RunMetrics]
    period: str
    numbers: list[Number] = field(default_factory=list)
    rooms: list[RoomSide] = field(default_factory=list)
    """Each room of the home, when the runs say where they were made."""
    maps: list[tuple[str, str]] = field(default_factory=list)
    uses: list[Verdict] = field(default_factory=list)
    games: list[Verdict] = field(default_factory=list)
    calls: list[Verdict] = field(default_factory=list)
    nat: str | None = None
    week: Markup = field(default_factory=Markup)
    week_caption: str = ""
    speed_chart: Markup = field(default_factory=Markup)
    latency_chart: Markup = field(default_factory=Markup)
    months: list[anatel.MonthIndicators] = field(default_factory=list)
    flags: list[tuple[str, int]] = field(default_factory=list)
    outages: list[tuple[str, str]] = field(default_factory=list)
    micro: str = ""
    services: list[tuple[str, float]] = field(default_factory=list)
    """How long each one usually takes to pick up."""
    watch: WatchView | None = None
    events: list[tuple[str, str, str]] = field(default_factory=list)
    """When, what and the note."""
    approximate: bool = False
    statuses: dict[str, int] = field(default_factory=dict)


def _period(runs: Sequence[RunMetrics]) -> str:
    if not runs:
        return tr("sem medições")
    first = min(m.local_time for m in runs)
    last = max(m.local_time for m in runs)
    if first.date() == last.date():
        return textfmt.date_text(first)
    return tr("{start} a {end}").format(start=textfmt.date_text(first), end=textfmt.date_text(last))


def _median(runs: Sequence[RunMetrics], name: str) -> float | None:
    values = [v for m in runs if (v := m.get(name)) is not None]
    return statistics.median(values) if values else None


def _p10(runs: Sequence[RunMetrics], name: str) -> float | None:
    return percentile([v for m in runs if (v := m.get(name)) is not None], 10)


def _numbers(scenario: Scenario, runs: Sequence[RunMetrics]) -> list[Number]:
    down = _median(runs, "download_mbps")
    up = _median(runs, "upload_mbps")
    worst = tr("nos piores momentos, {speed}")
    down_detail = worst.format(speed=textfmt.mbps(_p10(runs, "download_mbps")))
    jitter = _median(runs, "jitter_ms")
    if scenario.plan_down_mbps and down is not None:
        share = textfmt.pct(100 * down / scenario.plan_down_mbps, 0)
        down_detail = f"{tr('{pct} do plano').format(pct=share)} · {down_detail}"
    bloat = _median(runs, "bufferbloat_ms")
    grade = bufferbloat_grade(bloat)
    up_detail = worst.format(speed=textfmt.mbps(_p10(runs, "upload_mbps")))
    p95 = _median(runs, "latency_p95_ms")
    latency_detail = f"p95 {textfmt.ms(p95)}" if p95 is not None else tr("com a rede parada")
    bloat_detail = (
        tr("+{ms} com a rede ocupada").format(ms=textfmt.ms(bloat))
        if bloat is not None
        else tr("sem teste de carga")
    )
    return [
        Number("Download", textfmt.mbps(down), down_detail),
        Number("Upload", textfmt.mbps(up), up_detail),
        Number(tr("Latência"), textfmt.ms(_median(runs, "latency_ms")), latency_detail),
        Number(
            "Jitter",
            textfmt.ms(jitter),
            tr("variação entre pacotes") if jitter is not None else tr("não medido"),
        ),
        Number(tr("Perda"), textfmt.pct(_median(runs, "loss_pct")), tr("das sondas sem resposta")),
        Number("Bufferbloat", grade or textfmt.DASH, bloat_detail),
    ]


def _micro(runs: Sequence[RunMetrics]) -> str:
    """``3 em 4 min 20 s de procura: 2 no Wi-Fi ou no roteador, 1 depois dele``."""
    looked = [m for m in runs if m.micro_cuts is not None and m.micro_s]
    if not looked:
        return ""
    time = textfmt.seconds(sum(m.micro_s or 0 for m in looked))
    total = sum(m.micro_cuts or 0 for m in looked)
    if not total:
        return tr("Nenhum em {time} de procura.").format(time=time)
    home = sum(m.micro_home_cuts or 0 for m in looked)
    return tr(
        "{total} em {time} de procura: {home} no Wi-Fi ou no roteador, {after} depois dele."
    ).format(total=total, time=time, home=home, after=total - home)


def _week(scenario: Scenario, runs: Sequence[RunMetrics]) -> tuple[Markup, str]:
    cells, reference = week_cells(runs, scenario.plan_down_mbps)
    if reference is None:
        return Markup(""), ""
    caption = (
        tr(
            "Cada ponto é uma hora da semana. Ponto cheio: download no plano contratado; "
            "apagado: abaixo dele, ou poucas medições naquela hora."
        )
        if scenario.plan_down_mbps
        else tr(
            "Cada ponto é uma hora da semana. Ponto cheio: download entre os melhores "
            "deste cenário; apagado: bem abaixo, ou poucas medições naquela hora."
        )
    )
    svg = charts.week_grid(cells, good=reference, caption=caption)
    return Markup(svg), caption  # noqa: S704 - built from numbers and escaped labels


def _watch(db: Database, scenario: Scenario) -> WatchView | None:
    found = watch.seen(db, scenario.id).availability()
    if found is None:
        return None
    longest = sorted(found.falls, key=lambda f: -f.seconds)[:MOST_FALLS]
    return WatchView(
        watch.percent_text(found.isp_pct),
        textfmt.span(found.watched_s),
        watch.falls_text(len(found.falls)) if found.falls else tr("nenhuma queda"),
        watch.split_text(found) if found.falls else "",
        [
            (
                textfmt.when(f.start.astimezone(), year=True),
                textfmt.seconds(f.seconds),
                tr(watch.PLACE_NAME[f.outage.place]),
            )
            for f in longest
        ],
    )


def _services(runs: Sequence[RunMetrics]) -> list[tuple[str, float]]:
    known: dict[str, list[float]] = {}
    for m in runs:
        for name, ms in m.services:
            if ms is not None:
                known.setdefault(name, []).append(ms)
    return [(name, statistics.median(values)) for name, values in known.items()]


def _charts(runs: Sequence[RunMetrics], events: Sequence[Milestone] = ()) -> tuple[Markup, Markup]:
    marks = [(moment(e), e.title) for e in reversed(events)]
    down = tuple((m.local_time, v) for m in runs if (v := m.download_mbps) is not None)
    up = tuple((m.local_time, v) for m in runs if (v := m.upload_mbps) is not None)
    latency = tuple((m.local_time, v) for m in runs if (v := m.latency_ms) is not None)
    gateway = tuple((m.local_time, v) for m in runs if (v := m.gateway_ms) is not None)
    speed = charts.timeline(
        [
            charts.Series("Download", down, charts.INK),
            charts.Series("Upload", up, "#7A869E", dashed=True),
        ],
        "Mbps",
        title=tr("Download e upload ao longo do tempo"),
        marks=marks,
    )
    lat = charts.timeline(
        [
            charts.Series("Internet", latency, charts.INK),
            charts.Series(tr("Roteador"), gateway, "#7A869E", dashed=True),
        ],
        "ms",
        title=tr("Latência ao longo do tempo"),
        marks=marks,
    )
    return Markup(speed), Markup(lat)  # noqa: S704 - built from numbers and escaped labels


def _nat(items: Sequence[Measured]) -> str | None:
    kinds = Counter(m.seen.nat for m in items if m.seen.nat)
    return kinds.most_common(1)[0][0] if kinds else None


def section(
    scenario: Scenario,
    items: Sequence[Measured],
    connection: str | None = None,
    events: Sequence[Milestone] = (),
) -> ScenarioSection:
    runs = sorted((m.metrics for m in items), key=lambda m: m.started_at)
    thresholds = builtin_thresholds()
    nat = _nat(items)
    week, caption = _week(scenario, runs)
    speed, latency = _charts(runs, events)
    flag_counts = Counter(f for m in runs for f in m.flags if f != run_flags.LEGACY_IMPORT)
    outages = [
        (textfmt.when(m.local_time, year=True), textfmt.seconds(m.outage_s))
        for m in runs
        if m.outages
    ]
    return ScenarioSection(
        scenario=scenario,
        title=f"{scenario.title} · {connection}" if connection else scenario.title,
        summary=describe(scenario, connection),
        runs=runs,
        period=_period(runs),
        numbers=_numbers(scenario, runs),
        uses=verdicts(runs, thresholds.uses, nat_type=nat),
        games=verdicts(runs, thresholds.games, nat_type=nat),
        calls=verdicts(runs, thresholds.calls, nat_type=nat),
        nat=tr(NAT_LABELS[nat]) if nat in NAT_LABELS else None,
        week=week,
        week_caption=caption,
        speed_chart=speed,
        latency_chart=latency,
        months=anatel.monthly(runs, scenario.plan_down_mbps),
        flags=[(run_flags.describe(f).rstrip("."), n) for f, n in flag_counts.most_common()],
        outages=outages,
        micro=_micro(runs),
        services=_services(runs),
        events=[(when_text(e), e.title, e.notes) for e in events],
        approximate=any(m.approximate for m in runs),
        statuses=dict(Counter(str(m.run.status) for m in items)),
    )


@dataclass(slots=True)
class ComparisonView:
    a: str
    b: str
    result: Comparison
    name_a: str = "A"
    name_b: str = "B"


def _environment() -> Environment:
    env = Environment(autoescape=select_autoescape(default=True, default_for_string=True))
    env.filters["mbps"] = textfmt.mbps
    env.filters["ms"] = textfmt.ms
    env.filters["pct"] = textfmt.pct
    env.filters["number"] = textfmt.number
    env.filters["unit"] = textfmt.unit
    env.globals["_"] = tr
    env.globals["_n"] = trn
    env.globals["runs_text"] = textfmt.runs
    env.globals["runs_and_days"] = textfmt.runs_and_days
    env.globals["dots"] = lambda level: Markup(charts.level_dots(level))  # noqa: S704
    env.globals["outcome_label"] = lambda outcome: tr(OUTCOME_LABELS[outcome])
    return env


def render(
    sections: Sequence[ScenarioSection],
    comparisons: Sequence[ComparisonView],
    *,
    title: str,
    generated_at: datetime,
    complaint: ComplaintView | None = None,
) -> str:
    template_text = (
        resources.files("ispbench.reports").joinpath("report.html.j2").read_text("utf-8")
    )
    template = _environment().from_string(template_text)
    return template.render(
        title=title,
        complaint=complaint,
        sections=sections,
        comparisons=comparisons,
        generated_at=textfmt.when(generated_at, year=True),
        app_version=__version__,
        method_version=METHOD_VERSION,
        lang=language().replace("_", "-"),
        icon=Markup(ICON_SVG),  # noqa: S704 - a constant
        font_face=Markup(font_face()),  # noqa: S704 - base64 of a file in the package
        anatel_disclaimers=[tr(line) for line in anatel.DISCLAIMERS],
        nat_labels={key: tr(text) for key, text in NAT_LABELS.items()},
        period_labels={key: tr(text) for key, text in PERIOD_LABELS.items()},
        period_phrases={key: tr(text) for key, text in PERIOD_PHRASES.items()},
        period_hours={key: tr(text) for key, text in PERIOD_HOURS.items()},
        flags_help=run_flags.DESCRIPTIONS,
    )


def build(
    db: Database,
    scenarios: Sequence[Scenario],
    *,
    title: str = "",
    generated_at: datetime | None = None,
    maps: Maps | None = None,
    complaint: ComplaintView | None = None,
) -> str:
    sections: list[ScenarioSection] = []
    everything: list[list[RunMetrics]] = []
    for side in (side for scenario in scenarios for side in sides(db, scenario, lan=True)):
        # Tests against a partner computer say nothing about the internet: only the comparison
        # takes them.
        internet = [m for m in side.items if m.run.profile is not Profile.LAN]
        first_of_it = not any(s.scenario.id == side.scenario.id for s in sections)
        events = db.milestones.list(side.scenario.id)
        found = section(side.scenario, internet, side.connection, events)
        if first_of_it:  # the watch looks at the home, whatever the connection
            found.watch = _watch(db, side.scenario)
        else:
            found.events = []
        by_room = room_sides(internet)
        found.rooms = by_room if any(r.room for r in by_room) else []
        found.maps = maps(side.scenario, internet) if maps is not None else []
        sections.append(found)
        everything.append([m.metrics for m in side.items])
    comparisons = []
    if len(sections) >= 2:
        first = sections[0]
        for other, runs in zip(sections[1:], everything[1:], strict=True):
            result = compare(everything[0], runs, name_a=first.title, name_b=other.title)
            comparisons.append(ComparisonView(first.title, other.title, result))
    moment = generated_at or datetime.now().astimezone()
    return render(
        sections,
        comparisons,
        title=title or tr("Qualidade da internet"),
        generated_at=moment,
        complaint=complaint,
    )
