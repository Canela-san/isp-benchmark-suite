"""Looking at the data from any angle (docs/plano/12-analise-e-graficos.md), without Qt.

An analysis is described by a few choices: which runs (``filters``), who against whom (the sides),
which number, gathered by what, in which chart. The app, the command line and the files they save
all go through ``answer``, so they never disagree.
"""

from ispbench.explore.board import Board, Chart, Side, View
from ispbench.explore.filters import Filter
from ispbench.explore.table import Table, load

__all__ = ["Board", "Chart", "Filter", "Side", "Table", "View", "load"]
