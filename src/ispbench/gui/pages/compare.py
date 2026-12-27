"""Comparar: two scenarios side by side, with the conclusion for each metric (3.12)."""

from __future__ import annotations

from functools import partial

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QGridLayout, QHBoxLayout, QVBoxLayout, QWidget

from ispbench import textfmt
from ispbench.analysis.compare import MIN_RUNS, Comparison, Outcome, compare
from ispbench.gui import charts, dialogs, reports
from ispbench.gui.context import AppContext
from ispbench.gui.theme import scenario_color
from ispbench.gui.widgets import (
    Card,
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
from ispbench.i18n import tr
from ispbench.services import Measured, measured, run_verdicts

HELP_OF = {
    "download_mbps": "download",
    "upload_mbps": "upload",
    "latency_ms": "latency",
    "jitter_ms": "jitter",
    "loss_pct": "loss",
    "bufferbloat_ms": "bufferbloat",
    "gateway_ms": "gateway",
    "dns_system_ms": "dns",
    "dns_system_new_ms": "dns",
}


class ComparePage(Page):
    def __init__(self, ctx: AppContext) -> None:
        super().__init__()
        self.ctx = ctx
        self.a = NameCombo()
        self.a.setAccessibleName(tr("Cenário A"))
        self.b = NameCombo()
        self.b.setAccessibleName(tr("Cenário B"))
        self.a.currentIndexChanged.connect(lambda _: self._render())
        self.b.currentIndexChanged.connect(lambda _: self._render())
        self.results = QWidget()
        self.results_layout = QHBoxLayout()

    def refresh(self) -> None:
        for widget in (self.a, self.b):
            widget.setParent(None)
        self.clear()
        t = self.ctx.tokens
        scenarios = self.ctx.db.scenarios.list()
        report = button(
            tr("Gerar relatório"), icon_name="file-text", tokens=t, on_click=self._report
        )
        self.add(
            header(
                tr("Comparar"),
                tr(
                    "Escolha dois cenários. A conclusão leva em conta quantas medições há e o "
                    "quanto elas variam."
                ),
                report,
            )
        )
        if len(scenarios) < 2:
            self.add(
                empty_state(
                    "git-compare-arrows",
                    tr("Crie um segundo cenário para comparar"),
                    tr(
                        "Por exemplo, o mesmo plano por cabo e por Wi-Fi, ou a operadora de "
                        "antes e "
                        "a de agora. Na tela Cenários, “Duplicar” ajuda."
                    ),
                    t,
                )
            )
            self.body.addStretch(1)
            return
        chosen_a, chosen_b = self.a.currentData(), self.b.currentData()
        for combo in (self.a, self.b):
            combo.blockSignals(True)
            combo.clear()
            for scenario in scenarios:
                combo.addItem(scenario.title, scenario.id)
            combo.blockSignals(False)
        self.a.setCurrentIndex(max(0, self.a.findData(chosen_a)))
        index_b = self.b.findData(chosen_b)
        self.b.setCurrentIndex(index_b if index_b >= 0 else 1)
        self.a.setMinimumWidth(260)
        self.b.setMinimumWidth(260)
        self.add(row(label("A", "label"), self.a, label("B", "label"), self.b, None, spacing=10))
        self.results = QWidget()
        self.results_layout = QHBoxLayout(self.results)
        self.add(self.results)
        self.body.addStretch(1)
        self._render()

    def choose(self, first: str, second: str) -> None:
        for combo, scenario_id in ((self.a, first), (self.b, second)):
            combo.setCurrentIndex(max(0, combo.findData(scenario_id)))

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

        db = self.ctx.db
        scenario_a = db.scenarios.get(str(self.a.currentData()))
        scenario_b = db.scenarios.get(str(self.b.currentData()))
        if scenario_a is None or scenario_b is None:
            return
        if scenario_a.id == scenario_b.id:
            inner.addWidget(label(tr("Escolha dois cenários diferentes."), "muted"))
            return
        runs_a = measured(db, scenario_id=scenario_a.id, lan=True)
        runs_b = measured(db, scenario_id=scenario_b.id, lan=True)
        result = compare(
            [m.metrics for m in runs_a],
            [m.metrics for m in runs_b],
            name_a=scenario_a.title,
            name_b=scenario_b.title,
        )
        summary = label(result.summary(scenario_a.title, scenario_b.title), "h3")
        summary.setAccessibleName(summary.text())
        inner.addWidget(summary)
        for warning in (result.period_warning, result.method_warning):
            if warning:
                inner.addWidget(label(warning, "callout"))
        if min(len(runs_a), len(runs_b)) < MIN_RUNS:
            inner.addWidget(
                label(
                    tr(
                        "Para uma conclusão firme, são precisas pelo menos {n} medições de cada "
                        "cenário, de preferência nos mesmos horários."
                    ).format(n=MIN_RUNS),
                    "small",
                )
            )
        color_a = scenario_color(scenario_a.color, 0)
        color_b = scenario_color(scenario_b.color, 1)
        inner.addWidget(self._table(result, scenario_a.title, scenario_b.title, color_a, color_b))
        inner.addWidget(self._uses(runs_a, runs_b, scenario_a.title, scenario_b.title))
        inner.addWidget(
            self._charts(runs_a, runs_b, scenario_a.title, scenario_b.title, color_a, color_b)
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
        for index, item in enumerate(result.metrics, start=2):
            table.addWidget(label(item.label, wrap=False), index, 0)
            table.addWidget(label(textfmt.unit(item.median_a, item.unit), wrap=False), index, 1)
            table.addWidget(label(textfmt.unit(item.median_b, item.unit), wrap=False), index, 2)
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
                    "Valores são medianas por medição. Passe o mouse na conclusão para ver o "
                    "intervalo de confiança."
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
        verdicts_a = (
            run_verdicts([m.metrics for m in runs_a], [m.bundle for m in runs_a]) if runs_a else []
        )
        verdicts_b = (
            run_verdicts([m.metrics for m in runs_b], [m.bundle for m in runs_b]) if runs_b else []
        )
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
        layout.setSpacing(16)
        for metric, unit, title in (
            ("download_mbps", "Mbps", tr("Download")),
            ("latency_ms", "ms", tr("Ping")),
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
            layout.addWidget(card, 1)
        return holder

    def _report(self) -> None:
        db = self.ctx.db
        chosen = [db.scenarios.get(str(c.currentData())) for c in (self.a, self.b) if c.count()]
        scenarios = [s for s in chosen if s is not None]
        if len({s.id for s in scenarios}) < len(scenarios):
            scenarios = scenarios[:1]
        reports.save_report(self, db, scenarios)
