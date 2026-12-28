"""Events of the home: writing one down and the list of all of them."""

from __future__ import annotations

from collections.abc import Callable
from datetime import UTC, datetime
from functools import partial

from PySide6.QtCore import QDateTime, Qt
from PySide6.QtWidgets import (
    QDialog,
    QFormLayout,
    QLineEdit,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from ispbench import events
from ispbench.domain import Milestone, Scenario
from ispbench.domain.clock import parse_utc
from ispbench.gui import dialogs
from ispbench.gui.context import AppContext
from ispbench.gui.widgets import (
    DateBox,
    NameCombo,
    button,
    clear_layout,
    column,
    grid,
    hline,
    label,
    row,
)
from ispbench.i18n import tr

EVERYWHERE = ""
WIDTH = 580


class EventDialog(QDialog):
    """What happened, when, and to which scenario."""

    def __init__(
        self,
        ctx: AppContext,
        parent: QWidget,
        *,
        event: Milestone | None = None,
        scenario: Scenario | None = None,
        title: str = "",
        at: str | None = None,
    ) -> None:
        super().__init__(parent)
        self.ctx = ctx
        self.event_noted: Milestone | None = None
        self.old = event
        name = tr("Mudar o evento") if event else tr("Anotar um evento")
        self.setWindowTitle(name)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 22, 24, 18)
        layout.setSpacing(14)
        layout.addWidget(label(name, "h2"))
        layout.addWidget(
            label(
                tr(
                    "Ele marca os gráficos, e em Comparar você vê como a internet era antes e como "
                    "ficou depois."
                ),
                "muted",
            )
        )
        form = QFormLayout()
        form.setHorizontalSpacing(16)
        form.setVerticalSpacing(10)
        form.setLabelAlignment(Qt.AlignmentFlag.AlignLeft)
        form.setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.ExpandingFieldsGrow)
        self.title = QLineEdit(event.title if event else title)
        self.title.setMaxLength(events.MOST_TITLE)
        self.title.setPlaceholderText(tr("Ex.: troquei o roteador"))
        self.title.setAccessibleName(tr("O que aconteceu"))
        self.title.textChanged.connect(self._look)
        form.addRow(tr("O que aconteceu"), self.title)
        if not self.title.text():
            chips = grid(2, 6)
            chips.setHorizontalSpacing(6)
            for index, usual in enumerate(events.USUAL):
                chip = button(tr(usual), "chip", on_click=partial(self.title.setText, tr(usual)))
                chips.addWidget(chip, index // 2, index % 2)
            form.addRow("", chips)
        self.when = DateBox(ctx.tokens)
        now = QDateTime.currentDateTime()
        self.when.setMaximumDateTime(now)
        known = event.at if event else at
        self.when.setDateTime(
            QDateTime.fromSecsSinceEpoch(round(parse_utc(known).timestamp())) if known else now
        )
        self.when.setAccessibleName(tr("Quando foi"))
        form.addRow(tr("Quando foi"), self.when)
        self.scope = NameCombo()
        self.scope.setMinimumWidth(320)
        self.scope.setAccessibleName(tr("Onde vale"))
        for each in ctx.db.scenarios.list():
            self.scope.addItem(tr("Só em {title}").format(title=each.title), each.id)
        self.scope.addItem(tr("Em todos os cenários"), EVERYWHERE)
        chosen = scenario or ctx.active_scenario()
        where = (event.scenario_id or EVERYWHERE) if event else (chosen.id if chosen else "")
        self.scope.setCurrentIndex(max(0, self.scope.findData(where)))
        form.addRow(tr("Onde vale"), self.scope)
        self.notes = QLineEdit(event.notes if event else "")
        self.notes.setPlaceholderText(tr("Opcional"))
        self.notes.setAccessibleName(tr("Nota"))
        form.addRow(tr("Nota"), self.notes)
        layout.addLayout(form)
        self.problem = label("", "error")
        self.problem.hide()
        layout.addWidget(self.problem)
        layout.addStretch(1)
        self.save = button(tr("Salvar"), "primary", on_click=self._save)
        self.save.setDefault(True)
        layout.addLayout(row(None, button(tr("Cancelar"), on_click=self.reject), self.save))
        self.resize(WIDTH, max(layout.totalHeightForWidth(WIDTH), layout.sizeHint().height()))
        self._look()

    def _look(self) -> None:
        self.save.setEnabled(bool(self.title.text().strip()))

    def _save(self) -> None:
        try:
            self.event_noted = events.write(
                self.ctx.db,
                self.title.text(),
                datetime.fromtimestamp(self.when.dateTime().toSecsSinceEpoch(), UTC),
                scenario_id=self.scope.currentData() or None,
                notes=self.notes.text(),
                old=self.old,
            )
        except ValueError as exc:
            self.problem.setText(str(exc))
            self.problem.show()
            return
        self.accept()


def note(
    ctx: AppContext,
    parent: QWidget,
    *,
    event: Milestone | None = None,
    scenario: Scenario | None = None,
    title: str = "",
    at: str | None = None,
) -> Milestone | None:
    """Ask for it and keep it; the screens draw themselves again with the mark."""
    dialog = EventDialog(ctx, parent, event=event, scenario=scenario, title=title, at=at)
    dialog.exec()
    found = dialog.event_noted
    dialog.deleteLater()
    if found is not None:
        ctx.data_changed.emit()
    return found


class EventsDialog(QDialog):
    """All of them, newest first."""

    def __init__(
        self, ctx: AppContext, parent: QWidget, compare: Callable[[str], None] | None = None
    ) -> None:
        super().__init__(parent)
        self.ctx = ctx
        self.compare = compare
        self.setWindowTitle(tr("Eventos"))
        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 22, 24, 18)
        layout.setSpacing(14)
        layout.addWidget(label(tr("Eventos"), "h2"))
        layout.addWidget(
            label(tr("O que mudou na casa ou na internet, para ler os gráficos depois."), "muted")
        )
        holder = QWidget()
        self.lines = QVBoxLayout(holder)
        self.lines.setContentsMargins(0, 0, 8, 0)
        self.lines.setSpacing(10)
        area = QScrollArea()
        area.setObjectName("plainScroll")
        area.setWidgetResizable(True)
        area.setFrameShape(QScrollArea.Shape.NoFrame)
        area.setWidget(holder)
        layout.addWidget(area, 1)
        add = button(tr("Anotar um evento"), "primary", icon_name="plus", tokens=ctx.tokens,
                     on_click=self._add)  # fmt: skip
        layout.addLayout(row(add, None, button(tr("Fechar"), on_click=self.accept)))
        self.resize(640, 440)
        self.fill()

    def fill(self) -> None:
        clear_layout(self.lines)
        t = self.ctx.tokens
        titles = {s.id: s.title for s in self.ctx.db.scenarios.list(include_archived=True)}
        found = self.ctx.db.milestones.list()
        for index, event in enumerate(found):
            if index:
                self.lines.addWidget(hline())
            where = titles.get(event.scenario_id or "", tr("todos os cenários"))
            words = column(
                label(event.title, "strong"),
                label(" · ".join(x for x in (events.when_text(event), where) if x), "small"),
                spacing=2,
            )
            if event.notes:
                words.addWidget(label(event.notes, "muted"))
            line = row(spacing=6)
            line.addLayout(words, 1)
            if self.compare is not None:
                line.addWidget(
                    button(tr("Antes e depois"), on_click=partial(self._compare, event.id))
                )
            for icon_name, name, act in (
                ("pencil", tr("Mudar {title}"), self._change),
                ("trash-2", tr("Apagar {title}"), self._drop),
            ):
                small = button(
                    "", "ghost", icon_name=icon_name, tokens=t, on_click=partial(act, event)
                )
                small.setAccessibleName(name.format(title=event.title))
                small.setToolTip(name.format(title=event.title))
                small.setFixedWidth(38)
                line.addWidget(small)
            self.lines.addLayout(line)
        if not found:
            self.lines.addWidget(
                label(
                    tr(
                        "Nenhum ainda. Trocou o roteador, mudou de plano ou o técnico veio? Anote: "
                        "daqui a um mês é isso que explica o gráfico."
                    ),
                    "muted",
                )
            )
        self.lines.addStretch(1)

    def _add(self) -> None:
        if note(self.ctx, self) is not None:
            self.fill()

    def _change(self, event: Milestone) -> None:
        if note(self.ctx, self, event=event) is not None:
            self.fill()

    def _drop(self, event: Milestone) -> None:
        if dialogs.confirm(
            self,
            tr("Apagar “{title}”?").format(title=event.title),
            tr("Só a anotação sai. As medições ficam."),
            tr("Apagar"),
            destructive=True,
        ):
            self.ctx.db.milestones.delete(event.id)
            self.ctx.data_changed.emit()
            self.fill()

    def _compare(self, event_id: str) -> None:
        self.accept()
        if self.compare is not None:
            self.compare(event_id)


__all__ = ["EventDialog", "EventsDialog", "note"]
