"""Cenários: the list in cards, and the actions on each (use, edit, duplicate, archive, delete)."""

from __future__ import annotations

from dataclasses import replace

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import QCheckBox, QHBoxLayout, QLabel, QMenu, QWidget

from ispbench import labels, textfmt
from ispbench.domain import Scenario
from ispbench.domain.clock import utc_now
from ispbench.gui import dialogs
from ispbench.gui.context import AppContext
from ispbench.gui.pages.scenario_editor import ScenarioEditor, duplicate
from ispbench.gui.small_drawings import Spark
from ispbench.gui.theme import scenario_color
from ispbench.gui.widgets import (
    Card,
    Page,
    button,
    column,
    empty_state,
    header,
    label,
    more,
    row,
    tabular,
)
from ispbench.i18n import tr, trn
from ispbench.services import ScenarioInfo, recheck_marks, scenario_infos
from ispbench.usual import Pulse, pulse


def edit_scenario(
    ctx: AppContext, parent: QWidget, scenario: Scenario | None = None
) -> Scenario | None:
    """Open the editor; save and return the scenario, or ``None`` if the person gave up."""
    index = ctx.db.scenarios.count()
    editor = ScenarioEditor(
        ctx.tokens,
        parent,
        scenario,
        color_index=index,
        connected=ctx.connected,
        ask_internet=ctx.may_ask_isp,
    )
    if editor.exec() != ScenarioEditor.DialogCode.Accepted or editor.result_scenario is None:
        return None
    saved = editor.result_scenario
    if scenario is None:
        ctx.db.scenarios.add(saved)
    else:
        ctx.db.scenarios.update(saved)
        recheck_marks(ctx.db, saved)  # it may now be about another connection
    ctx.data_changed.emit()
    return saved


class ScenariosPage(Page):
    test_requested = Signal()

    def __init__(self, ctx: AppContext) -> None:
        super().__init__()
        self.ctx = ctx
        self.show_archived = QCheckBox(tr("Mostrar arquivados"))
        self.show_archived.toggled.connect(lambda _: self.refresh())

    def refresh(self) -> None:
        archived = self.show_archived.isChecked()
        self.show_archived.setParent(None)
        self.clear()
        t = self.ctx.tokens
        new = button(
            tr("Novo cenário"), "primary", icon_name="plus", tokens=t, on_click=self.new_scenario
        )
        self.add(
            header(
                tr("Cenários"),
                tr(
                    "Cada cenário é uma operadora numa casa. Cabo, Wi-Fi e os cômodos ficam no "
                    "mesmo, cada um com os seus números."
                ),
                new,
            )
        )
        infos = scenario_infos(self.ctx.db, include_archived=archived)
        active = self.ctx.active_scenario()
        if not infos:
            self.add(
                empty_state(
                    "layers",
                    tr("Nenhum cenário ainda"),
                    tr("Crie o primeiro para dizer o que está medindo."),
                    t,
                    button(tr("Criar cenário"), "primary", on_click=self.new_scenario),
                )
            )
        else:
            cards = [
                self._card(info, index, active is not None and info.scenario.id == active.id)
                for index, info in enumerate(infos)
            ]
            self.add(self.flow(cards, most=2, spacing=14))
        self.show_archived.setChecked(archived)
        self.add(row(self.show_archived, None))
        self.body.addStretch(1)

    def _card(self, info: ScenarioInfo, index: int, active: bool) -> Card:
        t = self.ctx.tokens
        s = info.scenario
        card = Card(margins=(18, 16, 18, 14))
        card.body.setSpacing(6)
        dot = QLabel()
        color = scenario_color(s.color, index)
        dot.setFixedSize(12, 12)
        dot.setStyleSheet(f"background: {color}; border-radius: 6px;")
        dot.setAccessibleName(tr("Cor do cenário"))
        title = label(s.title, "h3")
        top = QHBoxLayout()
        top.setSpacing(10)
        top.addWidget(dot, 0, Qt.AlignmentFlag.AlignVCenter)
        top.addWidget(title, 1)
        if active:
            top.addWidget(label(tr("Ativo"), "pill-accent", wrap=False))
        if s.archived:
            top.addWidget(label(tr("Arquivado"), "pill", wrap=False))
        card.add(top)
        # What it was really measured through says more than "every connection".
        used = None if s.only_one_medium else " + ".join(info.connections)
        card.add(label(labels.describe(s, used or None), "muted"))
        if s.description:
            card.add(label(s.description, "small"))
        count = trn("{n} medição", "{n} medições", info.runs).format(n=info.runs)
        if info.last_at is not None:
            count += " · " + tr("última {when}").format(when=textfmt.ago(info.last_at.astimezone()))
        card.add(label(count, "small"))
        lately = pulse(self.ctx.db, s.id) if info.runs else None
        if lately is not None and (lately.download_mbps or lately.latency_ms):
            card.add(self._pulse(lately, color))
        card.body.addStretch(1)

        actions = QHBoxLayout()
        actions.setSpacing(8)
        if not active and not s.archived:
            actions.addWidget(
                button(tr("Usar este"), "primary", on_click=lambda: self.ctx.set_active(s.id))
            )
        actions.addWidget(button(tr("Editar"), on_click=lambda: self.edit(s)))
        menu = QMenu()
        menu.addAction(tr("Duplicar"), lambda: self.duplicate(s))
        if s.archived:
            menu.addAction(tr("Desarquivar"), lambda: self.set_archived(s, False))
        else:
            menu.addAction(tr("Arquivar"), lambda: self.set_archived(s, True))
        menu.addSeparator()
        menu.addAction(tr("Excluir…"), lambda: self.delete(s, info.runs))
        actions.addWidget(more(menu, tr("Mais ações para {title}").format(title=s.title), t))
        actions.addStretch(1)
        card.add(actions)
        card.setAccessibleName(f"{s.title}. {labels.describe(s, used or None)}. {count}")
        return card

    def _pulse(self, lately: Pulse, color: str) -> QWidget:
        """The usual numbers, and how the last downloads went."""
        holder = QWidget()
        line = QHBoxLayout(holder)
        line.setContentsMargins(0, 6, 0, 4)
        line.setSpacing(22)
        by = f" · {lately.connection}" if lately.connection else ""
        for name, value in (
            (tr("Download") + by, textfmt.mbps(lately.download_mbps)),
            (tr("Latência"), textfmt.ms(lately.latency_ms)),
        ):
            number = tabular(label(value, "number", wrap=False))
            line.addLayout(column(label(name, "small", wrap=False), number, spacing=1))
        if len(lately.downloads) > 1:
            n = len(lately.downloads)
            name = tr("Os últimos {n} downloads, de {low} a {high}").format(
                n=n, low=textfmt.mbps(min(lately.downloads)),
                high=textfmt.mbps(max(lately.downloads)),
            )  # fmt: skip
            line.addWidget(Spark(color, self.ctx.tokens.surface, lately.downloads, name), 1)
        else:
            line.addStretch(1)
        return holder

    # --- actions --------------------------------------------------------------------------------

    def new_scenario(self) -> None:
        saved = edit_scenario(self.ctx, self)
        if saved is not None and self.ctx.db.scenarios.count() == 1:
            self.ctx.set_active(saved.id)
        self.refresh()

    def edit(self, scenario: Scenario) -> None:
        edit_scenario(self.ctx, self, scenario)
        self.refresh()

    def duplicate(self, scenario: Scenario) -> None:
        copy = duplicate(scenario)
        editor = ScenarioEditor(
            self.ctx.tokens,
            self,
            copy,
            connected=self.ctx.connected,
            ask_internet=self.ctx.may_ask_isp,
            copied=True,
        )
        editor.setWindowTitle(tr("Duplicar cenário"))
        if editor.exec() == ScenarioEditor.DialogCode.Accepted and editor.result_scenario:
            self.ctx.db.scenarios.add(editor.result_scenario)
            self.ctx.data_changed.emit()
        self.refresh()

    def set_archived(self, scenario: Scenario, archived: bool) -> None:
        self.ctx.db.scenarios.update(replace(scenario, archived=archived, updated_at=utc_now()))
        if archived and self.ctx.config.active_scenario == scenario.id:
            self.ctx.set_active(None)
        self.ctx.data_changed.emit()
        self.refresh()

    def _nothing_but_trash(self, scenario: Scenario) -> str:
        thrown = self.ctx.db.runs.trash_count(scenario.id)
        if not thrown:
            return tr("O cenário ainda não tem medições.")
        return trn(
            "O cenário não tem medições, mas há {n} dele na lixeira, que também some.",
            "O cenário não tem medições, mas há {n} dele na lixeira, que também somem.",
            thrown,
        ).format(n=thrown)

    def delete(self, scenario: Scenario, runs: int) -> None:
        if self.ctx.measuring() or self.ctx.going.on:
            dialogs.inform(
                self,
                tr("Uma medição está em andamento"),
                tr("Espere ela terminar, ou cancele, e tente de novo."),
            )
            return
        text = trn(
            "O cenário e a sua {n} medição saem do app. Não dá para desfazer.",
            "O cenário e as suas {n} medições saem do app. Não dá para desfazer.",
            runs,
        ).format(n=runs)
        if runs:
            ok = dialogs.confirm_typed(
                self,
                tr("Excluir “{title}”?").format(title=scenario.title),
                text,
                tr("excluir"),
                tr("Excluir"),
            )
        else:
            ok = dialogs.confirm(
                self,
                tr("Excluir “{title}”?").format(title=scenario.title),
                self._nothing_but_trash(scenario),
                tr("Excluir"),
                destructive=True,
            )
        if not ok:
            return
        self.ctx.unschedule(scenario.id)
        self.ctx.db.scenarios.delete(scenario.id)
        if self.ctx.config.active_scenario == scenario.id:
            self.ctx.set_active(None)
        self.ctx.data_changed.emit()
        self.refresh()
