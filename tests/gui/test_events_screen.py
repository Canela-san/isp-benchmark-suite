"""Events in the app: noting one, the mark on the chart, and before and after."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest

pytest.importorskip("PySide6")

from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QApplication, QDialog, QLabel, QPushButton

from ispbench import events
from ispbench.domain import Scenario
from ispbench.gui import dialogs
from ispbench.gui import events as events_ui
from ispbench.gui.charts import LineChart
from ispbench.gui.context import AppContext
from ispbench.gui.events import EventDialog, EventsDialog
from ispbench.gui.main_window import MainWindow
from tests.gui.conftest import settle

pytestmark = pytest.mark.gui


def words(widget: QApplication | object) -> str:
    return " | ".join(w.text() for w in widget.findChildren(QLabel))  # type: ignore[attr-defined]


def press(widget: object, name: str) -> None:
    found = [b for b in widget.findChildren(QPushButton) if b.accessibleName() == name]  # type: ignore[attr-defined]
    found[0].click()


def test_noting_one(
    window: MainWindow, ctx: AppContext, two_scenarios: tuple[Scenario, Scenario]
) -> None:
    ctx.set_active(two_scenarios[1].id)
    dialog = EventDialog(ctx, window)
    assert not dialog.save.isEnabled() and dialog.scope.currentData() == two_scenarios[1].id
    press(dialog, "Troquei o roteador")  # one of the usual ones
    dialog.when.setDateTime(dialog.when.dateTime().addDays(-3))
    dialog.scope.setCurrentIndex(dialog.scope.count() - 1)
    dialog.save.click()
    [event] = ctx.db.milestones.list()
    assert event.title == "Troquei o roteador" and event.scenario_id is None
    assert abs(events.moment(event) - datetime.now(UTC) + timedelta(days=3)) < timedelta(hours=2)
    again = EventDialog(ctx, window, event=event)
    again.title.setText("Roteador novo")
    again.save.click()
    assert [e.title for e in ctx.db.milestones.list()] == ["Roteador novo"]
    chart = window.home.findChildren(LineChart)[0]
    window.home.refresh()
    chart = window.home.findChildren(LineChart)[-1]
    assert [name for _, name in chart.marks] == ["Roteador novo"]
    assert "Roteador novo" in chart.accessibleDescription()


def test_the_list(
    window: MainWindow, ctx: AppContext, two_scenarios: tuple[Scenario, Scenario],
    monkeypatch: pytest.MonkeyPatch,
) -> None:  # fmt: skip
    asked: list[str] = []
    dialog = EventsDialog(ctx, window, asked.append)
    assert "Nenhum ainda" in words(dialog)
    event = events.write(ctx.db, "O técnico veio", datetime.now(UTC), notes="trocou o cabo")
    dialog.fill()
    assert "O técnico veio" in words(dialog) and "trocou o cabo" in words(dialog)
    press(dialog, "Antes e depois")
    assert asked == [event.id]
    monkeypatch.setattr(dialogs, "confirm", lambda *a, **k: True)
    press(dialog, "Apagar O técnico veio")
    assert ctx.db.milestones.list() == []


def test_before_and_after(
    window: MainWindow, ctx: AppContext, two_scenarios: tuple[Scenario, Scenario]
) -> None:
    page = window.compare
    window.show_screen("compare")
    page.open_ready("event")
    settle(window)
    assert "Nenhum evento anotado ainda" in words(page)
    runs = ctx.db.runs.select(scenario_id=two_scenarios[0].id)
    middle = datetime.fromisoformat(runs[len(runs) // 2].started_at)
    event = events.write(ctx.db, "Troquei o roteador", middle + timedelta(seconds=1))
    window._compare_event(event.id)
    settle(window)
    assert page.answer is not None
    assert [s.name for s in page.answer.sides] == ["Antes", "Depois"]
    assert "Falta uma das linhas" not in words(page)
    late = events.write(ctx.db, "Agora há pouco", datetime.now(UTC))
    window._compare_event(late.id)
    settle(window)
    assert "Falta uma das linhas" in words(page)


def test_from_what_the_app_noticed(window: MainWindow, ctx: AppContext) -> None:
    """The dialog opens filled in, with the moment of the run and not of the click."""
    seen: list[tuple[str, int]] = []

    def look() -> None:
        dialog = QApplication.activeModalWidget()
        assert isinstance(dialog, QDialog)
        when = dialog.when.dateTime().toSecsSinceEpoch()  # type: ignore[attr-defined]
        seen.append((dialog.title.text(), when))  # type: ignore[attr-defined]
        dialog.reject()

    QTimer.singleShot(0, look)
    at = "2026-01-02T03:04:05.000Z"
    assert events_ui.note(ctx, window, title="Canal: de 36 para 149", at=at) is None
    assert seen == [("Canal: de 36 para 149", 1767323045)]
