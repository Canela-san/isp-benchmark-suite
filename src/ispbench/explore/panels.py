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
    make: Callable[[Table], Board]

    @property
    def title(self) -> str:
        return tr(self.name)


def _month() -> tuple[Filter, ...]:
    return (Filter(WHEN, ("last:30",)),)


def _compare(_: Table) -> Board:
    return Board(
        split="source",
        views=(
            View(Chart.DIFFERENCE, wide=True),
            View(Chart.DAY, "download_mbps", lines=("plan",)),
            View(Chart.DAY, "latency_ms"),
            View(Chart.DELIVERY, "download_mbps", lines=("plan",)),
            View(Chart.SPREAD, "latency_ms"),
            View(Chart.USES, wide=True),
            View(Chart.FALLS, wide=True),
        ),
    )


def _isps(table: Table) -> Board:
    """By the cable when every ISP has enough of it: the Wi-Fi puts its own limits on both."""
    board = _compare(table).with_(split="isp")
    counts = tally(table, "medium", table.mask(()))
    if not counts["ethernet"]:
        return board
    by_cable = tally(table, "isp", table.mask((Filter("medium", ("ethernet",)),)))
    every = list(table.names("isp"))
    days = {
        isp: len({d for d, own, medium in zip(table.days, table.column("isp"),
                                              table.column("medium"), strict=True)
                  if own == isp and medium == "ethernet"})
        for isp in every
    }  # fmt: skip
    enough = [k for k in every if by_cable[k] and days[k] >= 5]
    return board.only("ethernet") if len(enough) > 1 and len(enough) == len(every) else board


def _week(_: Table) -> Board:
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


def _wifi_or_cable(_: Table) -> Board:
    return Board(
        split="medium",
        views=(
            View(Chart.DIFFERENCE, wide=True),
            View(Chart.LEGS),
            View(Chart.SPREAD, "download_mbps"),
            View(Chart.SCATTER, "download_mbps", other="signal_dbm"),
            View(Chart.BARS, "wifi_use_pct", by="connection"),
            View(Chart.DAY, "jitter_ms"),
        ),
    )


def _home(_: Table) -> Board:
    return Board(
        split="room",
        views=(
            View(Chart.BARS, "download_mbps", by="room"),
            View(Chart.BARS, "signal_dbm", by="room"),
            View(Chart.SCATTER, "download_mbps", other="signal_dbm"),
            View(Chart.BARS, "latency_ms", by="room"),
            View(Chart.DIFFERENCE, wide=True),
        ),
    ).only("wifi")


def _before_after(table: Table) -> Board:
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


def _calls(_: Table) -> Board:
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


def _complaint(_: Table) -> Board:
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


def _steady(_: Table) -> Board:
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


READY = (
    Ready("compare", N_("Comparar"), N_("Qual é melhor, e em quê?"), _compare),
    Ready("isps", N_("Operadoras"), N_("Qual operadora entrega mais?"), _isps),
    Ready("week", N_("Minha semana"), N_("Como foram os últimos 7 dias?"), _week),
    Ready("medium", N_("Wi-Fi ou cabo"), N_("O problema é o Wi-Fi ou a operadora?"),
          _wifi_or_cable),
    Ready("home", N_("Casa"), N_("Qual cômodo é melhor?"), _home),
    Ready("event", N_("Antes e depois"), N_("A troca adiantou?"), _before_after),
    Ready("calls", N_("Jogos e chamadas"), N_("Trava? A que horas?"), _calls),
    Ready("steady", N_("Constância"), N_("A velocidade se mantém?"), _steady),
    Ready("complaint", N_("Reclamação"), N_("Recebo o que pago?"), _complaint),
)  # fmt: skip
_BY_KEY = {r.key: r for r in READY}


def ready(key: str, table: Table) -> Board:
    """Raises ``KeyError`` for one that does not exist."""
    found = _BY_KEY[key]
    return found.make(table).with_(name=found.title, ready=key)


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


__all__ = ["READY", "Ready", "ready", "restored", "suggested"]
