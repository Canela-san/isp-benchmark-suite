"""The charts of the analysis, drawn with QPainter: on the screen, in a picture or on paper."""

from __future__ import annotations

from collections.abc import Sequence

from ispbench.explore import data
from ispbench.explore.board import View
from ispbench.gui.plots.base import Look, Plot, Spot, moves, set_motion
from ispbench.gui.plots.cloud import CloudPlot
from ispbench.gui.plots.curves import CurvesPlot
from ispbench.gui.plots.heat import HeatPlot
from ispbench.gui.plots.home import HomePlot
from ispbench.gui.plots.lists import (
    BarsPlot,
    FallsPlot,
    ForestPlot,
    LegsPlot,
    SpreadPlot,
    UsesPlot,
)  # fmt: skip
from ispbench.gui.plots.steady import SteadyPlot
from ispbench.gui.theme import Tokens

KINDS: dict[type, type[Plot]] = {
    data.Curves: CurvesPlot,
    data.Heat: HeatPlot,
    data.Spread: SpreadPlot,
    data.Forest: ForestPlot,
    data.Bars: BarsPlot,
    data.Legs: LegsPlot,
    data.Cloud: CloudPlot,
    data.Falls: FallsPlot,
    data.Uses: UsesPlot,
    data.Steady: SteadyPlot,
    data.Home: HomePlot,
}


def plot_for(
    tokens: Tokens,
    found: data.Data,
    view: View,
    colors: Sequence[str],
    scale: tuple[float, float] | None = None,
) -> Plot:
    return KINDS[type(found)](tokens, found, view, colors, scale)


__all__ = ["CurvesPlot", "Look", "Plot", "Spot", "moves", "plot_for", "set_motion"]
