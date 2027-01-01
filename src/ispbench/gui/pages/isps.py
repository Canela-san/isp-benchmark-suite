"""Operadoras: which one is better, whether the plan fits, what changed and how to complain
(docs/adr/0025). The numbers are worked out away from the screen (``ispbench.deciding``)."""

from __future__ import annotations

import re
from collections.abc import Callable
from dataclasses import replace
from functools import partial
from pathlib import Path

from PySide6.QtCore import QSignalBlocker, Signal
from PySide6.QtWidgets import QWidget

from ispbench import complaint, textfmt
from ispbench.analysis.needs import USUAL, fit
from ispbench.deciding import Decider, Found, News, Question, Side, Versus, campaign_for
from ispbench.domain import Contact
from ispbench.domain.clock import parse_utc
from ispbench.gui import dialogs, takeaway
from ispbench.gui.away import Away
from ispbench.gui.context import AppContext
from ispbench.gui.isps import complain, fits, lately, marks, versus, way
from ispbench.gui.lines_bar import Segments
from ispbench.gui.measure import MeasureProcess
from ispbench.gui.reports import save_complaint, save_report
from ispbench.gui.widgets import (
    Card,
    Page,
    button,
    clear_layout,
    column,
    empty_state,
    header,
    label,
)
from ispbench.i18n import N_, tr, using

TABS = (
    ("board", N_("Placar"), "trophy"),
    ("versus", N_("Comparar"), "scale"),
    ("fit", N_("O plano serve?"), "house-wifi"),
    ("news", N_("O que mudou"), "activity"),
    ("way", N_("Caminho"), "route"),
    ("complain", N_("Reclamar"), "megaphone"),
)
ONLY_NUMBERS = ("board", "versus", "fit", "news")
"""What is drawn from the answer alone: until the new one comes, the last stays on the screen."""


class IspsPage(Page):
    compare_requested = Signal(str, str)
    """See the two in the analysis, number by number."""
    measure_requested = Signal()
    open_campaigns = Signal()
    create_scenario = Signal()
    known = Signal(object)
    """A ``Found``, whatever the tab on screen: the home screen shows the next step."""

    def __init__(self, ctx: AppContext) -> None:
        super().__init__()
        self.ctx = ctx
        self.tab = "board"
        self.month = ""
        self.found: Found | None = None
        self.away: Away[Question, Found] = Away(ctx.db_path, Decider().answer, self,
                                                name="isps")  # fmt: skip
        self.away.answered.connect(self._answered)
        self.away.failed.connect(self._failed)
        self.process = MeasureProcess()
        self.process.ended.connect(self._checked)
        t = ctx.tokens
        self.add(header(tr("Operadoras"), tr(
            "O que cada uma entrega, o que custa, e o que fazer quando não entrega."
        )))  # fmt: skip
        self.tabs = Segments(t, tr("O que ver"), [(k, tr(n), i) for k, n, i in TABS], self.tab)
        self.tabs.chosen.connect(self.show_tab)
        self.add(self.tabs)
        self.fit(self.tabs, self._arrange_tabs)
        self.place = QWidget()
        self.inside = column(spacing=16)
        self.place.setLayout(self.inside)
        self.add(self.place)
        self.body.addStretch(1)
        self._shell_fits = len(self._fits)

    def _arrange_tabs(self, room: int) -> None:
        self.tabs.set_short(False)
        self.tabs.set_short(self.tabs.sizeHint().width() > room)

    # --- asking ---------------------------------------------------------------------------------

    def refresh(self) -> None:
        self.ask()
        if self.found is None or self.tab not in ONLY_NUMBERS:
            self._draw()

    def ask(self) -> None:
        config = self.ctx.config
        active = self.ctx.active_scenario()
        pair = (config.pair[0], config.pair[1]) if len(config.pair) == 2 else None
        self.away.ask(Question(active.id if active else None, pair, self.month, config.only))

    def _answered(self, found: Found) -> None:
        self.found = found
        self.known.emit(found)
        self._draw()

    def _failed(self, text: str) -> None:
        self._empty()
        self.inside.addWidget(label(tr("Não deu para fazer as contas."), "h3"))
        self.inside.addWidget(label(text, "muted"))

    def shut_down(self) -> None:
        self.process.blockSignals(True)
        self.process.stop()
        self.away.close()

    # --- drawing --------------------------------------------------------------------------------

    def show_tab(self, key: str) -> None:
        self.tab = key
        with QSignalBlocker(self.tabs.group):
            self.tabs.buttons[key].setChecked(True)
        self._draw()
        self.verticalScrollBar().setValue(0)

    def _empty(self) -> None:
        del self._fits[self._shell_fits :]
        clear_layout(self.inside)

    def _draw(self) -> None:
        self._empty()
        found, t = self.found, self.ctx.tokens
        if not self.ctx.db.scenarios.count():
            self.inside.addWidget(empty_state(
                "scale", tr("Comece criando um cenário"),
                tr("Um cenário é uma operadora numa casa. Com medições, cada uma ganha notas."), t,
                button(tr("Novo cenário"), "primary", on_click=self.create_scenario.emit),
            ))  # fmt: skip
            return
        if found is None:
            self.inside.addWidget(label(tr("Fazendo as contas…"), "muted"))
            return
        draw: Callable[[Found], None] = {
            "board": self._board, "versus": self._versus, "fit": self._fit, "news": self._news,
            "complain": self._complain, "way": self._way,
        }[self.tab]  # fmt: skip
        draw(found)
        self._settled.start()

    def _nothing_measured(self) -> Card:
        return empty_state(
            "gauge", tr("Ainda não há medições"),
            tr("Meça algumas vezes, em dias e horários diferentes, para as contas saírem."),
            self.ctx.tokens,
            button(tr("Testar agora"), "primary", on_click=self.measure_requested.emit),
        )  # fmt: skip

    def _board(self, found: Found) -> None:
        if not any(s.runs for s in found.sides):
            self.inside.addWidget(self._nothing_measured())
            return
        cards = [marks.isp_card(self.ctx, self, found, s) for s in found.sides]
        self.inside.addLayout(self.flow(cards, most=3))
        questions = marks.questions(self.ctx, found, self._liked)
        self.inside.addWidget(questions)
        for each in questions.findChildren(marks.Question):
            self.fold(each.line, inside=44)

    def _liked(self, key: str, value: int) -> None:
        config = self.ctx.config
        self.ctx.save_config(config.with_(likes={**config.likes, key: value}))
        self._draw()

    # --- one against the other ------------------------------------------------------------------

    def _versus(self, found: Found) -> None:
        between = found.versus
        if between is None:
            self.inside.addWidget(empty_state(
                "scale", tr("Falta a outra operadora"),
                tr("Crie um cenário para a operadora que você quer comparar, mesmo que ela esteja "
                   "na casa de outra pessoa: o app prepara um arquivo para medir lá."),
                self.ctx.tokens,
                button(tr("Novo cenário"), "primary", on_click=self.create_scenario.emit),
            ))  # fmt: skip
            return
        pair = between.a.scenario.id, between.b.scenario.id
        self.inside.addWidget(versus.pickers(found, pair, self._pair))
        self.inside.addWidget(versus.step_card(self.ctx, between, self._actions(between)))
        if between.a.runs and between.b.runs:
            self.inside.addWidget(versus.result_card(
                self.ctx, found, between, numbers=partial(self.compare_requested.emit, *pair),
                report=lambda: save_report(self, self.ctx,
                                           [between.a.scenario, between.b.scenario]),
            ))  # fmt: skip
        self.inside.addWidget(versus.checks_card(self.ctx, self, between))
        self.inside.addWidget(versus.money_card(self.ctx, between, lambda side: marks.ask_price(
            self.ctx, self, (between.a, between.b)[side].scenario)))  # fmt: skip

    def _pair(self, a: str, b: str) -> None:
        self.ctx.save_config(self.ctx.config.with_(pair=(a, b)))
        self.ask()

    def _actions(self, between: Versus) -> list[QWidget]:
        """What to do about the next step: here, or in the other home."""
        step, t = between.guide.step, self.ctx.tokens
        if step.kind == "done":
            return []
        side = (between.a, between.b)[max(0, step.side)]
        active = self.ctx.active_scenario()
        here = active is not None and active.id == side.scenario.id
        made: list[QWidget] = []
        if here or step.side < 0:
            made.append(button(tr("Programar medições"), "primary", icon_name="calendar-days",
                               tokens=t, on_click=self.open_campaigns.emit))  # fmt: skip
            made.append(button(tr("Testar agora"), on_click=self.measure_requested.emit))
        away = side if step.side >= 0 else between.b
        if not here:
            made.append(button(tr("Medir na outra casa…"), "primary" if step.side >= 0 else None,
                               icon_name="download", tokens=t,
                               on_click=partial(self.take_away, away, between)))  # fmt: skip
        return made

    def take_away(self, side: Side, between: Versus) -> Path | None:
        """The file for the computer of the other home."""
        text = tr(
            "O app cria um arquivo com o cenário “{title}” e os mesmos horários de medição.\n\n"
            "1. Instale o ISP Bench no computador da outra casa.\n"
            "2. Lá, arraste o arquivo para a janela do app.\n"
            "3. Em Campanhas, ligue a campanha que veio junto. De preferência, por cabo.\n"
            "4. Depois de {n} dias, exporte por Configurações e traga o arquivo de volta: "
            "importe aqui, e as medições entram neste cenário."
        ).format(title=side.name, n=7)
        if not dialogs.confirm(self, tr("Medir na outra casa"), text, tr("Criar o arquivo")):
            return None
        path = takeaway.ask_path(self, tr("Criar o arquivo"), f"medir-{_slug(side.name)}",
                                 [(tr("Arquivo do ISP Bench"), ".ispbench")])  # fmt: skip
        if path is None:
            return None
        from ispbench.exchange.ispbench_file import kit

        other = between.a if side is between.b else between.b
        campaign = campaign_for(self.ctx.db, side.scenario, other.scenario)
        try:
            kit(self.ctx.db, path, side.scenario, campaign)
        except OSError as exc:
            dialogs.inform(self, tr("Não deu para guardar"), str(exc), error=True)
            return None
        self.ctx.say(tr("Guardado em {path}").format(path=path))
        return path

    # --- the plan -------------------------------------------------------------------------------

    def _fit(self, found: Found) -> None:
        side = found.active
        if side is None or found.fit is None:
            self.inside.addWidget(self._nothing_measured())
            return
        needs = dict(side.scenario.needs) or dict(USUAL)
        answer = self.answer = fits.Answer(self.ctx.tokens)
        answer.show_fit(side, found.fit)

        def changed(key: str, count: int) -> None:
            needs[key] = count
            fresh = self.ctx.db.scenarios.get(side.scenario.id)
            if fresh is not None:
                kept = tuple((k, n) for k, n in needs.items())
                self.ctx.db.scenarios.update(replace(fresh, needs=kept))
            answer.show_fit(side, fit(needs, side.runs, plan_down=side.scenario.plan_down_mbps))
            self._settled.start()

        self.inside.addLayout(self.flow(
            [fits.needs_card(self.ctx, needs, changed), answer], most=2, spacing=16
        ))  # fmt: skip

    # --- what changed ---------------------------------------------------------------------------

    def _news(self, found: Found) -> None:
        side, news = found.active, found.news
        if side is None or news is None or news.month is None:
            self.inside.addWidget(self._nothing_measured())
            return
        self.inside.addWidget(label(side.name, "label"))
        today = Card(role="quiet", margins=(22, 14, 22, 14))
        today.add(label(lately.today_text(news.today), "lead"))
        self.inside.addWidget(today)
        self.inside.addWidget(lately.month_card(self.ctx, self, side, news, self._month))
        events = self.ctx.db.milestones.list(side.scenario.id)
        self.inside.addWidget(lately.changes_card(self.ctx, news, events))

    def _month(self, month: str) -> None:
        self.month = month
        self.ask()

    # --- the way --------------------------------------------------------------------------------

    def _way(self, found: Found) -> None:
        side = found.active
        if side is None:
            self.inside.addWidget(self._nothing_measured())
            return
        checks = self.ctx.db.checks.list(side.scenario.id)
        last = checks[0] if checks else None
        self.inside.addWidget(label(side.name, "label"))
        self.inside.addWidget(way.check_card(self.ctx, last, self.process, self.check_network))
        ways = way.ways_card(side, last, found.ways)
        if ways is not None:
            self.inside.addWidget(ways)
        self.inside.addWidget(way.vpn_card(self.ctx, side, found.vpn))

    def check_network(self) -> None:
        """Only when the person asks: it knocks on a few doors of the internet."""
        active = self.ctx.active_scenario()
        if active is None or self.process.running:
            return
        arguments = ["tool", "network", "--scenario", active.id, "--db", str(self.ctx.db_path),
                     "--json"]  # fmt: skip
        self.process.start(arguments + (["--simulate"] if self.ctx.simulate else []))
        self._draw()

    def _checked(self, code: int, errors: str) -> None:
        if code != 0 and errors:
            self.ctx.say(errors.splitlines()[-1].removeprefix("Erro: "))
        if self.tab == "way":
            self._draw()

    # --- complaining ----------------------------------------------------------------------------

    def _complain(self, found: Found) -> None:
        side = found.active
        if side is None:
            self.inside.addWidget(self._nothing_measured())
            return
        news = found.news or News()
        contacts = self.ctx.db.contacts.list(side.scenario.id)
        shown = complaint.evidence(side, news)
        self.inside.addWidget(label(side.name, "label"))
        self.inside.addWidget(complain.evidence_card(
            self.ctx, side, news, shown, contacts,
            report=partial(self._report, side, news, contacts),
        ))  # fmt: skip
        self.inside.addWidget(
            complain.steps_card(self.ctx, complaint.steps(contacts), self.note_contact)
        )
        self.inside.addWidget(complain.diary_card(
            self.ctx, contacts, edit=lambda c: self.note_contact(old=c),
            delete=self._forget_contact, add=self.note_contact,
        ))  # fmt: skip

    def note_contact(self, who: str = "isp", old: Contact | None = None) -> None:
        active = self.ctx.active_scenario()
        if active is not None and complain.ask_contact(self.ctx, self, active.id, old, who):
            self._draw()

    def _forget_contact(self, contact: Contact) -> None:
        self.ctx.db.contacts.delete(contact.id)
        self._draw()

        def back() -> None:
            self.ctx.db.contacts.save(contact)
            self._draw()

        self.ctx.did(tr("Contato apagado"), back)

    def _report(self, side: Side, news: News, contacts: list[Contact]) -> None:
        with using("pt_BR"):  # like all of the report: it is for the ISP and for Anatel
            month = lately.month_name(news.month.month) if news.month else ""
            told = [
                (textfmt.when(parse_utc(c.at).astimezone(), year=True),
                 complaint.who_text(c.who), complaint.channel_text(c.channel), c.protocol,
                 c.notes)
                for c in reversed(contacts)
            ]  # fmt: skip
            letter = complaint.letter(side, news, contacts, month=month)
            weak = complaint.evidence(side, news).weak
        save_complaint(self, self.ctx, side.scenario, letter, weak, told)


def _slug(text: str) -> str:
    return re.sub(r"[^\w-]+", "-", text.casefold()).strip("-")[:40] or "operadora"


__all__ = ["TABS", "IspsPage"]
