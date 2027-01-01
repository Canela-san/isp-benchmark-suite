"""The charts of the analysis: colors that can be told apart, every chart drawn with a lot, a little
and nothing, and what the mouse finds in them."""

from __future__ import annotations

from collections.abc import Iterator
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest

pytest.importorskip("PySide6")

from PySide6.QtCore import QEvent, QPoint, QPointF, Qt
from PySide6.QtGui import QFontMetricsF, QImage, QMouseEvent, QPainter
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication
from pytestqt.qtbot import QtBot

from ispbench import i18n
from ispbench.domain import Medium
from ispbench.explore import Board, Chart, Table, View, load
from ispbench.explore.answer import Answer, answer
from ispbench.explore.data import Curve, Curves, Steady
from ispbench.explore.sides import COLORS
from ispbench.explore.table import speed_samples
from ispbench.gui import fonts, palette
from ispbench.gui.plots import CurvesPlot, Plot, paper, plot_for
from ispbench.gui.plots.base import log_ticks, nice_ticks, tick_text
from ispbench.gui.plots.curves import time_ticks
from ispbench.gui.theme import DARK, LIGHT, Tokens
from ispbench.storage import Database
from tests.unit.test_explore import START, item, table_of

EVERY = tuple(View(chart) for chart in Chart)


@pytest.fixture(scope="module")
def whole(example_path: Path) -> Iterator[Answer]:
    with Database.open(example_path) as db:
        table = load(db)
        board = Board("Operadoras", split="isp", views=EVERY, even=False)
        yield answer(table, board, samples=lambda ids: speed_samples(db, ids))


def drawn(plot: Plot, width: int = 520) -> QImage:
    """The still layer over a plain background."""
    high = plot.height_at(width)
    plot.resize(width, high)
    image = QImage(width, high, QImage.Format.Format_RGB32)
    image.fill(plot.tokens.surface)
    painter = QPainter(image)
    plot.draw(plot.look(painter), width, high)
    painter.end()
    return image


def ink(image: QImage, background: str) -> int:
    """How many points are not background, one in each nine."""
    plain = QImage(1, 1, QImage.Format.Format_RGB32)
    plain.fill(background)
    empty = plain.pixel(0, 0)
    return sum(
        image.pixel(x, y) != empty
        for x in range(0, image.width(), 3)
        for y in range(0, image.height(), 3)
    )


# --- colors ---------------------------------------------------------------------------------------


@pytest.mark.parametrize("t", [LIGHT, DARK], ids=["light", "dark"])
def test_the_six_colors_can_be_told_apart(t: Tokens) -> None:
    """Also by who is color-blind, and from the background."""
    colors = [palette.shade(t, c) for c in COLORS]
    assert palette.too_close(colors) is None
    assert all(palette.contrast(c, t.surface) >= 3 for c in colors)


def test_colors_that_look_alike_are_noticed() -> None:
    assert palette.too_close(["#0072B2", "#D55E00", "#0074B6"]) == (0, 2)
    # Green and red-brown of the same lightness: only for who has the full color vision.
    assert palette.too_close(["#4C8C2B", "#A8702A"]) == (0, 1)


@pytest.mark.parametrize("t", [LIGHT, DARK], ids=["light", "dark"])
def test_the_worst_hours_stand_out_the_most(t: Tokens) -> None:
    steps = [palette.contrast(palette.bad(t, i / 10), t.surface) for i in range(11)]
    assert steps == sorted(steps) and steps[-1] > 5


# --- axes -----------------------------------------------------------------------------------------


def test_ticks_are_round_numbers() -> None:
    assert nice_ticks(0, 97) == [0, 20, 40, 60, 80]
    assert nice_ticks(9.2, 11.1, 4) == [9.5, 10, 10.5, 11]
    assert nice_ticks(3, 3) == [3]
    assert log_ticks(1, 1000) == [1, 10, 100, 1000]
    assert log_ticks(4, 60) == [5, 10, 20, 50]
    assert tick_text(0.25, 0.25) == "0,25" and tick_text(1500, 500) == "1.500"


@pytest.mark.parametrize("days", [0.2, 1, 3, 12, 45, 200, 900])
def test_time_has_a_few_labels_at_any_distance(days: float) -> None:
    start = START.timestamp()
    ticks = time_ticks(start, start + days * 86_400, 8)
    assert 1 <= len(ticks) <= 10
    assert [t for t, _ in ticks] == sorted({t for t, _ in ticks})


# --- drawing --------------------------------------------------------------------------------------


@pytest.mark.parametrize("t", [LIGHT, DARK], ids=["light", "dark"])
@pytest.mark.parametrize("chart", list(Chart))
def test_each_chart_is_drawn(qtbot: QtBot, whole: Answer, chart: Chart, t: Tokens) -> None:
    found = whole.charts[list(Chart).index(chart)]
    colors = [palette.shade(t, s.color) for s in whole.sides]
    for part in found.parts:
        plot = plot_for(t, part.data, found.view, colors, found.scale)
        qtbot.addWidget(plot)
        for width in (240, 520, 1100):
            assert ink(drawn(plot, width), t.surface) > 60, width


def small(count: int) -> Table:
    return table_of(
        [
            item("a", START + timedelta(hours=31 * i), download_mbps=90.0 + i, latency_ms=9.0 + i,
                 run={"iface_kind": Medium.WIFI, "room": "Sala"})
            for i in range(count)
        ]
    )  # fmt: skip


@pytest.mark.parametrize("count", [1, 2])
def test_one_or_two_runs_are_drawn_too(qtbot: QtBot, count: int) -> None:
    found = answer(small(count), Board(split="", views=EVERY))
    some = 0
    for chart in found.charts:
        for part in chart.parts:
            plot = plot_for(LIGHT, part.data, chart.view, [COLORS[0]], chart.scale)
            qtbot.addWidget(plot)
            assert ink(drawn(plot), LIGHT.surface) > 10, chart.view.chart
            some += 1
    assert some >= 5


def curves(plot_view: View, line: list[tuple[float, float]], axis: str = "time") -> CurvesPlot:
    data = Curves(axis, "Latência", "ms", [Curve("A", 0, line=line, counts=[9] * len(line))],
                  gap=2 * 86_400)  # fmt: skip
    return CurvesPlot(LIGHT, data, plot_view, [COLORS[0]])


def test_an_axis_that_does_not_start_at_zero_says_so(qtbot: QtBot) -> None:
    days = [START.timestamp() + 86_400 * i for i in range(8)]
    line = [(x, 50.0 + i % 2) for i, x in enumerate(days)]
    cut, zero = curves(View(Chart.TIME), line), curves(View(Chart.TIME, axis="zero"), line)
    for plot in (cut, zero):
        qtbot.addWidget(plot)
        drawn(plot)
    assert cut._y[0] > 40 and zero._y[0] == 0
    seen: list[bool] = []
    for plot in (cut, zero):
        plot._cut = lambda look, s=seen: s.append(True)  # type: ignore[method-assign, misc]
        drawn(plot)
    assert seen == [True]


def test_a_peak_among_thousands_of_dots_is_drawn(qtbot: QtBot) -> None:
    start = START.timestamp()
    dots = [(start + 60 * i, 20.0 + i % 3, i) for i in range(20_000)]
    dots[7777] = (dots[7777][0], 400.0, 7777)
    data = Curves("time", "Latência", "ms", [Curve("A", 0, dots=dots)])
    plot = CurvesPlot(LIGHT, data, View(Chart.TIME), [COLORS[0]])
    qtbot.addWidget(plot)
    drawn(plot)
    assert len(plot._dots) < 1300
    assert 7777 in {row for _, _, row, _ in plot._dots}


# --- the mouse ------------------------------------------------------------------------------------


def shown(qtbot: QtBot, plot: Plot, width: int = 600) -> Plot:
    qtbot.addWidget(plot)
    plot.resize(width, plot.height_at(width))
    plot.show()
    QApplication.processEvents()
    plot.grab()
    return plot


def move(plot: Plot, x: float, y: float, button: Qt.MouseButton = Qt.MouseButton.NoButton) -> None:
    place = QPointF(x, y)
    QApplication.sendEvent(
        plot,
        QMouseEvent(QEvent.Type.MouseMove, place, plot.mapToGlobal(place),
                    Qt.MouseButton.NoButton, button, Qt.KeyboardModifier.NoModifier),
    )  # fmt: skip


@pytest.mark.parametrize("chart", list(Chart))
def test_the_mouse_finds_something_in_each_chart(qtbot: QtBot, whole: Answer, chart: Chart) -> None:
    found = whole.charts[list(Chart).index(chart)]
    plot = shown(qtbot, plot_for(LIGHT, found.parts[0].data, found.view, list(COLORS), found.scale))
    spots = []
    for x in range(4, plot.width(), 9):
        for y in range(4, plot.height(), 9):
            if (spot := plot.spot_at(x, y)) is not None:
                spots.append((x, y, spot))
    assert spots, chart
    x, y, spot = spots[len(spots) // 2]
    move(plot, x, y)
    assert plot.spot is not None and plot.spot.lines == spot.lines
    assert spot.lines[0][0] and "<b>" in plot.tip(spot)
    plot.grab()  # with the highlight


def test_names_in_the_balloon_are_not_markup(qtbot: QtBot) -> None:
    named = Curve("<img src=x>", 0, line=[(1.0, 5.0), (2.0, 6.0)], counts=[4, 4])
    data = Curves("hour", "Latência", "ms", [named])
    plot = shown(qtbot, CurvesPlot(LIGHT, data, View(Chart.DAY), [COLORS[0]]))
    spot = plot.spot_at(plot.width() / 2, plot.height() / 2)
    assert spot is not None
    assert "&lt;img" in plot.tip(spot) and "<img" not in plot.tip(spot)


def test_dragging_chooses_a_stretch_and_a_click_opens_a_run(qtbot: QtBot) -> None:
    days = [START.timestamp() + 86_400 * i for i in range(10)]
    data = Curves("time", "Latência", "ms",
                  [Curve("A", 0, dots=[(x, 10.0 + i, i) for i, x in enumerate(days)])])  # fmt: skip
    plot = shown(qtbot, CurvesPlot(LIGHT, data, View(Chart.TIME), [COLORS[0]]))
    assert isinstance(plot, CurvesPlot)
    picked: list[tuple[str, ...]] = []
    opened: list[int] = []
    plot.picked.connect(picked.append)
    plot.row_opened.connect(opened.append)
    middle = plot.height() // 2
    a, b = (QPoint(round(plot.px(days[i])), middle) for i in (2, 5))
    QTest.mousePress(plot, Qt.MouseButton.LeftButton, pos=a)
    move(plot, b.x(), b.y(), Qt.MouseButton.LeftButton)
    QTest.mouseRelease(plot, Qt.MouseButton.LeftButton, pos=b)
    assert len(picked) == 1 and picked[0][0] == "time"
    assert [round((float(v) - days[0]) / 86_400) for v in picked[0][1:]] == [2, 5]
    x, y, row, _ = plot._dots[4]
    move(plot, x, y)
    QTest.mouseClick(plot, Qt.MouseButton.LeftButton, pos=QPoint(round(x), round(y)))
    assert opened == [row] == [4]


def test_coming_closer_and_going_back(qtbot: QtBot) -> None:
    days = [START.timestamp() + 86_400 * i for i in range(30)]
    plot = shown(qtbot, curves(View(Chart.TIME), [(x, 10.0) for x in days]))
    assert isinstance(plot, CurvesPlot)
    told: list[Any] = []
    plot.zoomed.connect(told.append)
    plot.setFocus()
    qtbot.keyClick(plot, Qt.Key.Key_Plus)
    assert plot.stretch is not None
    wide = plot.stretch[1] - plot.stretch[0]
    assert wide < 0.75 * (days[-1] - days[0])
    plot.grab()
    qtbot.keyClick(plot, Qt.Key.Key_Right)
    assert plot.spot is not None and "Latência" not in plot.accessibleDescription()
    assert "10" in plot.accessibleDescription()
    plot.pan(-9)
    assert plot.stretch[0] >= plot._whole()[0]
    qtbot.keyClick(plot, Qt.Key.Key_0)
    assert plot.stretch is None and told[-1] is None


# --- out of the app -------------------------------------------------------------------------------


def test_pictures_and_files(qtbot: QtBot, whole: Answer, tmp_path: Path) -> None:
    chart = whole.charts[1]
    small_, big = (paper.chart_picture(whole, chart, LIGHT, ratio=r) for r in (1, 2))
    assert big.width() == 2 * small_.width() and ink(small_, LIGHT.surface) > 500
    svg = paper.chart_svg(whole, chart, DARK).decode()
    assert svg.count("<svg") == 1 and chart.title in svg
    path = tmp_path / "painel.pdf"
    paper.write_pdf([whole, whole], path, "Relatório")
    data = path.read_bytes()
    assert data.startswith(b"%PDF") and data.count(b"/Type /Page\n") >= 4
    board = paper.board_picture(whole, DARK, ratio=1)
    assert board.width() == 1280 and board.height() > 2500
    assert paper.share_card(whole).size().toTuple() == (1200, 630)


def test_the_web_page_says_what_is_in_it(qtbot: QtBot, whole: Answer) -> None:
    board = whole.board.with_(name="<b>Meu</b>", note="a & b", views=whole.board.views[:2])
    page = paper.page([answer(whole.table, board)])
    assert "&lt;b&gt;Meu&lt;/b&gt;" in page and "<b>Meu</b>" not in page and "a &amp; b" in page
    assert whole.trail in page and "<script" not in page and page.count("<svg") == 2
    assert "http://" not in page.replace("http://www.w3.org", "")


def test_nothing_measured_makes_empty_files(qtbot: QtBot, tmp_path: Path) -> None:
    nothing = answer(
        table_of([]), Board("Vazio", views=EVERY), now=datetime(2026, 1, 1, tzinfo=UTC)
    )
    paper.write_pdf([nothing], tmp_path / "vazio.pdf")
    assert "Vazio" in paper.page([nothing])
    assert paper.share_card(nothing).width() == 1200


def test_the_mouse_over_a_chart_not_drawn_yet_or_with_nothing(qtbot: QtBot, whole: Answer) -> None:
    """A chart is under the mouse as soon as it is made, before the first time it is drawn."""
    nothing = answer(table_of([]), Board("Vazio", views=EVERY))

    def over(plot: Plot) -> None:
        for x in range(0, plot.width(), 90):
            for y in range(0, plot.height(), 40):
                place = QPointF(x, y)
                QApplication.sendEvent(plot, QMouseEvent(
                    QEvent.Type.MouseMove, place, place, Qt.MouseButton.NoButton,
                    Qt.MouseButton.NoButton, Qt.KeyboardModifier.NoModifier,
                ))  # fmt: skip

    for found in (whole, nothing):
        for chart in found.charts:
            for part in chart.parts:
                plot = plot_for(LIGHT, part.data, chart.view, list(COLORS), chart.scale)
                qtbot.addWidget(plot)
                plot.resize(520, plot.height_at(520))
                over(plot)
                assert plot.spot is None
                plot.grab()
                over(plot)


@pytest.fixture
def cut(qapp: QApplication, monkeypatch: pytest.MonkeyPatch) -> Iterator[set[tuple[str, str]]]:
    """What the charts drawn in the test had to shorten, in the letters of the app."""
    found: set[tuple[str, str]] = set()

    class Watched(QFontMetricsF):
        def elidedText(  # noqa: N802 - Qt
            self, text: str, mode: Qt.TextElideMode, width: float, flags: int = 0
        ) -> str:
            shown = super().elidedText(text, mode, width, flags)
            if shown != text:
                found.add((text, shown))
            return shown

    monkeypatch.setattr("ispbench.gui.plots.base.QFontMetricsF", Watched)
    before = qapp.font()
    qapp.setFont(fonts.load() or before)
    yield found
    qapp.setFont(before)


@pytest.mark.parametrize("code", ["pt_BR", "en"])
@pytest.mark.parametrize("runs", [7, 1234])
def test_stability_at_every_width(
    example_path: Path, code: str, runs: int, cut: set[tuple[str, str]]
) -> None:
    """Columns when they fit, one thing under the other when not: never columns too narrow."""
    i18n.set_language(code)
    with Database.open(example_path) as db:
        board = Board("Tudo", split="isp", views=(View(Chart.STABILITY),), even=False)
        (chart,) = answer(load(db), board).charts
    data = chart.parts[0].data
    assert isinstance(data, Steady)
    groups = [replace(g, runs=runs, unsteady=runs - 1) for g in data.groups]
    plot = plot_for(LIGHT, replace(data, groups=groups), chart.view, list(COLORS), chart.scale)
    for width in range(420, 1500, 20):
        drawn(plot, width)
        assert not cut, width


@pytest.mark.parametrize("code", ["pt_BR", "en"])
def test_no_chart_cuts_its_words(example_path: Path, code: str, cut: set[tuple[str, str]]) -> None:
    """In the widths of the app, with the names and the texts of two ISPs and of four rooms."""
    i18n.set_language(code)
    with Database.open(example_path) as db:
        table = load(db)
        for split in ("isp", "room"):
            board = Board("Tudo", split=split, views=EVERY, even=False)
            found = answer(table, board, samples=lambda ids: speed_samples(db, ids))
            for chart in found.charts:
                for part in chart.parts:
                    plot = plot_for(LIGHT, part.data, chart.view, list(COLORS), chart.scale)
                    for width in (540, 1000):
                        drawn(plot, width)
    assert not cut
