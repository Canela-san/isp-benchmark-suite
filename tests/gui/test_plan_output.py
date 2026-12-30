"""The plan and the map away from the app: pictures, paper to scale, the report and the analysis."""

from __future__ import annotations

import re
import subprocess
from pathlib import Path

import pytest

pytest.importorskip("PySide6")

from PySide6.QtGui import QColor, QGuiApplication, QImage
from PySide6.QtWidgets import QApplication, QFileDialog
from pytestqt.qtbot import QtBot

from ispbench.domain import Medium, Scenario
from ispbench.domain import plan_edit as edit
from ispbench.explore.board import Chart
from ispbench.gui import desktop
from ispbench.gui.context import AppContext
from ispbench.gui.main_window import MainWindow
from ispbench.gui.pages.home_map import MapPage
from ispbench.gui.plan import output, showing
from ispbench.gui.plan.report import maps_of
from ispbench.gui.plots.home import HomePlot
from ispbench.reports.html import build
from ispbench.services import measured
from tests.factories import make_scenario
from tests.gui.conftest import settle as settle_analysis
from tests.homes import SWEEP, draw_home, measure_at
from tests.plans import make_plan

pytestmark = pytest.mark.gui


@pytest.fixture
def swept(ctx: AppContext) -> Scenario:
    ctx.db.plans.save(draw_home())
    scenario = make_scenario(title="Claro · Casa", medium=Medium.ANY, plan_id="casa")
    ctx.db.scenarios.add(scenario)
    for bundle in measure_at(scenario, SWEEP):
        ctx.db.runs.add(bundle)
    ctx.set_active(scenario.id)
    return scenario


def shown(window: MainWindow) -> MapPage:
    window.show_screen("map")
    for _ in range(3):
        window.map.colorist.wait()
        QApplication.processEvents()
    return window.map


def test_a_picture_shows_what_the_screen_shows(window: MainWindow, swept: Scenario) -> None:
    page = shown(window)
    (figure,) = page._figures()
    assert figure.title == "Casa" and "Sinal do Wi-Fi" in figure.about
    image = output.picture(figure, ratio=1.0)
    # The color of the point beside the router is on the paper, where the point is.
    size, view, _ = output._measures(figure)
    assert image.size() == size
    strong = image.pixelColor(view.to_screen((1200, 1400)).toPoint())
    weak = image.pixelColor(view.to_screen((9000, 7400)).toPoint())
    assert strong.lightness() > weak.lightness() + 40
    clear = output.picture(figure, clear=True, ratio=1.0)
    assert clear.pixelColor(2, 2).alpha() == 0 and clear.pixelColor(size.width() // 2, 300).alpha()
    # Where the colors of the map end, there is paper: also in SVG, that cuts nothing by itself.
    text = output.svg(figure).decode("utf-8")
    assert text.count("<image") >= 1 and "Claro" not in text


@pytest.mark.parametrize("wide, scale", [(5000, 50), (12_000, 50), (22_000, 75), (39_000, 150)])
def test_the_scale_and_the_sheet(wide: int, scale: int) -> None:
    floor = edit.with_walls(make_plan().floors[0], edit.rectangle((0, 0), (wide, 4000)))
    figure = output.Figure(make_plan(floor), floor.id, "Casa")
    first = output.papers([figure])[0]
    assert first.scale == scale
    assert first.landscape or wide == 5000


def test_a_meter_on_paper_is_a_meter(qtbot: QtBot, tmp_path: Path) -> None:
    """A wall of 4 m at 1:50 has 8 cm on the page."""
    floor = edit.with_walls(make_plan().floors[0], edit.rectangle((0, 0), (4000, 3000)))
    figure = output.Figure(make_plan(floor, title="Casa"), floor.id, "Casa",
                           showing=showing.level("clean"))  # fmt: skip
    paper = next(p for p in output.papers([figure]) if p.scale == 50)
    path = tmp_path / "planta.pdf"
    output.write_pdf([figure, figure], path, paper)
    data = path.read_bytes()
    assert data.startswith(b"%PDF") and len(re.findall(rb"/Type\s*/Page\b", data)) == 2
    try:
        subprocess.run(  # noqa: S603 - a fixed command on our own file
            ["pdftoppm", "-r", "254", "-png", "-f", "1", "-l", "1", str(path),  # noqa: S607
             str(tmp_path / "p")], check=True, timeout=30,
        )  # fmt: skip
    except FileNotFoundError:
        pytest.skip("no pdftoppm here to look at the page")
    page = QImage(str(next(tmp_path.glob("p*.png"))))  # 10 dots for each millimeter
    dark = QColor("#18223A")
    middle = page.height() // 2
    line = [x for x in range(page.width())
            if abs(page.pixelColor(x, middle).lightness() - dark.lightness()) < 25]  # fmt: skip
    # From the outer face to the outer face: 4 m and the thickness of a wall.
    assert max(line) - min(line) == pytest.approx((4000 + 150) / 50 * 10, abs=6)


def test_saving_from_the_menu(
    window: MainWindow, swept: Scenario, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    page = shown(window)
    opened: list[Path] = []
    monkeypatch.setattr(desktop, "open_path", opened.append)
    for name, kind in (("a", "Imagem PNG (*.png)"), ("b.svg", "Desenho SVG (*.svg)")):
        monkeypatch.setattr(QFileDialog, "getSaveFileName",
                            lambda *_, n=name, k=kind: (str(tmp_path / n), k))  # fmt: skip
        page._save_picture()
    monkeypatch.setattr(QFileDialog, "getSaveFileName", lambda *_: (str(tmp_path / "c"), ""))
    page._save_pdf(output.papers(page._figures(every=True))[0])
    assert {p.name for p in tmp_path.iterdir() if p.suffix in (".png", ".svg", ".pdf")} == {
        "a.png", "b.svg", "c.pdf"
    }  # fmt: skip
    window.toast.act.click()
    assert opened == [tmp_path / "c.pdf"]
    page._copy_picture()
    assert not QGuiApplication.clipboard().image().isNull()
    page._fill_menu()
    assert any("PDF" in a.text() for a in page.menu.actions())


def test_the_picture_under_the_drawing_stays_home(window: MainWindow, swept: Scenario) -> None:
    """It may have an address on it, so it is in nothing that leaves."""
    page = shown(window)
    page.edit(True)
    red = QImage(600, 600, QImage.Format.Format_RGB32)
    red.fill(QColor("#ff0000"))
    page._put_backdrop(red)
    (figure,) = page._figures()
    image = output.picture(figure, ratio=0.5)
    colors = {image.pixelColor(x, y).name() for x in range(0, image.width(), 7)
              for y in range(0, image.height(), 7)}  # fmt: skip
    assert not any(QColor(c).hue() == 0 and QColor(c).saturation() > 200 for c in colors)


def test_the_home_in_the_report(ctx: AppContext, swept: Scenario) -> None:
    made = maps_of(ctx.db, swept, measured(ctx.db))
    assert [title for title, _ in made] == ["Sinal do Wi-Fi", "Download"]
    html = build(ctx.db, [swept], maps=lambda s, m: maps_of(ctx.db, s, m))
    assert html.count('<img src="data:image/png;base64,') == 2 and "Mapa da casa" in html
    assert "Mapa da casa" not in build(ctx.db, [swept])  # nobody to draw it


def test_the_home_in_the_analysis(window: MainWindow, ctx: AppContext, swept: Scenario) -> None:
    window.show_screen("compare")
    page = settle_analysis(window)
    page.open_ready("home")
    settle_analysis(window)
    assert page.board is not None
    assert [v.metric for v in page.board.views if v.chart is Chart.HOME] == [
        "signal_dbm", "download_mbps"
    ]  # fmt: skip
    plots = page.findChildren(HomePlot)
    assert len(plots) == 2
    plot = plots[0]
    assert len(plot.home.dots) == len(SWEEP) and len(plot.home.rooms) == 5
    assert not plot.grab().isNull()
    at = plot._view.to_screen((1200, 2200))
    spot = plot.spot_at(at.x(), at.y())
    assert spot is not None and spot.title == "Sala" and "dBm" in spot.lines[0][0]
    head, rows = plot.home.rows()
    assert len(rows) == len(SWEEP) and len(head) == len(rows[0])
