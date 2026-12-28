"""Comparar: two scenarios, or two connections of one (or computers, network cards, networks)
side by side, with the conclusion for each metric (3.12)."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from functools import partial

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QFrame, QGridLayout, QHBoxLayout, QVBoxLayout, QWidget

from ispbench import events, textfmt
from ispbench.analysis.compare import LAN_METRICS, MIN_DAYS, Comparison, Outcome, compare
from ispbench.domain import Medium, Scenario
from ispbench.environment import Trait
from ispbench.gui import charts, dialogs, reports
from ispbench.gui.context import AppContext
from ispbench.gui.events import note as note_event
from ispbench.gui.theme import SCENARIO_COLORS, scenario_color
from ispbench.gui.widgets import (
    Card,
    Combo,
    MediumPicker,
    NameCombo,
    Page,
    button,
    clear_layout,
    empty_state,
    header,
    label,
    level_badge,
    link,
    row,
)
from ispbench.i18n import N_, tr
from ispbench.services import (
    ONLY,
    Measured,
    by_medium,
    connections,
    measured,
    run_verdicts,
    scenes,
    sides,
)

HELP_OF = {
    "download_mbps": "download",
    "upload_mbps": "upload",
    "latency_ms": "latency",
    "jitter_ms": "jitter",
    "loss_pct": "loss",
    "bufferbloat_ms": "bufferbloat",
    "micro_per_min": "micro",
    "gateway_ms": "gateway",
    "dns_system_ms": "dns",
    "dns_system_new_ms": "dns",
}


EVENT = "event"
BY = (
    (None, N_("Cenários")),
    (Trait.COMPUTER, N_("Computadores")),
    (Trait.ADAPTER, N_("Placas de rede")),
    (Trait.CONNECTION, N_("Conexões")),
    (Trait.NETWORK, N_("Redes")),
    (Trait.ROOM, N_("Cômodos")),
    (EVENT, N_("Antes e depois")),
)
ONLY_ONE = {
    Trait.COMPUTER: N_(
        "Todas as medições são do mesmo computador. Para comparar, meça também em outro e traga as "
        "medições dele com Exportar e Importar, em Configurações."
    ),
    Trait.ADAPTER: N_("Todas as medições usaram a mesma placa de rede."),
    Trait.CONNECTION: N_("Todas as medições usaram o mesmo tipo de conexão."),
    Trait.NETWORK: N_("Todas as medições foram na mesma rede."),
    Trait.ROOM: N_(
        "Todas as medições com cômodo foram no mesmo. Meça em outro, ou diga no Histórico em que "
        "cômodo cada uma foi feita."
    ),
}


@dataclass(frozen=True, slots=True)
class Side:
    """One of the two things compared."""

    key: str
    name: str
    color: str
    runs: list[Measured]
    scenario_id: str | None = None
    connection: str | None = None

    def called(self, other: Side) -> str:
        """Beside another connection of the same scenario, only the connection says something."""
        same = self.scenario_id is not None and self.scenario_id == other.scenario_id
        return self.connection if same and self.connection else self.name


def _colors(scenarios: Sequence[Scenario]) -> list[str]:
    """The color of each scenario; the second connection of the same one takes another."""
    used: list[str] = []
    for index, scenario in enumerate(scenarios):
        color = scenario_color(scenario.color, index)
        if color in used and scenario in scenarios[:index]:
            color = next((c for c in SCENARIO_COLORS if c not in used), color)
        used.append(color)
    return used


class ComparePage(Page):
    def __init__(self, ctx: AppContext) -> None:
        super().__init__()
        self.ctx = ctx
        self.by = Combo()
        self.by.setAccessibleName(tr("O que comparar"))
        for trait, text in BY:
            self.by.addItem(tr(text), None if trait is None else str(trait))
        self._splits: dict[str, events.Split] = {}
        self.within = NameCombo()
        self.within.setAccessibleName(tr("Medições de qual cenário"))
        self.a = NameCombo()
        self.a.setAccessibleName(tr("Primeiro lado"))
        self.b = NameCombo()
        self.b.setAccessibleName(tr("Segundo lado"))
        self._sides: dict[str, Side] = {}
        self.medium = MediumPicker(ctx.tokens)
        self.medium.chosen.connect(self._look_only_at)
        self.by.currentIndexChanged.connect(lambda _: self.refresh())
        self.within.currentIndexChanged.connect(lambda _: self.refresh())
        self.a.currentIndexChanged.connect(lambda _: self._render())
        self.b.currentIndexChanged.connect(lambda _: self._render())
        self.results = QWidget()
        self.results_layout = QHBoxLayout()

    @property
    def trait(self) -> Trait | None:
        value = self.by.currentData()
        return None if value in (None, EVENT) else Trait(value)

    @property
    def _by_event(self) -> bool:
        return bool(self.by.currentData() == EVENT)

    @property
    def _by_scenario(self) -> bool:
        return self.by.currentData() is None

    def refresh(self) -> None:
        kept = (self.by, self.within, self.a, self.b, self.medium)
        for widget in kept:
            widget.setParent(None)
        self.clear()
        t = self.ctx.tokens
        actions = []
        if self._by_scenario:
            actions.append(
                button(
                    tr("Gerar relatório"), icon_name="file-text", tokens=t, on_click=self._report
                )
            )
        self.add(
            header(
                tr("Comparar"),
                tr(
                    "Escolha o que comparar e os dois lados. A conclusão leva em conta em quantos "
                    "dias você mediu e o quanto eles variam."
                ),
                *actions,
            )
        )
        self._fill_within()
        choice = row(label(tr("Comparar"), "label", wrap=False), self.by, spacing=10)
        if not self._by_scenario and self.within.count():
            choice.addWidget(label(tr("de") if self._by_event else tr("em"), "label", wrap=False))
            choice.addWidget(self.within)
        choice.addStretch(1)
        choice.addWidget(self.medium)
        self.add(self.fold(choice))
        self._sides = {side.key: side for side in self._found_sides()}
        if len(self._sides) < 2:
            self.add(self._too_few())
            self.body.addStretch(1)
            return
        chosen_a, chosen_b = self.a.currentData(), self.b.currentData()
        for combo in (self.a, self.b):
            combo.blockSignals(True)
            combo.clear()
            for side in self._sides.values():
                combo.addItem(side.name, side.key)
        self.a.setCurrentIndex(max(0, self._find(self.a, chosen_a)))
        index_b = self._find(self.b, chosen_b)
        self.b.setCurrentIndex(index_b if index_b >= 0 else 1)
        if self.a.currentIndex() == self.b.currentIndex():
            self.b.setCurrentIndex(0 if self.a.currentIndex() else 1)
        for combo in (self.a, self.b):
            combo.blockSignals(False)
            combo.setMinimumWidth(240)
        sides = row(label("A", "label"), self.a, label("B", "label"), self.b, spacing=10)
        sides.setStretch(1, 1)  # names with the scenario and the connection are long
        sides.setStretch(3, 1)
        if self._by_event:
            holder = QWidget()  # there are only two, and always in this order
            holder.setLayout(sides)
            holder.hide()
            self.add(holder)
        else:
            self.add(sides)
        self.results = QWidget()
        self.results_layout = QHBoxLayout(self.results)
        self.add(self.results)
        self.body.addStretch(1)
        self._render()

    @staticmethod
    def _find(combo: NameCombo, wanted: object) -> int:
        """Where a side is now. Looking only at the cable, a scenario stands for its only
        connection, and the other way around."""
        exact = combo.findData(wanted)
        if exact >= 0 or not isinstance(wanted, str):
            return exact
        own = wanted.split("|")[0]
        keys = [str(combo.itemData(i)).split("|")[0] for i in range(combo.count())]
        return keys.index(own) if own in keys else -1

    def _look_only_at(self, medium: str) -> None:
        self.ctx.save_config(self.ctx.config.with_medium(None, medium))
        self.refresh()

    @property
    def _only(self) -> Medium | None:
        only = self.ctx.config.medium(None)
        return Medium(only) if only else None

    def _fill_within(self) -> None:
        chosen = self.within.currentData()
        self.within.blockSignals(True)
        self.within.clear()
        if self._by_event:
            self._fill_events()
            self.within.setCurrentIndex(max(0, self.within.findData(chosen)))
            self.within.blockSignals(False)
            return
        self.within.addItem(tr("Todos os cenários"), None)
        for scenario in self.ctx.db.scenarios.list():
            self.within.addItem(scenario.title, scenario.id)
        self.within.setCurrentIndex(max(0, self.within.findData(chosen)))
        self.within.blockSignals(False)

    def _fill_events(self) -> None:
        """Each event in each scenario it matters to: the newest first."""
        db = self.ctx.db
        scenarios = db.scenarios.list()
        runs = {s.id: measured(db, scenario_id=s.id, medium=self._only) for s in scenarios}
        self._splits = {}
        for event in db.milestones.list():
            for scenario in scenarios:
                if event.scenario_id not in (None, scenario.id) or not runs[scenario.id]:
                    continue
                found = events.split(event, scenario, runs[scenario.id])
                self._splits[found.key] = found
                name = f"{event.title} · {events.when_text(event)}"
                if len(scenarios) > 1:
                    name += f" · {scenario.title}"
                self.within.addItem(name, found.key)

    def _event_sides(self) -> list[Side]:
        found = self._splits.get(str(self.within.currentData()))
        if found is None or not found.before or not found.after:
            return []
        day = textfmt.day(events.moment(found.event).date())
        first, second = scenario_color(None, 0), scenario_color(None, 1)
        return [
            Side("before", tr("Antes de {day}").format(day=day), first, list(found.before)),
            Side("after", tr("Depois de {day}").format(day=day), second, list(found.after)),
        ]

    def choose_event(self, event_id: str) -> None:
        self.by.setCurrentIndex(self.by.findData(EVENT))
        self.refresh()
        mine = [
            i
            for i in range(self.within.count())
            if str(self.within.itemData(i)).split("|")[0] == event_id
        ]
        # Of an event of every scenario, first the one with runs on both sides.
        whole = [i for i in mine if (s := self._splits[self.within.itemData(i)]).before and s.after]
        if mine:
            self.within.setCurrentIndex((whole or mine)[0])

    def _found_sides(self) -> list[Side]:
        """What there is to compare: the scenarios, or the runs gathered by what they share."""
        db, trait, only = self.ctx.db, self.trait, self._only
        self.medium.select(self.ctx.config.medium(None))
        if self._by_event:
            return self._event_sides()
        if trait is None:
            every = [
                side
                for s in db.scenarios.list()
                for side in sides(db, s, lan=True, medium=only)
                if side.items or only is None
            ]
            colors = _colors([side.scenario for side in every])
            return [
                Side(
                    side.key,
                    side.name,
                    color,
                    list(side.items),
                    side.scenario.id,
                    side.connection,
                )
                for side, color in zip(every, colors, strict=True)
            ]
        items = measured(db, scenario_id=self.within.currentData(), lan=True, medium=only)
        if trait is Trait.CONNECTION:
            return [
                Side(c.key, c.name, scenario_color(None, index), list(c.items))
                for index, c in enumerate(connections(items))
                if c.key
            ]
        where = scenes(db, [m.run for m in items])
        groups: dict[str, tuple[str, list[Measured]]] = {}
        for item in items:
            known = where.of(item.run, trait)
            if known is not None:
                groups.setdefault(known[0], (known[1], []))[1].append(item)
        ordered = sorted(groups.items(), key=lambda pair: -len(pair[1][1]))
        return [
            Side(key, name, scenario_color(None, index), runs)
            for index, (key, (name, runs)) in enumerate(ordered)
        ]

    def _event_waits(self) -> Card:
        """No event yet, or one with runs on only one side."""
        t = self.ctx.tokens
        found = self._splits.get(str(self.within.currentData()))
        if found is None:
            return empty_state(
                "flag",
                tr("Nenhum evento anotado ainda"),
                tr(
                    "Trocou o roteador, mudou de plano ou o técnico veio? Anote quando foi, e aqui "
                    "você vê se a internet melhorou."
                ),
                t,
                button(
                    tr("Anotar um evento"), "primary", on_click=lambda: note_event(self.ctx, self)
                ),
            )
        text = (
            tr("Ainda não há medições depois de {when}. Meça por alguns dias e volte aqui.")
            if found.before
            else tr("Não há medições de antes de {when}, então não há com o que comparar.")
        )
        return empty_state(
            "flag",
            tr("Falta um dos lados"),
            text.format(when=events.when_text(found.event)),
            t,
        )

    def _too_few(self) -> Card:
        if self._by_event:
            return self._event_waits()
        t, trait = self.ctx.tokens, self.trait
        if self._only is not None:
            return empty_state(
                "git-compare-arrows",
                tr("Não há dois lados medidos por cabo")
                if self._only is Medium.ETHERNET
                else tr("Não há dois lados medidos por Wi-Fi"),
                tr("Mostre tudo para comparar também com as outras conexões."),
                t,
                button(tr("Mostrar tudo"), on_click=lambda: self._look_only_at("")),
            )
        if trait is None:
            return empty_state(
                "git-compare-arrows",
                tr("Ainda não há dois lados para comparar"),
                tr(
                    "Para comparar cabo e Wi-Fi, meça pelos dois no mesmo cenário: cada conexão "
                    "vira um lado. Para comparar cômodos, escolha Cômodos no alto. Para comparar "
                    "operadoras ou casas, crie um segundo cenário."
                ),
                t,
            )
        if not self._sides and trait is Trait.ROOM:
            return empty_state(
                "git-compare-arrows",
                tr("Ainda não há cômodos para comparar"),
                tr(
                    "Diga em Início, no campo Onde, em que cômodo está antes de medir. As "
                    "medições já feitas ganham um cômodo no Histórico."
                ),
                t,
            )
        if not self._sides:
            return empty_state(
                "git-compare-arrows",
                tr("Ainda não há o que comparar"),
                tr(
                    "As medições daqui para a frente guardam o computador, a placa e a rede. As "
                    "mais antigas não têm esse registro."
                ),
                t,
            )
        return empty_state(
            "git-compare-arrows", tr("Só há um para comparar"), tr(ONLY_ONE[trait]), t
        )

    def choose(self, first: str, second: str) -> None:
        if self._only is not None:  # what was asked for may be the other connection
            self.ctx.save_config(self.ctx.config.with_medium(None, ""))
            self.refresh()
        self.by.setCurrentIndex(0)
        for combo, wanted in ((self.a, first), (self.b, second)):
            keys = [str(combo.itemData(i)) for i in range(combo.count())]
            # A whole scenario stands for the first of its connections.
            found = next((i for i, key in enumerate(keys) if key.split("|")[0] == wanted), 0)
            combo.setCurrentIndex(keys.index(wanted) if wanted in keys else found)

    def choose_rooms(self, scenario_id: str, first: str, second: str) -> None:
        """Two rooms of a scenario, side by side, as they were on the home screen."""
        self.ctx.save_config(self.ctx.config.with_medium(None, self.ctx.config.medium(scenario_id)))
        self.by.setCurrentIndex(self.by.findData(str(Trait.ROOM)))
        self.within.setCurrentIndex(max(0, self.within.findData(scenario_id)))
        for combo, wanted in ((self.a, first), (self.b, second)):
            combo.setCurrentIndex(max(0, combo.findData(wanted)))

    def _render(self) -> None:
        if not self.a.count():
            return
        layout = self.results.layout()
        if layout is None:
            return
        clear_layout(layout)
        column = QWidget()
        inner = QVBoxLayout()
        inner.setContentsMargins(0, 0, 0, 0)
        inner.setSpacing(18)
        column.setLayout(inner)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(column)

        a = self._sides.get(str(self.a.currentData()))
        b = self._sides.get(str(self.b.currentData()))
        if a is None or b is None:
            return
        if a.key == b.key:
            inner.addWidget(label(tr("Escolha dois lados diferentes."), "muted"))
            return
        name_a, name_b = a.called(b), b.called(a)
        result = compare(
            [m.metrics for m in a.runs],
            [m.metrics for m in b.runs],
            name_a=name_a,
            name_b=name_b,
        )
        summary = label(result.summary(name_a, name_b), "h3")
        summary.setAccessibleName(summary.text())
        inner.addWidget(summary)
        for warning in (result.period_warning, result.method_warning, self._mixed(a, b)):
            if warning:
                inner.addWidget(label(warning, "callout"))
        apart = self._different_media(a, b)
        if apart is not None:
            inner.addWidget(apart)
        early = min(result.days_a, result.days_b) < MIN_DAYS
        if early and any(m.metric not in LAN_METRICS for m in result.measured):
            inner.addWidget(
                label(
                    tr(
                        "Medições do mesmo dia se parecem, então o que firma a conclusão são os "
                        "dias: pelo menos {n} de cada lado, de preferência nos mesmos horários."
                    ).format(n=MIN_DAYS),
                    "small",
                )
            )
        inner.addWidget(self._table(result, name_a, name_b, a.color, b.color))
        inner.addWidget(self._uses(a.runs, b.runs, name_a, name_b))
        inner.addWidget(self._charts(a.runs, b.runs, name_a, name_b, a.color, b.color))

    def _different_media(self, a: Side, b: Side) -> QFrame | None:
        """The cable against the Wi-Fi, or both in the same average: the difference may be of the
        Wi-Fi, and not of what is being compared. When there is enough by one of them, a click
        leaves only it."""
        same_home = a.scenario_id is not None and a.scenario_id == b.scenario_id
        if self.trait is Trait.CONNECTION or same_home or self._only is not None:
            return None
        media = [{m.run.iface_kind for m in side.runs} & set(ONLY) for side in (a, b)]
        if not all(media) or len(media[0] | media[1]) < 2:
            return None
        text = (
            tr(
                "Um lado foi medido por cabo e o outro por Wi-Fi. A diferença pode vir do Wi-Fi, e "
                "não do que você quer comparar."
            )
            if not media[0] & media[1]
            else tr(
                "Estes lados juntam medições por cabo e por Wi-Fi. A diferença pode vir de quantas "
                "cada um tem."
            )
        )
        bar = QFrame()
        bar.setProperty("role", "noticeBar")
        line = row(label(text))
        line.setContentsMargins(16, 10, 10, 10)
        line.setStretch(0, 1)
        everything = [
            side.runs
            if not self._by_scenario
            else measured(self.ctx.db, scenario_id=side.scenario_id)
            for side in (a, b)
        ]
        for medium, name in ((Medium.ETHERNET, tr("Usar só cabo")),
                             (Medium.WIFI, tr("Usar só Wi-Fi"))):  # fmt: skip
            if all(by_medium(runs, medium) for runs in everything):
                line.addWidget(button(name, on_click=partial(self._look_only_at, str(medium))))
                break
        bar.setLayout(line)
        return bar

    def _mixed(self, a: Side, b: Side) -> str | None:
        """Two computers measured on two different plans say more about the plans; the cable in
        the living room and the Wi-Fi in the bedroom, about the rooms."""
        places = [{m.run.room for m in side.runs if m.run.room} for side in (a, b)]
        if self.trait is Trait.ROOM:
            links = [{c.key for c in connections(side.runs) if c.key} for side in (a, b)]
            if all(links) and links[0] != links[1]:
                return tr(
                    "Os dois cômodos não foram medidos pelas mesmas conexões. A diferença pode vir "
                    "delas, e não do lugar."
                )
        elif all(places) and places[0] != places[1] and a.scenario_id == b.scenario_id:
            return tr(
                "Os dois lados não foram medidos nos mesmos cômodos. A diferença pode vir do lugar."
            )
        if self.trait is None:
            return None
        scenarios = [{m.run.scenario_id for m in side.runs} for side in (a, b)]
        if scenarios[0] == scenarios[1]:
            return None
        return tr(
            "Os dois lados não têm medições dos mesmos cenários. A diferença pode vir do plano ou "
            "do lugar: escolha um cenário só, se puder."
        )

    def _table(
        self, result: Comparison, name_a: str, name_b: str, color_a: str, color_b: str
    ) -> Card:
        t = self.ctx.tokens
        card = Card()
        table = QGridLayout()
        table.setHorizontalSpacing(18)
        table.setVerticalSpacing(10)
        table.setColumnStretch(3, 1)
        for column, (text, color) in enumerate(
            ((tr("Métrica"), None), (name_a, color_a), (name_b, color_b), (tr("Conclusão"), None))
        ):
            head = label(text, "label", wrap=True)
            if color:
                head.setText(f"<span style='color:{color}'>●</span> {text}")
                head.setTextFormat(Qt.TextFormat.RichText)
            table.addWidget(head, 0, column)
        table.addWidget(label(tr("Medições"), "muted"), 1, 0)
        table.addWidget(label(str(result.n_a), wrap=False), 1, 1)
        table.addWidget(label(str(result.n_b), wrap=False), 1, 2)
        table.addWidget(label(tr("Dias medidos"), "muted"), 2, 0)
        table.addWidget(label(str(result.days_a), wrap=False), 2, 1)
        table.addWidget(label(str(result.days_b), wrap=False), 2, 2)
        for index, item in enumerate(result.metrics, start=3):
            table.addWidget(label(item.label, wrap=False), index, 0)
            table.addWidget(label(textfmt.unit(item.value_a, item.unit), wrap=False), index, 1)
            table.addWidget(label(textfmt.unit(item.value_b, item.unit), wrap=False), index, 2)
            verdict = item.verdict(name_a, name_b)
            color = {
                Outcome.A_BETTER: color_a,
                Outcome.B_BETTER: color_b,
            }.get(item.outcome, t.text_muted)
            symbol = {Outcome.A_BETTER: "▲", Outcome.B_BETTER: "▲", Outcome.SAME: "="}.get(
                item.outcome, "·"
            )
            conclusion = label(
                f"<span style='color:{color}; font-weight:700'>{symbol}</span>&nbsp; {verdict}",
                rich=True,
            )
            conclusion.setToolTip(item.sentence(name_a, name_b))
            conclusion.setAccessibleName(item.sentence(name_a, name_b))
            table.addWidget(conclusion, index, 3)
        card.add(table)
        card.add(
            label(
                tr(
                    "Cada dia conta igual: o valor é a média das medianas de cada dia. Passe o "
                    "mouse na conclusão para ver o intervalo de confiança."
                ),
                "small",
            )
        )
        return card

    def _uses(
        self, runs_a: list[Measured], runs_b: list[Measured], name_a: str, name_b: str
    ) -> Card:
        t = self.ctx.tokens
        card = Card()
        card.add(label(tr("Para que cada um serve"), "h3"))
        verdicts_a = run_verdicts(runs_a) if runs_a else []
        verdicts_b = run_verdicts(runs_b) if runs_b else []
        grid = QGridLayout()
        grid.setHorizontalSpacing(18)
        grid.setVerticalSpacing(8)
        grid.setColumnStretch(0, 1)
        grid.addWidget(label(tr("Uso"), "label"), 0, 0)
        grid.addWidget(label(name_a, "label"), 0, 1)
        grid.addWidget(label(name_b, "label"), 0, 2)
        by_b = {v.rule.id: v for v in verdicts_b}
        rules = verdicts_a or verdicts_b
        for index, verdict in enumerate(rules, start=1):
            other = by_b.get(verdict.rule.id)
            grid.addWidget(label(tr(verdict.rule.label)), index, 0)
            grid.addWidget(level_badge(verdict.level if verdicts_a else None, t), index, 1)
            grid.addWidget(level_badge(other.level if other else None, t), index, 2)
        card.add(grid)
        return card

    def _charts(
        self,
        runs_a: list[Measured],
        runs_b: list[Measured],
        name_a: str,
        name_b: str,
        color_a: str,
        color_b: str,
    ) -> QWidget:
        t = self.ctx.tokens
        holder = QWidget()
        layout = QHBoxLayout(holder)
        layout.setContentsMargins(0, 0, 0, 0)
        cards = []
        for metric, unit, title in (
            ("download_mbps", "Mbps", tr("Download")),
            ("latency_ms", "ms", tr("Latência")),
        ):
            strip = charts.DotStrip(t, unit, title=title)
            strip.set_groups(
                [
                    charts.Group(
                        name_a,
                        color_a,
                        [v for m in runs_a if (v := m.metrics.get(metric)) is not None],
                    ),
                    charts.Group(
                        name_b,
                        color_b,
                        [v for m in runs_b if (v := m.metrics.get(metric)) is not None],
                    ),
                ]
            )
            card = Card()
            card.add(
                row(
                    label(title, "h3"),
                    None,
                    link(
                        tr("Ver como tabela"),
                        partial(dialogs.show_table, self, title, strip),
                    ),
                )
            )
            card.add(strip)
            card.add(label(tr("Cada ponto é uma medição; o traço é a mediana."), "small"))
            cards.append(card)
        layout.addLayout(self.flow(cards, most=2, spacing=16))
        return holder

    def _report(self) -> None:
        db = self.ctx.db
        if len(self._sides) < 2:
            keys = list(self._sides)
        else:
            keys = [str(c.currentData()) for c in (self.a, self.b)]
        ids = [side.scenario_id for key in keys if (side := self._sides.get(key))]
        chosen = [db.scenarios.get(i) for i in ids if i]
        scenarios = list({s.id: s for s in chosen if s is not None}.values())
        reports.save_report(self, db, scenarios)
