"""What can be done with measurements already made: throw away (and take back), set aside, and move
to another scenario. The history, a result and the home screen all do it through here."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import replace
from functools import partial

from PySide6.QtWidgets import QDialog, QVBoxLayout, QWidget

from ispbench.domain import Medium, Scenario
from ispbench.domain.clock import utc_now
from ispbench.domain.floorplan import Point
from ispbench.gui.context import AppContext
from ispbench.gui.pages.scenario_editor import ScenarioEditor, duplicate
from ispbench.gui.widgets import NameCombo, button, label, row
from ispbench.i18n import tr, trn
from ispbench.services import TRASH_DAYS, move_runs, recheck_marks
from ispbench.services import set_room as set_room_of


def discard(ctx: AppContext, run_ids: Sequence[str]) -> None:
    """To the trash, without asking: it can be undone with a click, there and then or later."""
    ctx.db.runs.discard(run_ids)
    ctx.data_changed.emit()


def discarded_text(count: int) -> str:
    return trn(
        "{n} medição foi para a lixeira e fica lá por {days} dias.",
        "{n} medições foram para a lixeira e ficam lá por {days} dias.",
        count,
    ).format(n=count, days=TRASH_DAYS)


def restore(ctx: AppContext, run_ids: Sequence[str]) -> None:
    ctx.db.runs.restore(run_ids)
    ctx.data_changed.emit()


def throw_away(ctx: AppContext, run_ids: Sequence[str]) -> None:
    """``discard``, saying so and with the way back."""
    ids = list(run_ids)
    discard(ctx, ids)
    ctx.did(discarded_text(len(ids)), partial(restore, ctx, ids))


def set_ignored(ctx: AppContext, run_ids: Sequence[str], ignored: bool) -> None:
    ctx.db.runs.set_ignored(run_ids, ignored)
    ctx.data_changed.emit()


def ignore(ctx: AppContext, run_ids: Sequence[str], ignored: bool) -> None:
    """``set_ignored``, saying so and with the way back."""
    ids = list(run_ids)
    set_ignored(ctx, ids, ignored)
    text = (
        trn(
            "{n} medição não conta mais nas médias nem nas comparações.",
            "{n} medições não contam mais nas médias nem nas comparações.",
            len(ids),
        )
        if ignored
        else trn("{n} medição voltou a contar.", "{n} medições voltaram a contar.", len(ids))
    )
    ctx.did(text.format(n=len(ids)), partial(set_ignored, ctx, ids, not ignored))


def star(ctx: AppContext, run_ids: Sequence[str], starred: bool) -> None:
    ids = list(run_ids)

    def put(on: bool) -> None:
        ctx.db.runs.set_starred(ids, on)
        ctx.data_changed.emit()

    put(starred)
    text = (
        trn("{n} medição nas favoritas.", "{n} medições nas favoritas.", len(ids))
        if starred
        else trn("{n} medição saiu das favoritas.", "{n} medições saíram das favoritas.", len(ids))
    )
    ctx.did(text.format(n=len(ids)), partial(put, not starred))


def put_tag(ctx: AppContext, run_ids: Sequence[str], tag: str, on: bool) -> None:
    """A label on several runs, or off them."""
    runs = [run for i in run_ids if (run := ctx.db.runs.get(i)) is not None]
    before = {run.id: run.tags for run in runs if (tag in run.tags) is not on}
    if not before:
        return

    def put(tags: Mapping[str, Sequence[str]]) -> None:
        ctx.db.runs.set_tags(tags)
        ctx.data_changed.emit()

    put({i: [*(t for t in tags if t != tag), *([tag] if on else [])] for i, tags in before.items()})
    n = len(before)
    text = (
        trn("Etiqueta “{tag}” em {n} medição.", "Etiqueta “{tag}” em {n} medições.", n)
        if on
        else trn("Sem a etiqueta “{tag}”: {n} medição.", "Sem a etiqueta “{tag}”: {n} medições.", n)
    )
    ctx.did(text.format(tag=tag, n=n), partial(put, before))


def accept_every_connection(ctx: AppContext, scenario: Scenario) -> None:
    """From now on the scenario keeps the cable and each Wi-Fi, apart. The runs it has stop being
    marked as "another connection than the one of the scenario"."""
    changed = replace(
        scenario,
        medium=Medium.ANY,
        wifi_standard=None,
        wifi_band_ghz=None,
        updated_at=utc_now(),
    )
    ctx.db.scenarios.update(changed)
    recheck_marks(ctx.db, changed)
    ctx.data_changed.emit()


def new_scenario_from(ctx: AppContext, parent: QWidget, scenario: Scenario) -> Scenario | None:
    """A copy of ``scenario`` for the person to say what is different in it. Saved when accepted."""
    editor = ScenarioEditor(
        ctx.tokens,
        parent,
        duplicate(scenario),
        connected=ctx.connected,
        ask_internet=ctx.may_ask_isp,
        copied=True,
    )
    editor.setWindowTitle(tr("Novo cenário"))
    if editor.exec() != ScenarioEditor.DialogCode.Accepted or editor.result_scenario is None:
        return None
    ctx.db.scenarios.add(editor.result_scenario)
    return editor.result_scenario


class MoveDialog(QDialog):
    """To which scenario: one there already is, or a new one made from the current."""

    def __init__(self, ctx: AppContext, parent: QWidget, count: int, current: Scenario) -> None:
        super().__init__(parent)
        self.ctx = ctx
        self.current = current
        self.chosen: Scenario | None = None
        title = trn("Mover {n} medição", "Mover {n} medições", count).format(n=count)
        self.setWindowTitle(title)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 22, 24, 18)
        layout.setSpacing(14)
        layout.addWidget(label(title, "h3"))
        layout.addWidget(
            label(
                tr("Os números não mudam: só passam a contar no cenário que você escolher."),
                "muted",
            )
        )
        self.combo = NameCombo()
        self.combo.setAccessibleName(tr("Cenário de destino"))
        for scenario in ctx.db.scenarios.list():
            if scenario.id != current.id:
                self.combo.addItem(scenario.title, scenario.id)
        layout.addWidget(self.combo)
        create = button(
            tr("Criar um cenário novo…"),
            icon_name="plus",
            tokens=ctx.tokens,
            on_click=self._create,
        )
        self.accept_button = button(tr("Mover"), "primary", on_click=self._accept)
        self.accept_button.setDefault(True)
        layout.addLayout(
            row(create, None, button(tr("Cancelar"), on_click=self.reject), self.accept_button)
        )
        self.setMinimumWidth(520)

    def _accept(self) -> None:
        self.chosen = self.ctx.db.scenarios.get(str(self.combo.currentData()))
        self.accept()

    def _create(self) -> None:
        self.chosen = new_scenario_from(self.ctx, self, self.current)
        if self.chosen is not None:
            self.accept()


def move(ctx: AppContext, parent: QWidget, run_ids: Sequence[str]) -> Scenario | None:
    """Ask where to and move. Returns the scenario they went to, or ``None``."""
    run = ctx.db.runs.get(run_ids[0]) if run_ids else None
    current = ctx.db.scenarios.get(run.scenario_id) if run is not None else None
    if current is None:
        return None
    if all(s.id == current.id for s in ctx.db.scenarios.list()):
        target = new_scenario_from(ctx, parent, current)  # nowhere else to go yet
    else:
        dialog = MoveDialog(ctx, parent, len(run_ids), current)
        dialog.exec()
        target = dialog.chosen
        dialog.deleteLater()
    if target is None:
        return None
    move_runs(ctx.db, run_ids, target)
    ctx.data_changed.emit()
    return target


Place = tuple[str | None, Point | None, str | None, str | None]
"""A room, a spot, the plan the spot is on and the floor of it."""


def set_room(
    ctx: AppContext, run_ids: Sequence[str], room: str | None, *, spot: Point | None = None,
    plan_id: str | None = None, floor: str | None = None,
) -> dict[str, Place]:  # fmt: skip
    """Say where runs were made. Returns where they were before, for ``put_rooms_back``."""
    runs = [run for i in run_ids if (run := ctx.db.runs.get(i)) is not None]
    before = {run.id: (run.room, run.spot, run.plan_id, run.floor) for run in runs}
    set_room_of(ctx.db, run_ids, room, spot, plan_id, floor)
    ctx.data_changed.emit()
    return before


def put_rooms_back(ctx: AppContext, before: Mapping[str, Place]) -> None:
    for run_id, place in before.items():
        set_room_of(ctx.db, [run_id], *place)
    ctx.data_changed.emit()


def move_back(ctx: AppContext, before: Mapping[str, str]) -> None:
    """Undo a move: each run to the scenario it came from."""
    for scenario_id in set(before.values()):
        scenario = ctx.db.scenarios.get(scenario_id)
        if scenario is not None:
            move_runs(ctx.db, [i for i, s in before.items() if s == scenario_id], scenario)
    ctx.data_changed.emit()


def moved_text(count: int, target: Scenario) -> str:
    return trn(
        "{n} medição passou para “{title}”.", "{n} medições passaram para “{title}”.", count
    ).format(n=count, title=target.title)


__all__ = [
    "MoveDialog",
    "discard",
    "discarded_text",
    "ignore",
    "move",
    "move_back",
    "moved_text",
    "new_scenario_from",
    "put_rooms_back",
    "put_tag",
    "restore",
    "set_ignored",
    "set_room",
    "star",
    "throw_away",
]
