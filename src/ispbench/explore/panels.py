"""The ready-made panels (docs/plano/12, 12.3): each answers one question, and is a starting point
for the person's own."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass

from ispbench.explore import metrics
from ispbench.explore.board import Board, Chart, View
from ispbench.explore.fields import EVENT
from ispbench.explore.filters import WHEN, Filter
from ispbench.explore.table import Table, tally
from ispbench.i18n import N_, tr


@dataclass(frozen=True, slots=True)
class Ready:
    key: str
    name: str
    question: str
    """What it answers."""
    make: Callable[[Table, str], Board]

    @property
    def title(self) -> str:
        return tr(self.name)


def _month() -> tuple[Filter, ...]:
    return (Filter(WHEN, ("last:30",)),)


MAIN = (
    View(Chart.DAY, "latency_ms", summary="mean", wide=True),
    View(Chart.DAY, "download_mbps", summary="mean", lines=("plan",)),
    View(Chart.DAY, "upload_mbps", summary="mean", lines=("plan",)),
    View(Chart.STABILITY, wide=True),
)
"""What every comparison starts with: how fast it answers, how much it brings and takes through the
day, and whether it can be counted on."""

# --- the comparisons ------------------------------------------------------------------------------


def _sources(table: Table, mask: bytes) -> list[str]:
    """Each connection of each home, the most measured first."""
    counts = tally(table, "source", mask)
    return sorted(counts, key=lambda k: (-counts[k], k))


def home_of(table: Table, wanted: str = "") -> str:
    """The scenario to look inside: the one asked for, or else the most measured."""
    counts = tally(table, "scenario", table.mask(()))
    if wanted in counts:
        return wanted
    return max(counts, key=lambda k: (counts[k], k), default="")


def _inside(board: Board, home: str) -> Board:
    return board.with_filter(Filter("scenario", (home,))) if home else board


def _alone(table: Table, home: str) -> Board:
    """One connection by itself: the most measured of the home."""
    where = home_of(table, home)
    board = _inside(
        Board(
            split="source",
            views=(
                *MAIN,
                View(Chart.TIME, "download_mbps", lines=("plan",)),
                View(Chart.TIME, "latency_ms"),
                View(Chart.WEEK, "download_mbps"),
                View(Chart.DELIVERY, "download_mbps", lines=("plan",)),
                View(Chart.USES),
                View(Chart.FALLS),
            ),
        ),
        where,
    )
    most = _sources(table, table.mask(board.filters))
    return board.with_(picked=tuple(most[:1]))


def _isps(table: Table, _: str) -> Board:
    """By the cable when it says enough of two of them: the Wi-Fi puts its own limits on all. Else
    each connection of each ISP is a line of its own."""
    board = Board(
        split="scenario",
        views=(
            *MAIN,
            View(Chart.DIFFERENCE, wide=True),
            View(Chart.DELIVERY, "download_mbps", lines=("plan",)),
            View(Chart.SPREAD, "latency_ms"),
            View(Chart.USES, wide=True),
            View(Chart.FALLS, wide=True),
        ),
    )
    for medium in ("ethernet", "wifi"):
        found = tally(table, "scenario", table.mask((Filter("medium", (medium,)),)))
        if len(found) > 1 and len(found) == len(table.names("scenario")):
            return board.only(medium)
    return board.with_(split="source")


def _media(table: Table, home: str) -> Board:
    where = home_of(table, home)
    counts = tally(table, "medium", table.mask((Filter("scenario", (where,)),)) if where
                   else table.mask(()))  # fmt: skip
    # Only by Wi-Fi, but by more than one kind: those are what there is to compare.
    split = "medium" if len(counts) > 1 else "connection"
    return _inside(
        Board(
            split=split,
            views=(
                *MAIN,
                View(Chart.DIFFERENCE, wide=True),
                View(Chart.LEGS),
                View(Chart.SPREAD, "download_mbps"),
                View(Chart.SCATTER, "download_mbps", other="signal_dbm"),
                View(Chart.BARS, "wifi_use_pct", by="connection"),
            ),
        ),
        where,
    )


def _rooms(table: Table, home: str) -> Board:
    where = home_of(table, home)
    scenario = table.around.scenarios.get(where)
    drawn = scenario is not None and scenario.plan_id in table.around.plans
    homes = (View(Chart.HOME, "signal_dbm"), View(Chart.HOME, "download_mbps")) if drawn else ()
    return _inside(
        Board(
            split="room",
            views=(
                *MAIN,
                *homes,
                View(Chart.BARS, "download_mbps", by="room"),
                View(Chart.BARS, "signal_dbm", by="room"),
                View(Chart.SCATTER, "download_mbps", other="signal_dbm"),
                View(Chart.BARS, "latency_ms", by="room"),
                View(Chart.DIFFERENCE, wide=True),
            ),
        ),
        where,
    ).only("wifi")


def usual(table: Table) -> str:
    """Which comparison to open with: the first one there is something to compare in."""
    if len(table.names("scenario")) > 1:
        return "isps"
    everything = table.mask(())
    if len(tally(table, "medium", everything)) > 1:
        return "medium"
    wifi = table.mask((Filter("medium", ("wifi",)),))
    return "home" if len(tally(table, "room", wifi)) > 1 else "one"


# --- other questions ------------------------------------------------------------------------------


def _free(_: Table, __: str) -> Board:
    return Board(split="source", views=(*MAIN, View(Chart.DIFFERENCE, wide=True)))


def _week(_: Table, __: str) -> Board:
    return Board(
        filters=(Filter(WHEN, ("last:7",)),),
        split="source",
        views=(
            View(Chart.TIME, "download_mbps", step="run", lines=("plan",), wide=True),
            View(Chart.DAY, "download_mbps"),
            View(Chart.DAY, "latency_ms"),
            View(Chart.WEEK, "download_mbps"),
            View(Chart.FALLS),
        ),
    )


def _before_after(table: Table, _: str) -> Board:
    newest = next(iter(table.around.events), None)
    split = EVENT + newest.id if newest else "source"
    return Board(
        split=split,
        views=(
            View(Chart.DIFFERENCE, wide=True),
            View(Chart.TIME, "download_mbps"),
            View(Chart.TIME, "latency_ms"),
            View(Chart.DAY, "download_mbps"),
            View(Chart.SPREAD, "latency_p95_ms"),
        ),
    )


def _calls(_: Table, __: str) -> Board:
    metrics_ = ("latency_ms", "latency_p95_ms", "jitter_ms", "loss_pct", "micro_per_min",
                "bufferbloat_ms", "games_ms", "call_mos")  # fmt: skip
    return Board(
        filters=_month(),
        split="source",
        views=(
            View(Chart.DAY, "latency_p95_ms"),
            View(Chart.DAY, "jitter_ms"),
            View(Chart.DAY, "micro_per_min", summary="mean"),
            View(Chart.DAY, "loss_pct", summary="mean"),
            View(Chart.DIFFERENCE, metrics=metrics_, wide=True),
            View(Chart.WEEK, "latency_p95_ms", summary="p90"),
        ),
    )


def _complaint(_: Table, __: str) -> Board:
    return Board(
        filters=_month(),
        split="source",
        views=(
            View(Chart.DELIVERY, "plan_down_pct", lines=("plan80", "plan40")),
            View(Chart.CALENDAR, "plan_down_pct"),
            View(Chart.TIME, "download_mbps", lines=("plan", "plan80", "plan40"), wide=True),
            View(Chart.FALLS),
            View(Chart.DAY, "plan_down_pct", lines=("plan80", "plan40")),
        ),
    )


def _steady(_: Table, __: str) -> Board:
    return Board(
        filters=_month(),
        split="source",
        views=(
            View(Chart.WITHIN),
            View(Chart.SPREAD, "steadiness_pct"),
            View(Chart.TIME, "worst_second_mbps"),
            View(Chart.CALENDAR, "download_mbps"),
            View(Chart.TIME, "ipv6_ms"),
            View(Chart.DAY, "loaded_download_ms"),
        ),
    )


COMPARE = (
    Ready("one", N_("Uma conexão"), N_("Como ela é ao longo do dia?"), _alone),
    Ready("isps", N_("Operadoras"), N_("Qual entrega mais, e com menos falhas?"), _isps),
    Ready("medium", N_("Cabo e Wi-Fi"), N_("Quanto o Wi-Fi tira da internet que chega?"), _media),
    Ready("home", N_("Cômodos"), N_("Em que lugar da casa o Wi-Fi é bom?"), _rooms),
)
"""The four ways to compare, each one apart: they are what the screen is about."""
OTHERS = (
    Ready("week", N_("Minha semana"), N_("Como foram os últimos 7 dias?"), _week),
    Ready("event", N_("Antes e depois"), N_("A troca adiantou?"), _before_after),
    Ready("calls", N_("Jogos e chamadas"), N_("Trava? A que horas?"), _calls),
    Ready("steady", N_("Constância"), N_("A velocidade se mantém?"), _steady),
    Ready("complaint", N_("Reclamação"), N_("Recebo o que pago?"), _complaint),
    Ready("free", N_("Do meu jeito"), N_("Separar por qualquer coisa: horário, DNS, mês…"), _free),
)
READY = (*COMPARE, *OTHERS)
_BY_KEY = {r.key: r for r in READY}


def ready(key: str, table: Table, home: str = "") -> Board:
    """``home``: the scenario to look inside, in the panels about one. Raises ``KeyError`` for one
    that does not exist."""
    found = _BY_KEY[key]
    return found.make(table, home).with_(name=found.title, ready=key)


def restored(board: Board, table: Table) -> Board:
    """A ready-made panel as it came, keeping what is being looked at."""
    if board.ready not in _BY_KEY:
        return board
    return ready(board.ready, table).with_(
        filters=board.filters, split=board.split, picked=board.picked, sides=board.sides,
        names=board.names, colors=board.colors, reference=board.reference, even=board.even,
    )  # fmt: skip


def suggested(metric: str) -> tuple[View, ...]:
    """Charts that go well with a metric, for the "+ gráfico" list."""
    alone = (Chart.DAY, Chart.TIME, Chart.DELIVERY, Chart.SPREAD, Chart.WEEK, Chart.CALENDAR)
    found = [View(chart, metric) for chart in alone]
    if metrics.named(metric).by_wifi and metric != "signal_dbm":
        found.append(View(Chart.SCATTER, metric, other="signal_dbm"))
    return tuple(found)


__all__ = [
    "COMPARE",
    "MAIN",
    "OTHERS",
    "READY",
    "Ready",
    "home_of",
    "ready",
    "restored",
    "suggested",
    "usual",
]
