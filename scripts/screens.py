"""The pictures of the app in the README, on the site and in the app stores, all from the example
data: nothing in them is of anybody.

    uv run python scripts/screens.py            # every picture, in assets/screens/
    uv run python scripts/screens.py map hero   # only these

Each screen comes out in the light and in the dark theme, with round corners and nothing around
them, so that it sits well on any page. ``hero`` is the opening of the README.
"""

from __future__ import annotations

import math
import os
import random
import subprocess
import sys
import tempfile
import time
from collections.abc import Callable
from dataclasses import replace
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "assets" / "screens"
SCALE = 1.6
"""Pixels for each point: sharp on a good screen, and still light to download."""
SIZES = {"now": (940, 700), "game": (940, 700), "outages": (940, 700), "home": (1180, 740)}
"""The ones that stand two by two in the README are smaller, to be read there."""
SHOWN = {"sim": "map", "model": "map", "analysis": "compare", "help": "home", "now": "home",
         "game": "sitting"}  # fmt: skip
CORNER = 14.0
QUALITY = 88
INK, YELLOW = "#18223A", "#FFC21A"
SCENES = ("home", "map", "sim", "isps", "analysis", "help", "model", "outages", "now", "game")


def main() -> None:
    wanted = sys.argv[1:] or [*SCENES, "hero"]
    if wanted[0] == "--one":
        shoot(wanted[1], wanted[2])
        return
    OUT.mkdir(parents=True, exist_ok=True)
    running = [
        # Each in a process of its own: the scale and the theme are of the whole program.
        subprocess.Popen(  # noqa: S603 - this very script
            [sys.executable, __file__, "--one", scene, theme],
            env={**os.environ, "QT_SCALE_FACTOR": str(SCALE), "QT_QPA_PLATFORM": "offscreen",
                 "ISPBENCH_MOTION": "0", "ISPBENCH_SIMULATE": "1"},
        )
        for scene in wanted if scene != "hero"
        for theme in ("light", "dark")
    ]  # fmt: skip
    if [code for process in running if (code := process.wait())]:
        raise SystemExit("some pictures did not come out")
    if "hero" in wanted:
        os.environ["QT_QPA_PLATFORM"] = "offscreen"
        hero()
    for path in sorted(OUT.iterdir()):
        print(f"{path.stat().st_size // 1024:5} KB  {path.relative_to(ROOT)}")


# --- one screen -----------------------------------------------------------------------------------


def shoot(scene: str, theme_name: str) -> None:
    from PySide6.QtCore import QPoint
    from PySide6.QtWidgets import QAbstractButton, QApplication, QLabel

    from ispbench import config, example, i18n
    from ispbench.gui import fonts, news, theme
    from ispbench.gui.chart_card import ChartCard
    from ispbench.gui.context import AppContext
    from ispbench.gui.isps.rulers import Ruler
    from ispbench.gui.main_window import MainWindow
    from ispbench.gui.plan.model_view import ModelView
    from ispbench.gui.plots.curves import CurvesPlot

    with tempfile.TemporaryDirectory() as folder:
        os.environ["ISPBENCH_DATA_DIR"] = folder
        app = QApplication([])
        font = app.font()
        font.setFamily(fonts.load() or font.family())
        app.setFont(font)
        app.setStyle("Fusion")
        tokens = theme.THEMES[theme_name]
        i18n.set_language("pt_BR")
        theme.apply(app, tokens)
        path = example.create(Path(folder) / "example.db")
        choices = config.Config(onboarded=True, updates="no", news_seen=news.VERSION)
        ctx = AppContext(tokens, choices, path)
        newest = next(s for s in ctx.db.scenarios.list() if s.title.startswith("Operadora B"))
        ctx.set_active(newest.id)
        window = MainWindow(ctx)
        window.resize(*SIZES.get(scene, (1280, 800)))
        window.show()

        def settle(seconds: float = 0.5) -> None:
            end = time.monotonic() + seconds
            while time.monotonic() < end:
                app.processEvents()
                time.sleep(0.01)
            for _ in range(4):  # what was drawn again just now shows up a turn later
                app.processEvents()

        def until(ready: Callable[[], object], most: float = 45.0) -> None:
            """The heavy work is done out of the way, and takes what it takes."""
            end = time.monotonic() + most
            while not ready():
                if time.monotonic() > end:
                    raise SystemExit(f"{scene}: it never got ready")
                settle(0.1)
            settle()

        def says(text: str) -> bool:
            page = window.pages.currentWidget()
            return any(text in each.text() for each in page.findChildren(QLabel))

        settle()
        window.show_screen(SHOWN.get(scene, scene))
        dialog = None
        if scene in ("map", "sim", "model"):
            until(lambda: window.map.canvas.map.picture is not None)
            window.map.colorist.wait()
            settle(1.0)
        if scene == "sim":
            window.map.show_mode("sim")
            until(
                lambda: any(
                    b.text().strip() == "Levar para lá" and b.isVisible()
                    for b in window.map.sim.findChildren(QAbstractButton)
                )
            )
        elif scene == "isps":
            until(lambda: window.isps.findChildren(Ruler))
        elif scene == "analysis":
            until(lambda: len(window.compare.findChildren(CurvesPlot)) >= 2)
            window.compare.analyst.wait()
            settle(1.0)
            page = window.compare.page
            first = window.compare.findChildren(ChartCard)[0]
            page.verticalScrollBar().setValue(first.mapTo(page.widget(), QPoint(0, 0)).y() - 28)
        elif scene == "now":
            window.open_run(worst_evening(ctx), "diagnosis")
        elif scene == "game":
            keep_a_game(ctx, newest.id)
            window.sitting.refresh()
            settle()
            for each in window.sitting.findChildren(QAbstractButton):
                if each.text().strip() == "Ver cada travada":
                    each.click()
                    break
        elif scene == "help":
            dialog = window.open_help()
        settle(1.0)
        if scene == "model":
            view = ModelView(tokens)
            view.show_floor(ctx.db.plans.list()[0].floors[0], window.map.canvas.map.picture)
            whole = view.picture(round(1100 * SCALE))
            high = round(whole.width() * 0.66)
            picture = whole.copy(0, (whole.height() - high) // 2, whole.width(), high)
        elif dialog is not None:
            picture = dialog.grab().toImage()
            dialog.close()
        else:
            picture = window.grab().toImage()
        picture.setDevicePixelRatio(1.0)
        save(framed(picture, tokens.border), OUT / f"{scene}-{theme_name}.webp")
        window.shut_down()
        ctx.close()


def worst_evening(ctx) -> str:  # type: ignore[no-untyped-def]
    """A run in which there was something to tell."""
    from ispbench.measured import measured

    found = [m for m in measured(ctx.db, limit=300) if m.run.room == "Cozinha"]
    return str(max(found, key=lambda m: m.metrics.bufferbloat_ms or 0).run.id)


def keep_a_game(ctx, scenario_id: str) -> None:  # type: ignore[no-untyped-def]
    """An hour and a bit of a game, with a weak signal once and the ISP away another time."""
    from datetime import UTC, datetime, timedelta

    from ispbench.analysis.sitting import Kind, Moment, packed
    from ispbench.domain import Session, new_id
    from ispbench.domain.clock import format_utc

    chance = random.Random(4)  # noqa: S311 - a made-up game
    moments = []
    for at in range(4100):
        moment = Moment(at, 2 * chance.uniform(0.8, 1.3), 14 * chance.uniform(0.9, 1.2),
                        9 * chance.uniform(0.9, 1.2), -56.0, 0.2)  # fmt: skip
        if 1250 <= at <= 1262:
            moment = replace(moment, router=170.0, server=190.0, other=185.0, signal=-79.0)
        elif 2900 <= at <= 2909:
            moment = replace(moment, server=None, other=None)
        moments.append(moment)
    now = datetime.now(UTC)
    began, ended = format_utc(now - timedelta(minutes=72)), format_utc(now - timedelta(minutes=4))
    ctx.db.sessions.save(Session(
        id=new_id(), scenario_id=scenario_id, kind="game", started_at=began, ended_at=ended,
        created_at=began, data=packed(moments, Kind.GAME, "São Paulo"),
    ))  # fmt: skip


def framed(picture, edge: str):  # type: ignore[no-untyped-def]
    """With round corners and a thin edge: a white window would melt into a white page."""
    from PySide6.QtCore import QRectF, Qt
    from PySide6.QtGui import QColor, QImage, QPainter, QPainterPath, QPen

    out = QImage(picture.size(), QImage.Format.Format_ARGB32_Premultiplied)
    out.fill(Qt.GlobalColor.transparent)
    painter = QPainter(out)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    half = SCALE / 2
    room = QRectF(out.rect()).adjusted(half, half, -half, -half)
    path = QPainterPath()
    path.addRoundedRect(room, CORNER * SCALE, CORNER * SCALE)
    painter.setClipPath(path)
    painter.drawImage(0, 0, picture)
    painter.setClipping(False)
    painter.setPen(QPen(QColor(edge), SCALE))
    painter.drawPath(path)
    painter.end()
    return out


def save(picture, path: Path) -> None:  # type: ignore[no-untyped-def]
    if not picture.save(str(path), "WEBP", QUALITY):
        raise SystemExit(f"could not write {path}")


# --- the opening of the README --------------------------------------------------------------------


def hero() -> None:
    """The mark, the sentence and the map of the example home, coming up from below."""
    from PySide6.QtCore import QPointF, QRectF, Qt
    from PySide6.QtGui import (
        QColor,
        QFont,
        QFontMetricsF,
        QGuiApplication,
        QImage,
        QPainter,
        QPainterPath,
        QRadialGradient,
    )
    from PySide6.QtSvg import QSvgRenderer

    from ispbench.gui import fonts

    app = QGuiApplication.instance() or QGuiApplication([])
    del app
    family = fonts.load() or "sans-serif"
    wide, high = 2000.0, 1240.0
    out = QImage(round(wide), round(high), QImage.Format.Format_ARGB32_Premultiplied)
    out.fill(Qt.GlobalColor.transparent)
    p = QPainter(out)
    p.setRenderHints(QPainter.RenderHint.Antialiasing | QPainter.RenderHint.SmoothPixmapTransform)
    card = QPainterPath()
    card.addRoundedRect(QRectF(0, 0, wide, high), 44, 44)
    p.setClipPath(card)
    p.fillRect(out.rect(), QColor(INK))
    glow = QRadialGradient(QPointF(wide / 2, high * 0.72), wide * 0.5)
    glow.setColorAt(0, QColor(70, 92, 150, 150))
    glow.setColorAt(1, QColor(70, 92, 150, 0))
    p.fillRect(out.rect(), glow)
    _dots(p, wide, high)

    def write(text: str, size: float, y: float, color: str, weight: QFont.Weight,
              spacing: float = 0.0, x: float | None = None) -> float:  # fmt: skip
        font = QFont(family)
        font.setPixelSize(round(size))
        font.setWeight(weight)
        font.setLetterSpacing(QFont.SpacingType.AbsoluteSpacing, spacing * size)
        width = QFontMetricsF(font).horizontalAdvance(text)
        p.setFont(font)
        p.setPen(QColor(color))
        p.drawText(QPointF((wide - width) / 2 if x is None else x, y), text)
        return width

    mark, gap, size = 92.0, 26.0, 104.0
    font = QFont(family)
    font.setPixelSize(round(size))
    font.setWeight(QFont.Weight.DemiBold)
    font.setLetterSpacing(QFont.SpacingType.AbsoluteSpacing, -0.045 * size)
    name = QFontMetricsF(font).horizontalAdvance("ispbench")
    left = (wide - mark - gap - name) / 2
    icon = QSvgRenderer(str(ROOT / "src/ispbench/gui/resources/icon.svg"))
    icon.render(p, QRectF(left, 92, mark, mark))
    write("ispbench", size, 170, "#FFFFFF", QFont.Weight.DemiBold, -0.045, left + mark + gap)
    write("Descubra o que a sua internet entrega de verdade,", 46, 270, "#FFFFFF",
          QFont.Weight.Medium, -0.012)  # fmt: skip
    write("hora por hora e cômodo por cômodo.", 46, 328, "#C9CFDB", QFont.Weight.Medium, -0.012)

    picture = QImage(str(OUT / "map-light.webp"))
    across = 1560.0
    room = QRectF((wide - across) / 2, 408, across, across * picture.height() / picture.width())
    for step in range(26):  # a soft shadow, without a blur of its own
        grown = room.adjusted(-step * 2.4, 14 - step * 1.4, step * 2.4, step * 2.4)
        shade = QPainterPath()
        shade.addRoundedRect(grown, 30 + step * 2, 30 + step * 2)
        p.fillPath(shade, QColor(4, 8, 20, 9))
    p.drawImage(room, picture)
    p.end()
    save(out, OUT / "hero.webp")


def _dots(p, wide: float, high: float) -> None:  # type: ignore[no-untyped-def]
    """The dots of the brand on both sides, fading towards the middle."""
    from PySide6.QtCore import QPointF, Qt
    from PySide6.QtGui import QColor

    p.setPen(Qt.PenStyle.NoPen)
    step = 50.0
    for column in range(round(wide / step) + 1):
        for line in range(round(high / step) + 1):
            x, y = 26 + column * step, 26 + line * step
            side = abs(x - wide / 2) / (wide / 2)
            if side < 0.52:
                continue
            strong = ((side - 0.52) / 0.48) ** 1.5
            if (column * 5 + line * 3) % 7 == 0:
                strong *= 0.55
            if 5 <= line % 12 <= 7:
                strong *= 0.6 + 0.2 * math.sin(line)
            color = QColor(YELLOW)
            color.setAlphaF(max(0.0, min(1.0, strong * 0.95)))
            p.setBrush(color)
            p.drawEllipse(QPointF(x, y), 7.0, 7.0)


if __name__ == "__main__":
    main()
