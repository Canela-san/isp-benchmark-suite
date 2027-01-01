"""The analysis (docs/plano/12, 12.15): filters against a plain loop, conditions made equal, and
every chart with little, with nothing and with a year of data."""

from __future__ import annotations

import random
import time
from collections.abc import Callable
from dataclasses import replace
from datetime import UTC, date, datetime, timedelta
from typing import Any

import pytest

from ispbench import example
from ispbench.analysis.compare import DEFAULT_METRICS, Outcome, compare
from ispbench.analysis.metrics import RunMetrics, local_time
from ispbench.domain import Medium, Milestone, RunStatus
from ispbench.domain import flags as run_flags
from ispbench.domain.clock import format_utc
from ispbench.environment import connection_of
from ispbench.explore import (
    Board,
    Chart,
    Filter,
    Side,
    Table,
    View,
    data,
    fields,
    findings,
    load,
    metrics,
)
from ispbench.explore.answer import answer
from ispbench.explore.board import REPEATED, loads
from ispbench.explore.even import even
from ispbench.explore.explain import explain
from ispbench.explore.filters import (
    TEXT,
    UNKNOWN,
    WHEN,
    between,
    describe,
    hours_text,
    parse,
    plain,
    span_of,
)  # fmt: skip
from ispbench.explore.findings import moves_together
from ispbench.explore.holidays import easter, is_holiday
from ispbench.explore.panels import READY, ready
from ispbench.explore.table import Around, speed_samples
from ispbench.measured import Measured, Seen
from ispbench.storage import Database
from tests.factories import NOW, make_run, make_scenario

ZONE = "America/Sao_Paulo"
START = datetime(2026, 11, 2, 3, tzinfo=UTC)
"""Midnight of a Monday in São Paulo."""
EVERY = tuple(View(chart) for chart in Chart)


@pytest.fixture(scope="module")
def home() -> Table:
    """The example: two ISPs, cable and Wi-Fi, four rooms, six weeks."""
    with Database.open(":memory:") as db:
        example.fill(db, datetime(2026, 12, 20, 15, tzinfo=UTC), per_day=8)
        return load(db)


def item(
    scenario: str, at: datetime, *, run: dict[str, Any] | None = None, **numbers: Any
) -> Measured:
    made = make_run(scenario, started_at=format_utc(at), local_tz=ZONE, **(run or {}))
    found = RunMetrics(made.id, scenario, made.started_at, local_time(made.started_at, ZONE), 1,
                       **numbers)  # fmt: skip
    return Measured(made, found, Seen())


def table_of(items: list[Measured], **around: Any) -> Table:
    ids = dict.fromkeys(m.run.scenario_id for m in items)
    scenarios = {i: make_scenario(id=i, title=f"Lado {i}") for i in ids}
    return Table(items, Around(scenarios=scenarios, **around))


# --- filters --------------------------------------------------------------------------------------

SIMPLE: dict[str, Callable[[Table, int], object]] = {
    "room": lambda t, i: t.items[i].run.room,
    "medium": lambda t, i: t.items[i].run.iface_kind,
    "hour": lambda t, i: t.items[i].metrics.local_time.hour,
    "weekday": lambda t, i: t.items[i].metrics.local_time.weekday(),
    "status": lambda t, i: t.items[i].run.status,
    "scenario": lambda t, i: t.items[i].run.scenario_id,
    "router": lambda t, i: t.items[i].run.router_name,
}


def by_hand(table: Table, wanted: Filter, index: int) -> bool:
    """The same question, asked of one run at a time."""
    run = table.items[index].run
    if wanted.field.startswith("metric:"):
        value = table.items[index].metrics.get(wanted.field.removeprefix("metric:"))
        ok = value is not None and (wanted.low or 0) <= value <= (wanted.high or 1e9)
    elif wanted.field == "tag":
        ok = any(tag in wanted.values for tag in run.tags)
    else:
        value = SIMPLE[wanted.field](table, index)
        ok = (UNKNOWN if value is None else str(value)) in wanted.values
    return ok != wanted.exclude


def test_filters_give_the_same_as_a_plain_loop(home: Table) -> None:
    rng = random.Random(12)  # noqa: S311 - which filters to try
    for _ in range(300):
        chosen = []
        for name in rng.sample([*SIMPLE, "tag", "metric:download_mbps"], rng.randint(1, 4)):
            if name.startswith("metric:"):
                low = rng.uniform(50, 400)
                chosen.append(Filter(name, (), low, low + rng.uniform(50, 400), rng.random() < 0.3))
                continue
            keys = (
                [*home.names(name), UNKNOWN] if name in ("room", "router") else [*home.names(name)]
            )
            values = tuple(rng.sample(keys, rng.randint(1, min(3, len(keys)))))
            chosen.append(Filter(name, values, exclude=rng.random() < 0.3))
        wanted = [i for i in range(home.size) if all(by_hand(home, f, i) for f in chosen)]
        assert home.rows(chosen) == wanted, chosen


def test_each_choice_says_how_many_runs_it_would_leave(home: Table) -> None:
    others = (Filter("medium", ("wifi",)), Filter("hour", ("20", "21")))
    counts = home.counts("room", (*others, Filter("room", ("Sala",))))
    for room in home.names("room"):
        assert counts[room] == len(home.rows((*others, Filter("room", (room,)))))
    assert sum(counts.values()) > counts["Sala"] > 0  # its own filter does not hide the others


def test_only_the_cable_leaves_no_wifi_anywhere(home: Table) -> None:
    for panel in READY:
        found = answer(home, ready(panel.key, home).only("ethernet"))
        rows = [i for side in found.sides for i in side.rows]
        assert all(home.items[i].run.iface_kind is Medium.ETHERNET for i in rows)
        for chart in found.charts:
            for part in chart.parts:
                for curve in getattr(part.data, "curves", ()):
                    assert all(
                        home.items[i].run.iface_kind is Medium.ETHERNET for _, _, i in curve.dots
                    )


def test_dates() -> None:
    now = datetime(2026, 3, 15, 12, tzinfo=UTC)

    def day(moment: float) -> str:
        return datetime.fromtimestamp(moment, UTC).date().isoformat()

    assert [day(v) for v in span_of("month:0", (), now)] == ["2026-03-01", "2026-04-01"]
    assert [day(v) for v in span_of("month:3", (), now)] == ["2025-12-01", "2026-01-01"]
    assert day(span_of("last:7", (), now)[0]) == "2026-03-08"
    both = between(date(2026, 1, 5), date(2026, 1, 9)).values[0]
    assert [day(v) for v in span_of(both, (), now)] == ["2026-01-05", "2026-01-10"]
    assert span_of(between(None, None).values[0], (), now) == (float("-inf"), float("inf"))
    for wrong in ("last:0", "last:x", "ontem", "between:2026-13-01:", "event:x:during"):
        with pytest.raises(ValueError, match=r".+"):
            span_of(wrong, (), now)


def test_brazilian_holidays() -> None:
    assert easter(2026) == date(2026, 4, 5) and easter(2027) == date(2027, 3, 28)
    assert is_holiday(date(2026, 4, 3), ZONE) and is_holiday(date(2026, 11, 20), ZONE)
    assert not is_holiday(date(2026, 4, 3), "Europe/Lisbon")
    assert not is_holiday(date(2023, 11, 20), ZONE)


def test_filters_in_words(home: Table) -> None:
    assert describe(Filter("medium", ("ethernet",)), home) == "Cabo"
    assert (
        describe(Filter("room", ("Sala", "Quarto"), exclude=True), home) == "Menos: Sala ou Quarto"
    )
    assert describe(Filter("metric:download_mbps", (), None, 100)) == "Download até 100 Mbps"
    assert describe(Filter("channel", ("36",)), home) == "Canal do Wi-Fi: 36"
    assert describe(between(date(2026, 12, 1), date(2026, 12, 9))) == "01/12/2026 a 09/12/2026"
    assert describe(Filter(WHEN, ("event:gone:before",)), home) == "Antes de: um evento apagado"
    assert hours_text([19, 20, 21, 22]) == "19h às 23h"
    assert hours_text([22, 23, 0, 1]) == "22h às 2h"
    assert hours_text([8, 12]) == "8h às 9h, 12h às 13h"


def test_filters_typed_by_people(home: Table) -> None:
    assert parse("cômodo=sala,Quarto", home) == Filter("room", ("Sala", "Quarto"))
    assert parse("meio != wi-fi", home) == Filter("medium", ("wifi",), exclude=True)
    assert parse("download>=100", home) == Filter("metric:download_mbps", (), 100.0, None)
    assert parse("Latência<=30,5", home) == Filter("metric:latency_ms", (), None, 30.5)
    assert parse("período=last:30", home) == Filter(WHEN, ("last:30",))
    assert parse("texto=chuva", home) == Filter(TEXT, ("chuva",))
    assert parse("dia da semana != seg", home) == Filter("weekday", ("0",), exclude=True)
    for wrong, says in (("Sala", "não é um filtro"), ("cor=azul", "Não conheço"),
                        ("cômodo=Varanda", "Cozinha"), ("download>=x", "número")):  # fmt: skip
        with pytest.raises(ValueError, match=says):
            parse(wrong, home)


def test_every_field_and_metric_can_be_read(home: Table) -> None:
    for field in fields.FIELDS:
        assert len(home.column(field.key)) == home.size
        assert set(home.counts(field.key)) == set(home.names(field.key)) or field.key == "words"
        assert field.key in fields.HIDDEN or fields.find(field.title) is not None
    for key, metric in metrics.CATALOG.items():
        assert len(home.numbers(key)) == home.size
        assert metric.title and metrics.find(metric.title) is metric
        assert all(isinstance(v, int | float) for v in home.numbers(key) if v is not None)
    assert all(v in (None, 0.0) or v > 0 for v in home.numbers("beyond_home_ms"))
    share = [v for v in home.numbers("wifi_use_pct") if v is not None]
    assert share and max(share) <= 100


def test_connections_are_the_same_as_in_the_rest_of_the_app(home: Table) -> None:
    keys = home.column("connection")
    for index, measured in enumerate(home.items):
        kind = connection_of(measured.run)
        assert kind is not None and keys[index] == kind.key


# --- precision ------------------------------------------------------------------------------------


def isp(rng: random.Random, name: str, hours: list[int], *, days: int = 10, ms: float = 20.0
        ) -> list[Measured]:  # fmt: skip
    """The same ISP for everybody: slow at night, and each day a little different."""
    found = []
    for day in range(days):
        today = rng.gauss(1, 0.06)
        for hour in hours:
            slow = 14.0 if hour >= 19 else 0.0
            value = (ms + slow) * today + rng.gauss(0, 1.0)
            found.append(item(name, START + timedelta(days=day, hours=hour), latency_ms=value))
    return found


def _decided(table: Table, *, even_: bool) -> bool:
    board = Board(split="scenario", even=even_, views=())
    result = answer(table, board).comparisons[0]
    latency = next(m for m in result.metrics if m.metric == "latency_ms")
    return latency.outcome in (Outcome.A_BETTER, Outcome.B_BETTER)


def test_the_time_of_day_is_not_blamed_on_the_isp() -> None:
    """One side was measured all day and the other mostly at night. They are the same ISP."""
    rng, tries = random.Random(3), 60  # noqa: S311 - statistics
    wrong = {True: 0, False: 0}
    for _ in range(tries):
        table = table_of(
            isp(rng, "a", [2, 6, 10, 14, 18, 20]) + isp(rng, "b", [2, 14, 19, 20, 21, 22, 23])
        )
        for option in wrong:
            wrong[option] += _decided(table, even_=option)
    assert wrong[False] / tries > 0.5  # compared as they come, the night looks like the ISP
    assert wrong[True] / tries <= 0.07


def test_equal_conditions_still_find_a_real_difference() -> None:
    rng, tries, found = random.Random(4), 40, 0  # noqa: S311 - statistics
    for _ in range(tries):
        table = table_of(
            isp(rng, "a", [2, 6, 10, 14, 18, 20], days=14)
            + isp(rng, "b", [2, 6, 14, 19, 20, 21], days=14, ms=30.0)
        )
        found += _decided(table, even_=True)
    assert found / tries >= 0.8


def test_many_metrics_do_not_find_a_winner_by_luck() -> None:
    """Two equal ISPs, nine metrics: one of them "different" in 5% of the comparisons, not in
    5% of the metrics."""
    rng, tries, wrong = random.Random(5), 250, 0  # noqa: S311 - statistics
    own = [name for name in DEFAULT_METRICS if name != "stability"]  # that one comes from others

    def side() -> list[RunMetrics]:
        return [
            RunMetrics(str(day), "s", "", START + timedelta(days=day), 1,
                       **{name: abs(rng.gauss(50, 9)) for name in own})
            for day in range(8)
        ]  # fmt: skip

    for _ in range(tries):
        result = compare(side(), side())
        wrong += any(m.outcome in (Outcome.A_BETTER, Outcome.B_BETTER) for m in result.metrics)
    assert wrong / tries <= 0.07


def test_equal_conditions_keep_only_what_every_side_has(home: Table) -> None:
    cable = home.rows((Filter("medium", ("ethernet",)), Filter("hour", ("2", "5", "8"))))
    everything = home.rows((Filter("hour", ("5", "8", "11")),))
    sides = [
        [i for i in cable if home.column("isp")[i] == "Operadora A"],
        [i for i in everything if home.column("isp")[i] == "Operadora B"],
    ]
    found = even(home, sides, "isp")
    assert {home.column("medium")[i] for rows in found.sides for i in rows} == {"ethernet"}
    hours = [{home.hours[i] for i in rows} for rows in found.sides]
    assert hours[0] == hours[1] and found.same_hours
    assert len(found.left_out) == 2 and not found.not_done
    # The connection is not made equal when it is what is being compared.
    by_medium = [home.rows((Filter("medium", (m,)),)) for m in ("ethernet", "wifi")]
    assert not even(home, by_medium, "medium").left_out


def test_too_few_days_in_common_leave_the_sides_alone() -> None:
    rng = random.Random(6)  # noqa: S311 - any numbers
    table = table_of(isp(rng, "a", [8, 9]) + isp(rng, "b", [20, 21]))
    found = answer(table, Board(split="scenario", views=EVERY))
    assert found.not_even == ["hora"] and found.shown == table.size
    assert any("hora do dia" in n.text for n in found.notices)


def test_ties_and_gaps_in_the_correlation() -> None:
    up = [(float(i), float(i * i)) for i in range(12)]
    assert moves_together(up) == pytest.approx(1.0)
    assert moves_together([(x, -y) for x, y in up]) == pytest.approx(-1.0)
    assert moves_together(up[:9]) is None and moves_together([(1.0, y) for _, y in up]) is None


# --- sides ----------------------------------------------------------------------------------------


def test_the_color_of_a_side_does_not_change_when_a_filter_hides_another(home: Table) -> None:
    whole = answer(home, Board(split="room", views=()))
    fewer = answer(home, Board(split="room", filters=(Filter("room", ("Quarto", "Sala")),)))
    colors = {s.key: s.color for s in whole.sides}
    assert len(set(colors.values())) == 4 and len(fewer.sides) == 2
    assert all(colors[s.key] == s.color for s in fewer.sides)


def test_sides_made_by_hand_and_a_chosen_reference(home: Table) -> None:
    night = Side("Noite", (Filter("hour", ("20", "21", "22")),), "#123456")
    board = Board(sides=(night, Side("Tudo")), views=EVERY)
    found = answer(home, board)
    assert [s.name for s in found.sides] == ["Noite", "Tudo"]
    assert found.sides[0].color == "#123456"
    by_room = answer(home, Board(split="room", reference="Sala", names={"Sala": "Aqui"}))
    assert by_room.sides[0].name == "Aqui"


def test_the_cable_is_of_no_room() -> None:
    """Gathered by room, a run by the cable would lift the room where the cable is."""
    cable, wifi = {"iface_kind": Medium.ETHERNET}, {"iface_kind": Medium.WIFI}
    items = [
        item("a", START + timedelta(days=day, hours=hour), run={**link, "room": room},
             download_mbps=speed)
        for day in range(4)
        for hour, (link, room, speed) in enumerate((
            (cable, "Quarto", 900.0), (wifi, "Quarto", 100.0), (wifi, "Sala", 300.0),
            (cable, "Garagem", 900.0),
        ))
    ]  # fmt: skip
    table = table_of(items)
    by_room = View(Chart.BARS, "download_mbps", by="room")
    apart = answer(table, Board(split="room", views=(by_room,)))
    assert {s.key: {table.items[i].run.iface_kind for i in s.rows} for s in apart.sides} == {
        "Quarto": {Medium.WIFI}, "Sala": {Medium.WIFI}
    }  # fmt: skip
    assert {c.key for c in apart.choices} == {"Quarto", "Sala"}
    whole = answer(table, Board(split="", views=(by_room,)))
    (part,) = whole.charts[0].parts
    assert isinstance(part.data, data.Bars)
    assert {b.key: b.value for b in part.data.bars} == {"Quarto": 100.0, "Sala": 300.0}
    # What was written about a run stays there to be looked for.
    assert len(table.rows((Filter("room", ("Quarto",)),))) == 8
    only = answer(table, Board(split="", views=(by_room,)).only("ethernet"))
    assert "cabo" in only.charts[0].empty


def test_two_isps_by_the_cable_do_not_depend_on_the_room() -> None:
    items = [
        item(name, START + timedelta(days=day), run={"iface_kind": Medium.ETHERNET, "room": room},
             download_mbps=speed)
        for day in range(4)
        for name, room, speed in (("a", "Quarto", 500.0), ("b", "Sala", 510.0))
    ]  # fmt: skip
    found = answer(table_of(items), Board(split="scenario"))
    assert not any("cômodo" in n.text for n in found.notices)
    assert "Cômodo" not in {c.name for c in explain(*found.sides, "scenario")}


def test_names_say_only_what_tells_the_sides_apart(home: Table) -> None:
    names = [s.name for s in answer(home, Board()).sides]
    assert "Operadora A · Cabo" in names and not any("Casa" in n for n in names)


# --- charts ---------------------------------------------------------------------------------------


@pytest.mark.parametrize("split", ["", "source", "room", "medium"])
def test_every_chart_draws_and_has_its_table(home: Table, split: str) -> None:
    found = answer(home, Board(split=split, views=EVERY), samples=None)
    for chart in found.charts:
        head, body = chart.rows()
        assert bool(chart.parts) != bool(chart.empty), chart.view
        assert all(len(line) == len(head) for line in body), chart.view.chart
        assert bool(body) == bool(chart.parts), chart.view.chart
        assert chart.title and chart.question


@pytest.mark.parametrize("count", [0, 1, 2])
def test_nearly_no_data(count: int) -> None:
    """Nothing, one run without numbers, and one with them."""
    items = [item("a", START), item("a", START + timedelta(hours=30), download_mbps=90.0,
                                    latency_ms=10.0)][:count]  # fmt: skip
    for split in ("source", "", "room", "event:x"):
        found = answer(table_of(items), Board(split=split, views=EVERY))
        assert all(c.empty or c.parts for c in found.charts)
        assert found.trail.endswith(f"de {count} medições")


def test_one_chart_for_each_group_with_the_same_scale(home: Table) -> None:
    views = tuple(View(chart, "download_mbps", each="room") for chart in REPEATED)
    for chart in answer(home, Board(split="isp", views=views, even=False)).charts:
        assert [p.name for p in chart.parts] == list(home.names("room"))
        assert chart.scale is not None and chart.scale[0] < chart.scale[1]
        assert chart.rows()[0][0] == "Grupo"


def test_what_a_chart_shows_is_what_the_runs_have(home: Table) -> None:
    """The curve of the day against the runs themselves."""
    board = Board(split="isp", even=False, views=(View(Chart.DAY, "latency_ms"),))
    curve = answer(home, board.only("ethernet")).charts[0].parts[0].data.curves[0]  # type: ignore[attr-defined]
    for (hour, value), count in zip(curve.line, curve.counts, strict=True):
        known = sorted(
            v
            for m in home.items
            if m.run.iface_kind is Medium.ETHERNET
            and m.run.isp_name_seen == "Operadora A"
            and m.metrics.local_time.hour == hour
            and (v := m.metrics.latency_ms) is not None
        )
        middle = (known[(len(known) - 1) // 2] + known[len(known) // 2]) / 2
        assert (value, count) == (pytest.approx(middle), len(known))


def test_the_plan_and_the_unit(home: Table) -> None:
    view = View(Chart.DAY, "download_mbps", lines=("plan", "plan80", "value:300", "value:x"),
                in_bytes=True)  # fmt: skip
    board = Board(split="isp", filters=(Filter("isp", ("Operadora A",)),), views=(view,))
    data: Any = answer(home, board).charts[0].data
    assert data.unit == "MB/s"
    assert [v for v, _ in data.lines] == [50.0, 62.5, 300.0]
    assert max(y for _, y in data.curves[0].line) < 80


def test_a_failed_test_does_not_vanish(home: Table) -> None:
    failed = [m for m in home.items if m.run.status is RunStatus.PARTIAL]
    found = answer(home, Board(split="", views=(View(Chart.DAY, "download_mbps"),)))
    assert failed and found.charts[0].failed == len(failed)
    assert all(run_flags.SPEED_TEST_FAILED in m.run.flags for m in failed)


def test_no_line_over_a_day_without_runs() -> None:
    days = (0, 1, 2, 7, 8)
    items = [item("a", START + timedelta(days=d, hours=12), latency_ms=10.0) for d in days]
    data: Any = answer(table_of(items), Board(split="", views=(View(Chart.TIME, "latency_ms"),))
                       ).charts[0].data  # fmt: skip
    steps = [
        b[0] - a[0] for a, b in zip(data.curves[0].line, data.curves[0].line[1:], strict=False)
    ]
    assert [s > data.gap for s in steps] == [False, False, True, False]


def test_before_and_after_an_event() -> None:
    event = Milestone(id="e", at=format_utc(START + timedelta(days=6)), title="Troquei o roteador",
                      created_at=NOW, updated_at=NOW)  # fmt: skip
    items = [
        item("a", START + timedelta(days=d, hours=h), latency_ms=(30.0 if d < 6 else 12.0) + d % 2)
        for d in range(12)
        for h in (9, 21)
    ]
    board = Board(split="event:e", views=(View(Chart.TIME, "latency_ms"), *EVERY))
    found = answer(table_of(items, events=[event]), board)
    assert [s.name for s in found.sides] == ["Antes", "Depois"]
    assert "Depois é melhor em latência" in found.headline
    data: Any = found.charts[0].data
    assert [name for _, name in data.marks] == ["Troquei o roteador"]


def test_inside_the_tests(tmp_path: Any) -> None:
    with Database.open(example.create(tmp_path / "example.db")) as db:
        table = load(db)
        view = View(Chart.WITHIN)
        found = answer(table, Board(split="isp", views=(view,)),
                       samples=lambda ids: speed_samples(db, ids)).charts[0]  # fmt: skip
    data: Any = found.data
    assert sum(c.faint for c in data.curves) == 24 and len(found.rows()[0]) == 5
    assert all(len(c.line) == 10 for c in data.curves)


def test_what_changed_along(home: Table) -> None:
    sides = answer(home, Board(split="medium", even=False)).sides
    causes = {c.name: c for c in explain(sides[0], sides[1], "medium")}
    assert "Placa de rede" in causes and "Cabo ou Wi-Fi" not in causes
    assert "de um lado" in causes["Placa de rede"].sentence
    rooms = answer(home, Board(split="room", even=False)).sides
    assert "Sinal do Wi-Fi" in {c.name for c in explain(rooms[0], rooms[-1], "room")}


# --- as text --------------------------------------------------------------------------------------


def test_panels_survive_as_text(home: Table) -> None:
    for panel in READY:
        board = ready(panel.key, home)
        assert loads(board.dumps()) == board
    view = View(Chart.SCATTER, "jitter_ms", other="signal_dbm", low=1.5, hidden=("line",),
                lines=("value:3",), note="Medi na sala")  # fmt: skip
    board = Board("Meu", split="room", picked=("Sala",), names={"Sala": "Aqui"},
                  colors={"Sala": "#112233"}, even=False, views=(view,),
                  filters=(Filter("hour", ("1",), exclude=True),),
                  sides=(Side("Um", (Filter(TEXT, ("x",)),), "#445566"),))  # fmt: skip
    assert loads(board.dumps()) == board


@pytest.mark.parametrize(
    "text",
    [
        "nada", "[]", '{"format": 9}', '{"split": "password"}', '{"views": [{"chart": "pizza"}]}',
        '{"views": [{"chart": "day", "metric": "__class__"}]}', '{"filters": [{"field": "x"}]}',
        '{"filters": [{"field": "metric:nada", "low": 1}]}', '{"views": {"chart": "day"}}',
        '{"views": [{"chart": "day", "low": "1; DROP"}]}',
        '{"filters": [{"field": "when", "values": ["já"]}]}',
        '{"views": [{"chart": "day", "summary": "soma"}]}', '{"sides": ["a"]}', '{"name": 3}',
    ],
)  # fmt: skip
def test_a_file_that_is_not_a_panel_is_refused(text: str) -> None:
    with pytest.raises(ValueError, match=r".+"):
        loads(text)


def test_a_color_from_a_file_is_only_a_color() -> None:
    board = loads('{"colors": {"a": "red; background: url(x)", "b": "#A1B2C3"}, "views": []}')
    assert board.colors == {"b": "#A1B2C3"}


# --- a year ---------------------------------------------------------------------------------------


def test_a_year_of_runs_answers_quickly() -> None:
    """17,520 runs. The goal is 0.15 s to change a filter; four times that, for a slow computer
    with other tests running."""
    rng = random.Random(7)  # noqa: S311 - any numbers
    template = item("a", START)
    items = []
    for step in range(17_520):
        at = START - timedelta(minutes=30 * step)
        text = format_utc(at)
        run = replace(template.run, id=str(step), started_at=text, scenario_id="ab"[step % 2],
                      iface_kind=rng.choice((Medium.ETHERNET, Medium.WIFI)))  # fmt: skip
        numbers = replace(
            template.metrics, run_id=run.id, scenario_id=run.scenario_id, started_at=text,
            local_time=at, download_mbps=rng.gauss(400, 30), upload_mbps=rng.gauss(200, 9),
            latency_ms=rng.gauss(20, 2), jitter_ms=rng.gauss(3, 0.4), loss_pct=0.0,
        )  # fmt: skip
        items.append(Measured(run, numbers, Seen()))
    table = table_of(items)
    board = ready("free", table)
    answer(table, board)
    began = time.process_time()
    found = answer(table, board.only("ethernet"))
    assert time.process_time() - began < 0.6
    assert found.shown > 8000
    began = time.process_time()
    answer(table, board.only("ethernet").with_view(1, View(Chart.TIME, "jitter_ms")))
    assert time.process_time() - began < 0.4


def test_plain_text() -> None:
    assert plain("Água Quente") == "agua quente"


# --- what is said -------------------------------------------------------------------------------


def _cloud(*rooms: tuple[float, float, int]) -> data.Cloud:
    """``(signal, download, runs)`` of each room, with nothing in common inside one."""
    rng = random.Random(8)  # noqa: S311 - statistics
    groups = [
        (f"Cômodo {i}", i, [(signal + rng.gauss(0, 1), speed + rng.gauss(0, 5), n)
                            for n in range(runs)])
        for i, (signal, speed, runs) in enumerate(rooms)
    ]  # fmt: skip
    return data.Cloud(groups=groups, name_x="Sinal do Wi-Fi", name_y="Download", unit_x="dBm",
                      unit_y="Mbps")  # fmt: skip


def test_the_signal_of_each_room_explains_its_speed() -> None:
    """Inside a room the signal hardly changes: looking only there would hide it, or say the
    opposite."""
    rooms = [(-45.0, 500.0, 12), (-55.0, 450.0, 3), (-66.0, 300.0, 12), (-75.0, 160.0, 2)]
    text = findings._together(_cloud(*rooms))
    assert text == "Sinal do Wi-Fi e download sobem juntos de uma linha para a outra."
    assert "não parecem" in findings._together(_cloud(*rooms[:3]))  # three may be chance
    backwards = [(x, 600 - y, n) for x, y, n in rooms]
    assert findings._together(_cloud(*backwards)) == (
        "De uma linha para a outra, download cai quando sinal do Wi-Fi sobe."
    )
    assert findings._together(_cloud((-60.0, 300.0, 3))) == ""


def _steady(*groups: tuple[str, float, float, int]) -> data.Steady:
    """``(name, score, margin, days)`` of each."""
    return data.Steady([], [
        data.Steady.Group(name, i, score, score - margin, score + margin, 20, days, 0, [])
        for i, (name, score, margin, days) in enumerate(groups)
    ])  # fmt: skip


def test_who_is_steadier_is_only_said_when_it_is_known() -> None:
    sure = findings._steadiest(_steady(("Sala", 95, 2, 9), ("Quarto", 70, 3, 9)))
    assert sure == "Sala é o mais estável; Quarto é o que mais varia."
    unsure = findings._steadiest(_steady(("Sala", 85, 9, 9), ("Quarto", 78, 9, 9)))
    assert unsure == "Sala tem a maior nota, mas a diferença cabe na margem de erro."
    early = findings._steadiest(_steady(("Sala", 95, 2, 2), ("Quarto", 70, 3, 9)))
    assert early.endswith("São poucos dias: ainda pode mudar.")
    assert findings._steadiest(_steady(("Sala", 95, 2, 9), ("Quarto", 93, 2, 9))) == (
        "Todos são parecidos: muito estável."
    )


def test_a_line_with_nothing_in_it_does_not_stop_the_analysis() -> None:
    """Two lines were asked for, and with these filters only one of them has something to say."""
    items = [item("a", START + timedelta(days=n), download_mbps=500.0 + n) for n in range(6)]
    full = Side("Tudo", (), "#123456")
    empty = Side("Cozinha", (Filter("room", ("Cozinha",)),), "#654321")
    alone = answer(table_of(items), Board(sides=(full,), views=EVERY)).headline
    for sides in ((full, empty), (empty, full), (empty, full, empty)):
        found = answer(table_of(items), Board(sides=sides, views=EVERY))
        assert found.headline == alone != "" and found.comparisons == []
    assert answer(table_of(items), Board(sides=(empty, empty), views=EVERY)).headline == ""
