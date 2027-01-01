"""The home in the report: one picture for each number and each floor with something measured."""

from __future__ import annotations

import base64
from collections.abc import Callable, Sequence
from functools import partial

from PySide6.QtGui import QImage

from ispbench import homemap
from ispbench.domain import Scenario
from ispbench.gui.plan import output, showing
from ispbench.gui.plan.colorist import Painted, Question, paint
from ispbench.gui.plan.map_panel import HeatLegend, fill_legend
from ispbench.gui.plan.reading import read_painted
from ispbench.gui.theme import LIGHT
from ispbench.homemap import metric_of
from ispbench.i18n import language, using
from ispbench.measured import Measured
from ispbench.storage import Database

SHOWN = ("signal", "download")


def _at_once(draw: Callable[[], QImage]) -> QImage:
    return draw()


def maps_of(
    db: Database, scenario: Scenario, items: Sequence[Measured],
    *, on_window: Callable[[Callable[[], QImage]], QImage] = _at_once,
) -> list[tuple[str, str]]:  # fmt: skip
    """Of the runs of one connection, newest first: what each picture says, and the picture itself
    as an address that needs no other file. ``on_window``: how to have the drawing made by the
    thread of the window, for who works out the rest in another one."""
    plan = db.plans.get(scenario.plan_id)
    if plan is None or plan.empty:
        return []
    found, _ = homemap.places(plan, sorted(items, key=lambda m: m.run.started_at, reverse=True))
    made = []
    for index, floor in enumerate(plan.floors):
        here = [p for p in found if p.floor == floor.id]
        for what in SHOWN:
            metric = metric_of(what)
            if len([p for p in here if p.value(metric) is not None]) < 2:
                continue  # a single place is not a map
            painted = paint(Question(plan, floor.id, tuple(found), what, dark=False))
            title = metric.title
            if len(plan.floors) > 1:
                title = f"{title}, {homemap.floor_name(floor, index)}"
            image = on_window(partial(_picture, painted, title, language()))
            data = base64.b64encode(output.png(image)).decode("ascii")
            made.append((title, f"data:image/png;base64,{data}"))
    return made


def _picture(painted: Painted, title: str, spoken: str) -> QImage:
    plan, floor = painted.question.plan, painted.question.floor
    with using(spoken):
        legend = HeatLegend(LIGHT)
        fill_legend(legend, painted, ())
        figure = output.Figure(plan, floor, title, legend=legend,
                               showing=showing.level("usual", size=1.25),
                               layer=read_painted(painted, (), ("", "")).layer)  # fmt: skip
        return output.picture(figure, ratio=1.6)


__all__ = ["SHOWN", "maps_of"]
