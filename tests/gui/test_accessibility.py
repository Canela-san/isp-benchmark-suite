"""Accessibility guards: every control a screen reader can reach has a name, and the screens are
reachable from the keyboard (docs/plano/06-aplicativo.md, 6.6)."""

from __future__ import annotations

import pytest

pytest.importorskip("PySide6")

from PySide6.QtCore import Qt
from PySide6.QtGui import QKeySequence
from PySide6.QtWidgets import (
    QAbstractButton,
    QAbstractItemView,
    QAbstractSpinBox,
    QComboBox,
    QLabel,
    QLineEdit,
    QPlainTextEdit,
    QWidget,
)
from pytestqt.qtbot import QtBot

from ispbench.domain import Scenario
from ispbench.gui.context import AppContext
from ispbench.gui.main_window import MainWindow
from ispbench.gui.pages.scenario_editor import ScenarioEditor
from tests.gui.conftest import settle

pytestmark = pytest.mark.gui

CONTROLS = (
    QAbstractButton,
    QComboBox,
    QAbstractSpinBox,
    QLineEdit,
    QPlainTextEdit,
    QAbstractItemView,
)


def unnamed(root: QWidget) -> list[str]:
    """Focusable controls with no text, no accessible name and no label pointing at them."""
    buddies = {id(lb.buddy()) for lb in root.findChildren(QLabel) if lb.buddy() is not None}
    found = []
    for widget in root.findChildren(QWidget):
        if not isinstance(widget, CONTROLS) or not widget.isVisibleTo(root):
            continue
        if widget.focusPolicy() == Qt.FocusPolicy.NoFocus:
            continue
        if isinstance(widget, QLineEdit) and isinstance(
            widget.parent(), (QComboBox, QAbstractSpinBox)
        ):
            continue  # the editor inside a combo or spin box shares its name
        text = widget.text().strip() if isinstance(widget, QAbstractButton) else ""
        if not (widget.accessibleName() or text or id(widget) in buddies):
            found.append(f"{type(widget).__name__} (tooltip {widget.toolTip()!r})")
    return found


def test_every_control_has_a_name(
    qtbot: QtBot, window: MainWindow, ctx: AppContext, two_scenarios: tuple[Scenario, Scenario]
) -> None:
    problems: list[str] = []
    for key in ("home", "outages", "scenarios", "history", "compare", "settings"):
        window.show_screen(key)
        if key == "compare":
            settle(window).adjust(1)
        problems += [f"{key}: {p}" for p in unnamed(window.screens[key])]
    run = ctx.db.runs.select(limit=1)[0]
    for mode in ("result", "diagnosis", "detail"):
        window.open_run(run.id, mode)
        problems += [f"run/{mode}: {p}" for p in unnamed(window.run_page)]
    problems += [f"window: {p}" for p in unnamed(window)]
    editor = ScenarioEditor(ctx.tokens, window, two_scenarios[0])
    qtbot.addWidget(editor)
    editor.show()
    problems += [f"editor: {p}" for p in unnamed(editor)]
    assert not problems


def test_the_assistant_names_its_controls(qtbot: QtBot, window: MainWindow) -> None:
    window.show_wizard(0)
    wizard = window.wizard
    assert wizard is not None
    problems = []
    for step in range(6):
        wizard._go(step)
        problems += [f"step {step}: {p}" for p in unnamed(wizard)]
    assert not problems


def test_screens_have_keyboard_shortcuts(
    qtbot: QtBot, window: MainWindow, two_scenarios: tuple[Scenario, Scenario]
) -> None:
    keys = (
        "home", "map", "campaigns", "outages", "scenarios", "history", "compare", "isps", "lan",
    )  # fmt: skip
    for number, key in [*enumerate(keys, 1), (0, "tools"), (",", "settings")]:
        qtbot.keySequence(window, QKeySequence(f"Ctrl+{number}"))
        assert window.pages.currentWidget() is window.screens[key], key


def test_charts_say_what_they_show(
    window: MainWindow, ctx: AppContext, two_scenarios: tuple[Scenario, Scenario]
) -> None:
    from ispbench.gui import charts

    run = ctx.db.runs.select(limit=1)[0]
    window.open_run(run.id, "result")
    found = window.run_page.findChildren(charts.LineChart)
    window.show_screen("home")
    found += window.home.findChildren(charts.LineChart)
    found += window.home.findChildren(charts.WeekGrid)
    assert found
    for chart in found:
        assert chart.accessibleName(), type(chart).__name__
