"""Histórico: every run, filterable by scenario, period and state; a row opens its detail."""

from __future__ import annotations

from PySide6.QtCore import QModelIndex, QSortFilterProxyModel, Qt, Signal
from PySide6.QtGui import QKeyEvent, QStandardItem, QStandardItemModel
from PySide6.QtWidgets import QAbstractItemView, QHeaderView, QTableView

from ispbench import textfmt
from ispbench.domain import RunStatus
from ispbench.domain import flags as run_flags
from ispbench.gui import reports
from ispbench.gui.context import AppContext
from ispbench.gui.pages.run import PROFILE_NAMES
from ispbench.gui.widgets import Combo, NameCombo, Page, button, empty_state, header, label, row
from ispbench.i18n import N_, tr, trn
from ispbench.services import measured

PERIODS = ((7, N_("Últimos 7 dias")), (30, N_("Últimos 30 dias")), (90, N_("Últimos 90 dias")),
           (None, N_("Tudo")))  # fmt: skip
STATUS = {
    RunStatus.OK: N_("Concluída"),
    RunStatus.PARTIAL: N_("Em parte"),
    RunStatus.FAILED: N_("Falhou"),
    RunStatus.CANCELLED: N_("Interrompida"),
}
SORT_ROLE = Qt.ItemDataRole.UserRole + 1
RUN_ROLE = Qt.ItemDataRole.UserRole + 2
NUMBERS = (3, 4, 5, 6)
"""Columns of numbers: aligned to the right, header included."""


class _Table(QTableView):
    activated_run = Signal(str)

    def keyPressEvent(self, event: QKeyEvent) -> None:  # noqa: N802 - Qt
        if event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            index = self.currentIndex()
            if index.isValid():
                self.activated_run.emit(str(index.siblingAtColumn(0).data(RUN_ROLE)))
                return
        super().keyPressEvent(event)


class HistoryPage(Page):
    open_run = Signal(str)

    def __init__(self, ctx: AppContext) -> None:
        super().__init__()
        self.ctx = ctx
        self.scenario_filter = NameCombo()
        self.scenario_filter.setAccessibleName(tr("Filtrar por cenário"))
        self.period_filter = Combo()
        self.period_filter.setAccessibleName(tr("Filtrar por período"))
        for days, text in PERIODS:
            self.period_filter.addItem(tr(text), days)
        self.period_filter.setCurrentIndex(1)
        self.model = QStandardItemModel(0, 8, self)
        self.proxy = QSortFilterProxyModel(self)
        self.proxy.setSourceModel(self.model)
        self.proxy.setSortRole(SORT_ROLE)
        self.table = _Table()
        self.table.setModel(self.proxy)
        self.table.setSortingEnabled(True)
        self.table.setAlternatingRowColors(True)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.verticalHeader().hide()
        self.table.setShowGrid(False)
        self.table.setAccessibleName(tr("Medições"))
        self.table.doubleClicked.connect(self._open)
        self.table.activated_run.connect(self.open_run.emit)
        self.table.setMinimumHeight(420)
        self.count = label("", "small")
        self.scenario_filter.currentIndexChanged.connect(lambda _: self._fill())
        self.period_filter.currentIndexChanged.connect(lambda _: self._fill())
        t = self.ctx.tokens
        report = button(
            tr("Gerar relatório"), icon_name="file-text", tokens=t, on_click=self._report
        )
        self.add(
            header(
                tr("Histórico"), tr("Todas as medições. Clique duas vezes para ver uma."), report
            )
        )
        self.add(
            row(
                label(tr("Cenário"), "small"),
                self.scenario_filter,
                label(tr("Período"), "small"),
                self.period_filter,
                None,
                self.count,
            )
        )
        self.empty = empty_state(
            "rotate-ccw-clock",
            tr("Nenhuma medição ainda"),
            tr("Faça um teste na tela Início; ele aparece aqui."),
            t,
        )
        self.add(self.empty)
        self.add(self.table, 1)
        self.body.addStretch(0)

    def refresh(self) -> None:
        chosen = self.scenario_filter.currentData()
        self.scenario_filter.blockSignals(True)
        self.scenario_filter.clear()
        self.scenario_filter.addItem(tr("Todos os cenários"), None)
        for scenario in self.ctx.db.scenarios.list(include_archived=True):
            self.scenario_filter.addItem(scenario.title, scenario.id)
        self.scenario_filter.setCurrentIndex(max(0, self.scenario_filter.findData(chosen)))
        self.scenario_filter.blockSignals(False)
        anything = self.ctx.db.runs.count() > 0
        self.empty.setVisible(not anything)
        self.table.setVisible(anything)
        self._fill()

    def _fill(self) -> None:
        names = {s.id: s.title for s in self.ctx.db.scenarios.list(include_archived=True)}
        items = measured(
            self.ctx.db,
            scenario_id=self.scenario_filter.currentData(),
            days=self.period_filter.currentData(),
            lan=True,
        )
        header_view = self.table.horizontalHeader()
        order = (header_view.sortIndicatorSection(), header_view.sortIndicatorOrder())
        if not 0 <= order[0] < 8 or self.model.columnCount() == 0:
            order = (0, Qt.SortOrder.DescendingOrder)
        # Filled away from the view: with it attached, every row and header re-measures the columns.
        self.table.setModel(None)
        self.model.clear()
        self.model.setHorizontalHeaderLabels(
            [
                tr("Quando"),
                tr("Cenário"),
                tr("Perfil"),
                tr("Download"),
                tr("Upload"),
                tr("Ping"),
                tr("Perda"),
                tr("Situação"),
            ]
        )
        for column in range(self.model.columnCount()):
            side = Qt.AlignmentFlag.AlignRight if column in NUMBERS else Qt.AlignmentFlag.AlignLeft
            self.model.setHeaderData(
                column,
                Qt.Orientation.Horizontal,
                side | Qt.AlignmentFlag.AlignVCenter,
                Qt.ItemDataRole.TextAlignmentRole,
            )
        for item in items:
            m, run = item.metrics, item.run
            notes = [f for f in run.flags if f != run_flags.LEGACY_IMPORT]
            state = tr(STATUS.get(run.status, str(run.status)))
            if notes:
                state += " · " + trn("{n} aviso", "{n} avisos", len(notes)).format(n=len(notes))
            cells = [
                (textfmt.when(m.local_time, year=True), m.started_at),
                (run.title or names.get(run.scenario_id, "—"), names.get(run.scenario_id, "")),
                (tr(PROFILE_NAMES.get(str(run.profile), str(run.profile))), str(run.profile)),
                (textfmt.mbps(m.download_mbps), m.download_mbps or -1.0),
                (textfmt.mbps(m.upload_mbps), m.upload_mbps or -1.0),
                (textfmt.ms(m.latency_ms), m.latency_ms if m.latency_ms is not None else 1e9),
                (textfmt.pct(m.loss_pct), m.loss_pct if m.loss_pct is not None else 1e9),
                (state, state),
            ]
            row_items = []
            for column, (text, key) in enumerate(cells):
                cell = QStandardItem(text)
                cell.setData(key, SORT_ROLE)
                cell.setData(run.id, RUN_ROLE)
                if column in NUMBERS:
                    cell.setTextAlignment(
                        Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter
                    )
                if notes:
                    cell.setToolTip("\n".join(run_flags.describe(f) for f in notes))
                row_items.append(cell)
            self.model.appendRow(row_items)
        self.table.setModel(self.proxy)
        header_view.setSectionResizeMode(QHeaderView.ResizeMode.ResizeToContents)
        header_view.setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        header_view.setMinimumSectionSize(56)
        self.table.sortByColumn(*order)
        self.count.setText(trn("{n} medição", "{n} medições", len(items)).format(n=len(items)))

    def _open(self, index: QModelIndex) -> None:
        self.open_run.emit(str(index.siblingAtColumn(0).data(RUN_ROLE)))

    def _report(self) -> None:
        chosen = self.scenario_filter.currentData()
        scenarios = self.ctx.db.scenarios.list(include_archived=bool(chosen))
        if chosen:
            scenarios = [s for s in scenarios if s.id == chosen]
        reports.save_report(self, self.ctx.db, scenarios[:4])
