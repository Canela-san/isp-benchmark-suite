"""What can be done with measurements already made: throw away (and take back), set aside, and move
to another scenario. The history, a result and the home screen all do it through here."""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from dataclasses import replace

from PySide6.QtWidgets import QDialog, QFrame, QHBoxLayout, QLabel, QVBoxLayout, QWidget

from ispbench.domain import Medium, Scenario
from ispbench.domain.clock import utc_now
from ispbench.domain.floorplan import Point
from ispbench.gui import icons
from ispbench.gui.context import AppContext
from ispbench.gui.pages.scenario_editor import ScenarioEditor, duplicate
from ispbench.gui.theme import Tokens
from ispbench.gui.widgets import NameCombo, button, label, row
from ispbench.i18n import tr, trn
from ispbench.services import TRASH_DAYS, move_runs, recheck_marks
from ispbench.services import set_room as set_room_of


class NoticeBar(QFrame):
    """One line that says what just happened, with the way back. It stays until the next action:
    a message that leaves by itself is one that nobody reads in time."""

    def __init__(self, tokens: Tokens) -> None:
        super().__init__()
        self.setProperty("role", "noticeBar")
        self._undo: Callable[[], object] | None = None
        layout = QHBoxLayout(self)
        layout.setContentsMargins(16, 10, 10, 10)
        layout.setSpacing(12)
        self.picture = QLabel()
        self.picture.setPixmap(icons.pixmap("circle-check", tokens.ok, 18))
        self.text = label("")
        self.undo = button(
            tr("Desfazer"), icon_name="undo-2", tokens=tokens, on_click=self._undo_clicked
        )
        close = button("", "ghost", icon_name="x", tokens=tokens, on_click=self.hide)
        close.setAccessibleName(tr("Fechar o aviso"))
        close.setFixedWidth(36)
        layout.addWidget(self.picture)
        layout.addWidget(self.text, 1)
        layout.addWidget(self.undo)
        layout.addWidget(close)
        self.hide()

    def say(self, text: str, undo: Callable[[], object] | None = None) -> None:
        self.text.setText(text)
        self.setAccessibleName(text)
        self._undo = undo
        self.undo.setVisible(undo is not None)
        self.show()

    def _undo_clicked(self) -> None:
        undo, self._undo = self._undo, None
        self.hide()
        if undo is not None:
            undo()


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


def set_ignored(ctx: AppContext, run_ids: Sequence[str], ignored: bool) -> None:
    ctx.db.runs.set_ignored(run_ids, ignored)
    ctx.data_changed.emit()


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


Place = tuple[str | None, Point | None, str | None]
"""A room, a spot and the plan the spot is on."""


def set_room(ctx: AppContext, run_ids: Sequence[str], room: str | None) -> dict[str, Place]:
    """Say where runs were made. Returns where they were before, for ``put_rooms_back``."""
    runs = [run for i in run_ids if (run := ctx.db.runs.get(i)) is not None]
    before = {run.id: (run.room, run.spot, run.plan_id) for run in runs}
    set_room_of(ctx.db, run_ids, room)
    ctx.data_changed.emit()
    return before


def put_rooms_back(ctx: AppContext, before: Mapping[str, Place]) -> None:
    for run_id, (room, spot, plan_id) in before.items():
        set_room_of(ctx.db, [run_id], room, spot, plan_id)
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
    "NoticeBar",
    "discard",
    "discarded_text",
    "move",
    "move_back",
    "moved_text",
    "new_scenario_from",
    "put_rooms_back",
    "restore",
    "set_ignored",
    "set_room",
]
