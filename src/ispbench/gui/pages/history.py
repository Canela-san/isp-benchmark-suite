"""Histórico: every run, with search and filters; a row opens its detail. Runs are picked here to
be thrown away, set aside or moved, and what was thrown away waits in the trash."""

from __future__ import annotations

import unicodedata
from collections import Counter
from collections.abc import Sequence
from datetime import datetime
from functools import partial

from PySide6.QtCore import (
    QEvent,
    QItemSelection,
    QItemSelectionModel,
    QModelIndex,
    QPersistentModelIndex,
    QPoint,
    QRectF,
    QSortFilterProxyModel,
    Qt,
    Signal,
)
from PySide6.QtGui import (
    QBrush,
    QColor,
    QKeyEvent,
    QMouseEvent,
    QPainter,
    QPen,
    QResizeEvent,
    QStandardItem,
    QStandardItemModel,
)
from PySide6.QtWidgets import (
    QAbstractItemView,
    QCheckBox,
    QGridLayout,
    QHeaderView,
    QLineEdit,
    QMenu,
    QPushButton,
    QStyle,
    QStyledItemDelegate,
    QStyleOptionViewItem,
    QTableView,
    QVBoxLayout,
    QWidget,
)

from ispbench import textfmt
from ispbench.analysis.stability import stability
from ispbench.config import Config
from ispbench.domain import Medium, RunStatus
from ispbench.domain import flags as run_flags
from ispbench.environment import Scene, Trait, connection_of
from ispbench.explore import Filter
from ispbench.explore.table import table_of
from ispbench.gui import dialogs, icons, library, reports
from ispbench.gui.choosers import Chip, Popup
from ispbench.gui.context import AppContext
from ispbench.gui.events import EventsDialog
from ispbench.gui.lines_bar import Segments
from ispbench.gui.pages.run import PROFILE_NAMES
from ispbench.gui.palette import star_color
from ispbench.gui.rooms import ask_room
from ispbench.gui.tags import TagsPopup
from ispbench.gui.theme import Tokens
from ispbench.gui.widgets import (
    Combo,
    Flow,
    MediumPicker,
    NameCombo,
    Page,
    button,
    clear_layout,
    empty_state,
    label,
    link,
    row,
)
from ispbench.i18n import N_, tr, trn
from ispbench.services import (
    TRASH_DAYS,
    Measured,
    by_medium,
    known_rooms,
    measured,
    media_count,
    scenes,
    trash,
)

PERIODS = ((7, N_("Últimos 7 dias")), (30, N_("Últimos 30 dias")), (90, N_("Últimos 90 dias")),
           (None, N_("Qualquer data")))  # fmt: skip
STATUS = {
    RunStatus.OK: N_("Concluída"),
    RunStatus.PARTIAL: N_("Em parte"),
    RunStatus.FAILED: N_("Falhou"),
    RunStatus.CANCELLED: N_("Interrompida"),
}
TRAITS = (
    (Trait.COMPUTER, N_("Computador"), N_("Todos")),
    (Trait.ADAPTER, N_("Placa de rede"), N_("Todas")),
    (Trait.CONNECTION, N_("Conexão"), N_("Todas")),
    (Trait.NETWORK, N_("Rede"), N_("Todas")),
    (Trait.ROOM, N_("Cômodo"), N_("Todos")),
)
STATES = (
    ("", N_("Todas")),
    ("counted", N_("Só as que contam")),
    ("ignored", N_("Desconsideradas")),
    ("bad", N_("Com falha ou interrompidas")),
    ("flagged", N_("Com avisos")),
    ("starred", N_("Favoritas")),
)
UNKNOWN = "?"
"""Runs from before the app looked at the computer, or of a system that did not say."""
SORT_ROLE = Qt.ItemDataRole.UserRole + 1
RUN_ROLE = Qt.ItemDataRole.UserRole + 2
COLUMNS = (
    ("pick", ""),
    ("when", N_("Quando")),
    ("scenario", N_("Cenário")),
    ("link", N_("Conexão")),
    ("room", N_("Cômodo")),
    ("computer", N_("Computador")),
    ("profile", N_("Perfil")),
    ("down", N_("Download")),
    ("up", N_("Upload")),
    ("latency", N_("Latência")),
    ("loss", N_("Perda")),
    ("state", N_("Situação")),
    ("star", N_("Favorita")),
    ("tags", N_("Etiquetas")),
    ("steady", N_("Estabilidade")),
    ("jitter", N_("Jitter")),
    ("bloat", N_("Bufferbloat")),
    ("signal", N_("Sinal")),
    ("channel", N_("Canal")),
    ("rate", N_("Taxa do Wi-Fi")),
    ("port", N_("Porta do cabo")),
    ("isp", N_("Operadora")),
    ("router", N_("Roteador")),
)
"""``(key, name)`` of each, by its place in the model. The order on the screen is another one."""
(PICK, WHEN, SCENARIO, LINK, ROOM, COMPUTER, PROFILE, DOWN, UP, LATENCY, LOSS, STATE, STAR, TAGS,
 STEADY, JITTER, BLOAT, SIGNAL, CHANNEL, RATE, PORT, ISP, ROUTER) = range(len(COLUMNS))  # fmt: skip
KEYS = tuple(key for key, _ in COLUMNS)
NUMBERS = (DOWN, UP, LATENCY, LOSS, STEADY, JITTER, BLOAT, SIGNAL, CHANNEL, RATE, PORT)
"""Columns of numbers: aligned to the right, header included."""
USUAL = ("star", "when", "scenario", "link", "room", "computer", "profile", "down", "up", "latency",
         "loss", "tags", "state")  # fmt: skip
"""What is shown while the person does not choose, as far as it fits and has something to say."""
SETS = (
    ("", N_("Essencial"), ()),
    ("wifi", N_("Wi-Fi"), ("star", "when", "scenario", "room", "link", "signal", "channel", "rate",
                           "down", "up", "latency", "steady", "state")),
    ("all", N_("Completo"), ("star", "when", "scenario", "isp", "link", "room", "down", "up",
                             "latency", "jitter", "loss", "bloat", "steady", "signal", "channel",
                             "rate", "port", "router", "computer", "profile", "tags", "state")),
)  # fmt: skip
"""Ready choices of columns: ``(key, name, columns)``. The first leaves it to the app."""
LEAST_WANTED = (PROFILE, LOSS, TAGS, LATENCY, UP)
"""What leaves the table first when the window is narrow."""
NAME_WIDTH = 150
ONE_LINE = 860
"""Room for the filters side by side."""


def _named(name: str, field: QWidget) -> QWidget:
    """A filter with its name above."""
    holder = QWidget()
    layout = QVBoxLayout(holder)
    layout.setContentsMargins(0, 0, 0, 0)
    layout.setSpacing(4)
    layout.addWidget(label(name, "small"))
    layout.addWidget(field)
    return holder


def _plain(text: str) -> str:
    """Without accents or capitals, so ``agua`` finds ``Água``."""
    decomposed = unicodedata.normalize("NFKD", text.casefold())
    return "".join(c for c in decomposed if not unicodedata.combining(c))


class _PickBox(QStyledItemDelegate):
    """The first column draws a box that is ticked when the row is selected: the selection is the
    only state there is, and the box is what tells people they can pick more than one."""

    def __init__(self, tokens: Tokens, parent: QWidget) -> None:
        super().__init__(parent)
        self.tokens = tokens

    def paint(
        self,
        painter: QPainter,
        option: QStyleOptionViewItem,
        index: QModelIndex | QPersistentModelIndex,
    ) -> None:
        super().paint(painter, option, index)
        t = self.tokens
        state = option.state
        rect = option.rect
        picked = bool(state & QStyle.StateFlag.State_Selected)
        side = 16.0
        center = QRectF(rect).center()
        box = QRectF(center.x() - side / 2, center.y() - side / 2, side, side)
        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(QPen(QColor(t.text if picked else t.outline), 1.6))
        painter.setBrush(QColor(t.text) if picked else QBrush(QColor(t.surface)))
        painter.drawRoundedRect(box, 5, 5)
        painter.restore()
        if picked:
            check = icons.pixmap("check", t.surface, 12, stroke=3.0)
            painter.drawPixmap(box.adjusted(2, 2, -2, -2).toRect(), check)


class _Star(QStyledItemDelegate):
    """A star that is on is full; the others are faint, enough to say they can be clicked."""

    def __init__(self, tokens: Tokens, parent: QWidget) -> None:
        super().__init__(parent)
        self.tokens = tokens

    def paint(
        self,
        painter: QPainter,
        option: QStyleOptionViewItem,
        index: QModelIndex | QPersistentModelIndex,
    ) -> None:
        super().paint(painter, option, index)
        t, on = self.tokens, bool(index.data(SORT_ROLE))
        if on or option.state & QStyle.StateFlag.State_MouseOver:
            star = icons.pixmap("star", star_color(t) if on else t.outline, 15, full=on)
            center = QRectF(option.rect).center()
            painter.drawPixmap(round(center.x() - 7.5), round(center.y() - 7.5), star)


class _Table(QTableView):
    activated_run = Signal(str)
    delete_pressed = Signal()
    star_pressed = Signal()

    def __init__(self) -> None:
        super().__init__()
        self.empty: frozenset[int] = frozenset()
        """Columns where no run has anything to say, or all say the same."""
        self.chosen: tuple[str, ...] = ()
        """The columns the person asked for, in order; none for the usual ones."""

    def fit_columns(self) -> None:
        """The usual columns that fit with the names still readable; the result has them all. The
        ones the person chose are all there, and the table scrolls when they do not fit."""
        header = self.horizontalHeader()
        wanted = [KEYS.index(k) for k in self.chosen or USUAL if k in KEYS]
        if not self.chosen:
            wanted = [c for c in wanted if c not in self.empty]
        shown = [PICK, *wanted]
        for column in shown:  # a hidden one says that its title needs no room
            self.setColumnHidden(column, False)
        needed = {
            c: NAME_WIDTH
            if c in (SCENARIO, COMPUTER)
            else header.minimumSectionSize()
            if c in (PICK, STAR)
            else max(header.sectionSizeHint(c), self.sizeHintForColumn(c))
            for c in shown
        }
        room = self.viewport().width()
        for column in () if self.chosen else LEAST_WANTED:
            if sum(needed.values()) <= room:
                break
            needed.pop(column, None)
        for column in range(len(COLUMNS)):
            self.setColumnHidden(column, column not in needed)
        header.blockSignals(True)
        for place, column in enumerate(shown):
            header.moveSection(header.visualIndex(column), place)
        header.blockSignals(False)
        # A name takes what is left; without anything left, it keeps a width that can be read.
        tight = sum(needed.values()) > room
        modes = QHeaderView.ResizeMode
        for column in (SCENARIO, COMPUTER):
            header.setSectionResizeMode(column, modes.Interactive if tight else modes.Stretch)
            if tight:
                header.resizeSection(column, NAME_WIDTH)
        if not {SCENARIO, COMPUTER} & needed.keys():
            header.setStretchLastSection(True)
        else:
            header.setStretchLastSection(False)

    def order(self) -> tuple[str, ...]:
        """The columns on the screen, from left to right."""
        header = self.horizontalHeader()
        places = [header.logicalIndex(v) for v in range(header.count())]
        return tuple(KEYS[c] for c in places if c != PICK and not self.isColumnHidden(c))

    def resizeEvent(self, event: QResizeEvent) -> None:  # noqa: N802 - Qt
        super().resizeEvent(event)
        if self.model() is not None and self.model().columnCount() == len(COLUMNS):
            self.fit_columns()

    def keyPressEvent(self, event: QKeyEvent) -> None:  # noqa: N802 - Qt
        if event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            index = self.currentIndex()
            if index.isValid():
                self.activated_run.emit(str(index.siblingAtColumn(0).data(RUN_ROLE)))
                return
        if event.key() == Qt.Key.Key_Delete and self.selectionModel().hasSelection():
            self.delete_pressed.emit()
            return
        if event.key() == Qt.Key.Key_F and self.selectionModel().hasSelection():
            self.star_pressed.emit()
            return
        if event.key() == Qt.Key.Key_Escape and self.selectionModel().hasSelection():
            self.clearSelection()
            return
        super().keyPressEvent(event)

    def selectionCommand(  # noqa: N802 - Qt
        self, index: QModelIndex | QPersistentModelIndex, event: QEvent | None = None
    ) -> QItemSelectionModel.SelectionFlag:
        """A click on the box adds or takes out that row, and one on the star is only about the
        star; anywhere else, Qt's own rules."""
        if index.isValid() and index.column() == STAR and isinstance(event, QMouseEvent):
            return QItemSelectionModel.SelectionFlag.NoUpdate
        if index.isValid() and index.column() == PICK and isinstance(event, QMouseEvent):
            pressed = event.type() in (
                QEvent.Type.MouseButtonPress,
                QEvent.Type.MouseButtonDblClick,
            )
            if not pressed:
                return QItemSelectionModel.SelectionFlag.NoUpdate
            if event.button() == Qt.MouseButton.LeftButton and not event.modifiers():
                flag = QItemSelectionModel.SelectionFlag
                return flag.Toggle | flag.Rows
        return super().selectionCommand(index, event)


class HistoryPage(Page):
    open_run = Signal(str)
    compare_event = Signal(str)

    def __init__(self, ctx: AppContext) -> None:
        super().__init__()
        self.ctx = ctx
        self.in_trash = False
        t = ctx.tokens
        self._build_filters()
        self._build_table()

        self.title = label("", "h2")
        self.subtitle = label("", "muted")
        self.report = button(
            tr("Gerar relatório"), icon_name="file-text", tokens=t, on_click=self.make_report
        )
        self.events = button(
            tr("Eventos"),
            icon_name="flag",
            tokens=t,
            on_click=lambda: EventsDialog(ctx, self, self.compare_event.emit).exec(),
        )
        self.events.setToolTip(tr("Trocou o roteador? Mudou de plano? Anote e compare depois."))
        self.leave = button(
            tr("Voltar ao histórico"),
            icon_name="chevron-left",
            tokens=t,
            on_click=lambda: self.show_trash(False),
        )
        self.purge_all = button(
            tr("Esvaziar a lixeira…"), "danger", tokens=t, on_click=self._empty_trash
        )
        titles = QGridLayout()
        titles.setSpacing(4)
        titles.addWidget(self.title, 0, 0)
        titles.addWidget(self.subtitle, 1, 0)
        top = row(self.leave, self.purge_all, self.events, self.report)
        top.insertLayout(0, titles, 1)
        for widget in (self.leave, self.purge_all, self.events, self.report):
            top.setAlignment(widget, Qt.AlignmentFlag.AlignBottom)
        self.add(top)

        self.only: tuple[frozenset[str], str] | None = None
        """A few runs sent here by a chart, and what they are."""
        self.only_line = QWidget()
        self.only_line.setLayout(Flow())
        self.only_line.hide()
        self.add(self.only_line)
        self.add(self.filters)
        self.add(self.medium)
        self.add(self.panel)
        self.add(self._selection_line())
        self.empty = empty_state(
            "rotate-ccw-clock",
            tr("Nenhuma medição ainda"),
            tr("Faça um teste na tela Início; ele aparece aqui."),
            t,
        )
        self.nothing = empty_state(
            "list-filter",
            tr("Nada com estes filtros"),
            tr("Mude o período ou limpe os filtros para ver mais."),
            t,
            button(tr("Limpar filtros"), on_click=self.clear_filters),
        )
        self.empty_trash = empty_state(
            "trash-2",
            tr("A lixeira está vazia"),
            tr("O que você apagar fica aqui por {days} dias.").format(days=TRASH_DAYS),
            t,
        )
        for card in (self.empty, self.nothing, self.empty_trash):
            self.add(card)
        self.add(self.table, 1)
        self.body.addStretch(0)
        self.fit(self.table, self._arrange)

    # --- parts ----------------------------------------------------------------------------------

    def _build_filters(self) -> None:
        t = self.ctx.tokens
        self.search = QLineEdit()
        self.search.setPlaceholderText(tr("Buscar título, nota, computador, rede…"))
        self.search.setAccessibleName(tr("Buscar nas medições"))
        self.search.setClearButtonEnabled(True)
        self.search.setMinimumWidth(150)
        self.search.textChanged.connect(lambda _: self._fill())
        self.scenario_filter = NameCombo()
        self.scenario_filter.setAccessibleName(tr("Filtrar por cenário"))
        self.period_filter = Combo()
        self.period_filter.setAccessibleName(tr("Filtrar por período"))
        for days, text in PERIODS:
            self.period_filter.addItem(tr(text), days)
        self.period_filter.setCurrentIndex(1)
        self.more: QPushButton = button(
            tr("Mais filtros"), icon_name="list-filter", tokens=t, on_click=self._toggle_panel
        )
        self.filters = QWidget()
        self._filter_grid = QGridLayout(self.filters)
        self._filter_grid.setContentsMargins(0, 0, 0, 0)
        self._filter_grid.setSpacing(10)

        self.medium = MediumPicker(t)
        self.medium.chosen.connect(self._look_only_at)
        self.panel = QWidget()
        self._panel_grid = QGridLayout(self.panel)
        self._panel_grid.setContentsMargins(0, 0, 0, 0)
        self._panel_grid.setHorizontalSpacing(12)
        self._panel_grid.setVerticalSpacing(12)
        self._panel_cells: list[QWidget] = []
        self.trait_filters: dict[Trait, NameCombo] = {}
        for trait, name, _ in TRAITS:
            combo = self.trait_filters[trait] = NameCombo()
            combo.setAccessibleName(tr("Filtrar por: {what}").format(what=tr(name)))
            self._panel_cells.append(_named(tr(name), combo))
        self.state_filter = NameCombo()
        self.state_filter.setAccessibleName(tr("Filtrar por: {what}").format(what=tr("Situação")))
        for value, text in STATES:
            self.state_filter.addItem(tr(text), value)
        self._panel_cells.append(_named(tr("Situação"), self.state_filter))
        self.tag_filter = NameCombo()
        self.tag_filter.setAccessibleName(tr("Filtrar por: {what}").format(what=tr("Etiqueta")))
        self._panel_cells.append(_named(tr("Etiqueta"), self.tag_filter))
        self.saved_filter = NameCombo()
        self.saved_filter.setAccessibleName(tr("Filtros guardados"))
        self.saved_filter.setToolTip(tr("Os que você guardou na tela Análise."))
        self._panel_cells.append(_named(tr("Filtros guardados"), self.saved_filter))
        self.panel.hide()
        for each in (
            self.scenario_filter,
            self.period_filter,
            self.state_filter,
            self.tag_filter,
            self.saved_filter,
            *self.trait_filters.values(),
        ):
            each.currentIndexChanged.connect(lambda _: self._fill())

    def _arrange(self, room: int) -> None:
        """The filters in one line, or in two when the window is narrow."""
        narrow = room < ONE_LINE
        line = self._filter_grid
        line.addWidget(self.search, 0, 0, 1, 3 if narrow else 1)
        others = (self.scenario_filter, self.period_filter, self.more)
        for column, widget in enumerate(others):
            line.addWidget(widget, int(narrow), column if narrow else column + 1)
        for column in range(4):
            line.setColumnStretch(column, int(column == 0 or (narrow and column == 1)))
        per_line = 3 if narrow else 4
        for number, cell in enumerate(self._panel_cells):
            self._panel_grid.addWidget(cell, number // per_line, number % per_line)
        for column in range(len(self._panel_cells)):
            self._panel_grid.setColumnStretch(column, int(column < per_line))

    def _build_table(self) -> None:
        self.model = QStandardItemModel(0, len(COLUMNS), self)
        self.proxy = QSortFilterProxyModel(self)
        self.proxy.setSourceModel(self.model)
        self.proxy.setSortRole(SORT_ROLE)
        self.table = _Table()
        self.table.setModel(self.proxy)
        self.table.setItemDelegateForColumn(PICK, _PickBox(self.ctx.tokens, self.table))
        self.table.setItemDelegateForColumn(STAR, _Star(self.ctx.tokens, self.table))
        self.table.setSortingEnabled(True)
        self.table.setAlternatingRowColors(True)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.verticalHeader().hide()
        self.table.setShowGrid(False)
        self.table.setWordWrap(False)  # a long name ends in “…” where it ends, not at a space
        self.table.setAccessibleName(tr("Medições"))
        self.table.setAccessibleDescription(
            tr("Enter abre a medição. Shift e Ctrl marcam mais de uma. Delete apaga as marcadas.")
        )
        self.table.doubleClicked.connect(self._open)
        self.table.activated_run.connect(self._activated)
        self.table.delete_pressed.connect(self.discard_selected)
        self.table.star_pressed.connect(self.star_selected)
        self.table.clicked.connect(self._star_one)
        header = self.table.horizontalHeader()
        header.setSectionsMovable(True)
        header.setFirstSectionMovable(False)
        header.sectionMoved.connect(lambda *_: self._keep_columns(self.table.order()))
        header.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        header.customContextMenuRequested.connect(lambda _: self.pick_columns())
        self.table.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.table.customContextMenuRequested.connect(self._menu)
        self.table.setMinimumHeight(420)

    def _selection_line(self) -> QWidget:
        """What is picked and what to do with it; with nothing picked, how many there are."""
        t = self.ctx.tokens
        self.count = label("", "small")
        self.pick_all = link(tr("Marcar todas"), self.table.selectAll)
        self.columns = link(tr("Colunas"), self.pick_columns)
        self.columns.setToolTip(tr("O que a tabela mostra. Arraste um título para mudar a ordem."))
        self.trash_link = link("", lambda: self.show_trash(True))
        self.tools: dict[str, QPushButton] = {
            "room": button(tr("Cômodo…"), on_click=self.room_of_selected),
            "move": button(tr("Mover…"), on_click=self.move_selected),
            "tags": button(tr("Etiquetas…"), on_click=self.tags_of_selected),
            "ignore": button(tr("Desconsiderar"), on_click=self.ignore_selected),
            "restore": button(
                tr("Restaurar"),
                "primary",
                icon_name="undo-2",
                tokens=t,
                on_click=self.restore_selected,
            ),
            "purge": button(tr("Apagar de vez…"), "danger", on_click=self.purge_selected),
            "delete": button(
                tr("Apagar"),
                "danger",
                icon_name="trash-2",
                tokens=t,
                on_click=self.discard_selected,
            ),
        }
        self.tools["room"].setToolTip(tr("Diz em que cômodo as marcadas foram feitas."))
        self.tools["move"].setToolTip(tr("Passa as marcadas para outro cenário."))
        self.tools["tags"].setToolTip(tr("Uma palavra para achar e filtrar depois."))
        self.tools["ignore"].setToolTip(
            tr("Continuam aqui, mas saem das médias, dos veredictos e das comparações.")
        )
        holder = QWidget()
        tools = list(self.tools.values())
        what = self.fold(row(row(*tools[:3]), row(*tools[3:], self.trash_link)))
        line = row(row(self.count, self.pick_all, None), what, self.columns)
        line.setStretch(0, 1)
        holder.setLayout(line)
        self.fold(line)
        # As tall as with the buttons: the table must not jump when a row is picked.
        holder.setMinimumHeight(self.tools["move"].sizeHint().height())
        return holder

    # --- filling --------------------------------------------------------------------------------

    def refresh(self) -> None:
        chosen = self.scenario_filter.currentData()
        self.scenario_filter.blockSignals(True)
        self.scenario_filter.clear()
        self.scenario_filter.addItem(tr("Todos os cenários"), None)
        for scenario in self.ctx.db.scenarios.list(include_archived=True):
            self.scenario_filter.addItem(scenario.title, scenario.id)
        self.scenario_filter.setCurrentIndex(max(0, self.scenario_filter.findData(chosen)))
        self.scenario_filter.blockSignals(False)
        tags = [(tag, tag) for tag in self.ctx.db.runs.tags()]
        _offer(self.tag_filter, tr("Todas"), tags)
        _offer(
            self.saved_filter, tr("Nenhum"), [(f.name, f.id) for f in self.ctx.db.filters.list()]
        )
        self._fill()

    def show_trash(self, on: bool) -> None:
        self.in_trash = on
        self.table.clearSelection()
        self._fill()

    def discarded(self, run_ids: Sequence[str]) -> None:
        """Runs were just thrown away on another screen: this one shows that they are gone."""
        del run_ids
        self.show_trash(False)

    def show_only(self, run_ids: Sequence[str], what: str) -> None:
        """The runs behind a piece of a chart."""
        self.show_everything(fill=False)
        self.only = (frozenset(run_ids), what)
        self._say_only()
        self._fill()

    def show_everything(self, *, fill: bool = True) -> None:
        self.only = None
        self.in_trash = False
        self._say_only()
        self.clear_filters() if fill else None

    def _say_only(self) -> None:
        layout = self.only_line.layout()
        assert layout is not None  # noqa: S101 - for the type checker
        clear_layout(layout)
        self.only_line.setVisible(self.only is not None)
        if self.only is not None:
            ids, what = self.only
            text = tr("Só estas, da análise: {what} ({n})").format(what=what[:80], n=len(ids))
            chip = Chip(text, self.ctx.tokens, tip=what)
            chip.removed.connect(self.show_everything)
            layout.addWidget(chip)

    def clear_filters(self) -> None:
        for combo in (self.scenario_filter, *self._in_panel()):
            combo.blockSignals(True)
            combo.setCurrentIndex(0)
            combo.blockSignals(False)
        self.search.blockSignals(True)
        self.search.clear()
        self.search.blockSignals(False)
        if self.ctx.config.medium(None):
            self.ctx.save_config(self.ctx.config.with_medium(None, ""))
        self.period_filter.setCurrentIndex(self.period_filter.count() - 1)
        self._fill()

    def _look_only_at(self, medium: str) -> None:
        ctx, scenario_id = self.ctx, self.scenario_filter.currentData()
        ctx.save_config(ctx.config.with_medium(scenario_id, medium))
        self._fill()

    def _in_panel(self) -> tuple[NameCombo, ...]:
        return (self.state_filter, self.tag_filter, self.saved_filter,
                *self.trait_filters.values())  # fmt: skip

    def _toggle_panel(self) -> None:
        self.panel.setVisible(self.panel.isHidden())
        self._label_more()

    def _label_more(self) -> None:
        active = sum(1 for c in self._in_panel() if c.currentIndex() > 0)
        text = tr("Mais filtros") if self.panel.isHidden() else tr("Menos filtros")
        if active:
            text += f" ({active})"
        self.more.setText(f" {text}")
        self.more.setAccessibleName(text)

    def _fill_traits(self, items: Sequence[Measured], where: Scene) -> None:
        """Each filter offers what there is among these runs, and keeps what was chosen."""
        for trait, _, everything in TRAITS:
            combo = self.trait_filters[trait]
            chosen = combo.currentData()
            found: dict[str, str] = {}
            unknown = False
            for item in items:
                known = where.of(item.run, trait)
                if known is None:
                    unknown = True
                else:
                    found.setdefault(*known)
            if chosen not in (None, UNKNOWN) and chosen not in found:
                found[chosen] = combo.currentText()
            combo.blockSignals(True)
            combo.clear()
            combo.addItem(tr(everything), None)
            for key, name in sorted(found.items(), key=lambda pair: _plain(pair[1])):
                combo.addItem(name, key)
            if (unknown and found) or chosen == UNKNOWN:
                combo.addItem(tr("Sem registro"), UNKNOWN)
            combo.setCurrentIndex(max(0, combo.findData(chosen)))
            combo.blockSignals(False)

    def _passes(self, item: Measured, where: Scene, scenario: str, words: Sequence[str]) -> bool:
        run = item.run
        for trait, combo in self.trait_filters.items():
            wanted = combo.currentData()
            if wanted is None:
                continue
            known = where.of(run, trait)
            if (UNKNOWN if known is None else known[0]) != wanted:
                return False
        bad = run.status in (RunStatus.FAILED, RunStatus.CANCELLED)
        state = {
            "": True,
            "counted": not run.ignored,
            "ignored": run.ignored,
            "bad": bad,
            "flagged": bool(_marks(item)),
            "starred": run.starred,
        }[self.state_filter.currentData() or ""]
        if not state:
            return False
        if words:
            names = [known[1] for trait in Trait if (known := where.of(run, trait))]
            parts = (scenario, run.title, run.notes, run.router_name, run.isp_name_seen, *run.tags,
                     *names)  # fmt: skip
            text = _plain(" ".join(p for p in parts if p))
            return all(word in text for word in words)
        return True

    def _fill(self) -> None:
        db = self.ctx.db
        since: dict[str, datetime] = {}
        if self.in_trash:
            thrown = trash(db)
            items = [d.item for d in thrown]
            since = {d.item.run.id: d.since for d in thrown}
        else:
            items = measured(
                db,
                scenario_id=None if self.only else self.scenario_filter.currentData(),
                days=None if self.only else self.period_filter.currentData(),
                lan=True,
                ignored=True,
            )
            if self.only is not None:
                items = [m for m in items if m.run.id in self.only[0]]
        titles = {s.id: s.title for s in db.scenarios.list(include_archived=True)}
        where = scenes(db, [m.run for m in items])
        if not self.in_trash:
            self._fill_traits(items, where)
            words = _plain(self.search.text()).split()
            items = self._kept_by_saved(items)
            if tag := self.tag_filter.currentData():
                items = [m for m in items if tag in m.run.tags]
            items = [
                m for m in items if self._passes(m, where, titles.get(m.run.scenario_id, ""), words)
            ]
            only = "" if self.only else self.ctx.config.medium(self.scenario_filter.currentData())
            self.medium.select(only)
            self.medium.show_counts(media_count(items))
            items = by_medium(items, Medium(only) if only else None)
        self._label_more()
        self._fill_table(items, titles, where, since)
        self._show_mode(len(items))
        self._picked()

    def _kept_by_saved(self, items: list[Measured]) -> list[Measured]:
        """What passes by the filters with a name, made on the analysis screen."""
        saved = self.ctx.db.filters.get(self.saved_filter.currentData() or "")
        if saved is None or not items:
            return items
        try:
            wanted = tuple(Filter.from_dict(d) for d in saved.data.get("filters", ()))
        except ValueError, TypeError, AttributeError:
            return items
        table = table_of(self.ctx.db, items)
        kept = {table.items[i].run.id for i in table.rows(wanted)}
        return [m for m in items if m.run.id in kept]

    # --- the columns ----------------------------------------------------------------------------

    def _keep_columns(self, columns: tuple[str, ...]) -> None:
        self.ctx.save_config(self.ctx.config.with_(history_columns=columns))
        self.table.chosen = columns
        self.table.fit_columns()

    def pick_columns(self, _: object = None) -> ColumnsPopup:
        popup = ColumnsPopup(self, self.ctx.tokens, self.table.order(), self.ctx.config)
        popup.changed.connect(lambda found: self._keep_columns(tuple(found)))
        popup.open_under(self.columns)
        return popup

    def _show_mode(self, shown: int) -> None:
        """Which of the pieces of the screen are there: the history's or the trash's."""
        anything = self.in_trash or self.ctx.db.runs.count() > 0
        thrown = self.ctx.db.runs.trash_count()
        self.title.setText(tr("Lixeira") if self.in_trash else tr("Histórico"))
        self.title.setAccessibleName(self.title.text())
        self.subtitle.setText(
            tr("O que você apagou. Depois de {days} dias, some de vez.").format(days=TRASH_DAYS)
            if self.in_trash
            else tr("Todas as medições. Clique duas vezes para abrir uma.")
        )
        self.report.setVisible(not self.in_trash)
        self.events.setVisible(not self.in_trash)
        self.leave.setVisible(self.in_trash)
        self.purge_all.setVisible(self.in_trash and thrown > 0)
        some = not self.in_trash and anything and self.only is None
        self.filters.setVisible(some)
        self.medium.setVisible(some)
        self.only_line.setVisible(self.only is not None and not self.in_trash)
        if self.in_trash or not anything:
            self.panel.hide()
        self.trash_link.setText(tr("Lixeira ({n})").format(n=thrown))
        self.empty.setVisible(not anything)
        self.nothing.setVisible(anything and not self.in_trash and shown == 0)
        self.empty_trash.setVisible(self.in_trash and shown == 0)
        self.table.setVisible(shown > 0)

    def _fill_table(
        self,
        items: Sequence[Measured],
        titles: dict[str, str],
        where: Scene,
        since: dict[str, datetime],
    ) -> None:
        t = self.ctx.tokens
        picked = set(self.selected())
        this_year = datetime.now().astimezone().year
        header_view = self.table.horizontalHeader()
        order = (header_view.sortIndicatorSection(), header_view.sortIndicatorOrder())
        if not WHEN <= order[0] < len(COLUMNS) or self.model.columnCount() == 0:
            order = (WHEN, Qt.SortOrder.DescendingOrder)
        # Filled away from the view: with it attached, every row and header re-measures the columns.
        self.table.setModel(None)
        self.model.clear()
        names = [tr(name) if name else "" for _, name in COLUMNS]
        names[STAR] = ""
        if self.in_trash:
            names[STATE] = tr("Apagada")
        self.model.setHorizontalHeaderLabels(names)
        self.model.setHeaderData(
            STAR, Qt.Orientation.Horizontal, tr("Favorita"), Qt.ItemDataRole.ToolTipRole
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
            marks = _marks(item)
            state = tr(STATUS.get(run.status, str(run.status)))
            order_of_state: object = state
            if run.ignored:
                state = tr("Desconsiderada")
            elif marks:
                state += " · " + trn("{n} aviso", "{n} avisos", len(marks)).format(n=len(marks))
            if run.id in since:
                state = textfmt.ago(since[run.id].astimezone())
                order_of_state = since[run.id].timestamp()
            scenario = titles.get(run.scenario_id, "—")
            computer = where.of(run, Trait.COMPUTER)
            kind = connection_of(run)
            cells: list[tuple[str, object]] = [
                ("", m.started_at),
                (textfmt.when(m.local_time, year=m.local_time.year != this_year), m.started_at),
                (run.title or scenario, scenario),
                (kind.short if kind else "—", str(kind.order) if kind else "9"),
                (run.room or "—", run.room or ""),
                (computer[1] if computer else "—", computer[1] if computer else ""),
                (tr(PROFILE_NAMES.get(str(run.profile), str(run.profile))), str(run.profile)),
                (textfmt.mbps(m.download_mbps), m.download_mbps or -1.0),
                (textfmt.mbps(m.upload_mbps), m.upload_mbps or -1.0),
                (textfmt.ms(m.latency_ms), m.latency_ms if m.latency_ms is not None else 1e9),
                (textfmt.pct(m.loss_pct), m.loss_pct if m.loss_pct is not None else 1e9),
                (state, order_of_state),
                ("", int(run.starred)),
                (", ".join(run.tags), ", ".join(run.tags) or "\uffff"),
                *_others(item),
            ]
            tip = "\n".join(
                [
                    *(known[1] for trait in Trait if (known := where.of(run, trait))),
                    *(run_flags.describe(f) for f in marks),
                ]
            )
            row_items = []
            for column, (text, key) in enumerate(cells):
                cell = QStandardItem(text)
                cell.setData(key, SORT_ROLE)
                cell.setData(run.id, RUN_ROLE)
                if column in NUMBERS:
                    cell.setTextAlignment(
                        Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter
                    )
                if run.ignored:
                    cell.setForeground(QColor(t.text_muted))
                    font = cell.font()
                    font.setItalic(True)
                    cell.setFont(font)
                if tip:
                    cell.setToolTip(tip)
                row_items.append(cell)
            self.model.appendRow(row_items)
        self.table.setModel(self.proxy)
        self.table.selectionModel().selectionChanged.connect(lambda *_: self._picked())
        header_view.setSectionResizeMode(QHeaderView.ResizeMode.ResizeToContents)
        header_view.setSectionResizeMode(SCENARIO, QHeaderView.ResizeMode.Stretch)
        header_view.setSectionResizeMode(PICK, QHeaderView.ResizeMode.Fixed)
        header_view.setSectionResizeMode(STAR, QHeaderView.ResizeMode.Fixed)
        header_view.setMinimumSectionSize(36)
        header_view.resizeSection(PICK, 36)
        header_view.resizeSection(STAR, 36)
        header_view.setSectionResizeMode(COMPUTER, QHeaderView.ResizeMode.Stretch)
        # With a single computer, its name on every row would only take room.
        empty = {
            COMPUTER: len(where.computers) < 2,
            ROOM: not any(m.run.room for m in items),
            TAGS: not any(m.run.tags for m in items),
        }
        self.table.empty = frozenset(c for c, nothing in empty.items() if nothing)
        self.table.chosen = self.ctx.config.history_columns
        self.table.fit_columns()
        self.table.sortByColumn(*order)
        self._pick(picked)

    # --- what is picked -------------------------------------------------------------------------

    def selected(self) -> list[str]:
        """Ids of the picked runs, in the order they are shown."""
        chosen = self.table.selectionModel().selectedRows(PICK)
        rows = sorted(chosen, key=lambda index: index.row())
        return [str(index.data(RUN_ROLE)) for index in rows]

    def _pick(self, run_ids: set[str]) -> None:
        selection = QItemSelection()
        for number in range(self.proxy.rowCount()):
            index = self.proxy.index(number, PICK)
            if str(index.data(RUN_ROLE)) in run_ids:
                selection.select(index, index)
        flag = QItemSelectionModel.SelectionFlag
        self.table.selectionModel().select(selection, flag.ClearAndSelect | flag.Rows)

    def pick(self, run_ids: Sequence[str]) -> None:
        self._pick(set(run_ids))

    def _all_ignored(self, run_ids: Sequence[str]) -> bool:
        runs = [self.ctx.db.runs.get(i) for i in run_ids]
        return bool(runs) and all(r is not None and r.ignored for r in runs)

    def _picked(self) -> None:
        ids = self.selected()
        total = self.model.rowCount()
        if ids:
            text = trn("{n} marcada", "{n} marcadas", len(ids)).format(n=len(ids))
        else:
            text = trn("{n} medição", "{n} medições", total).format(n=total)
        self.count.setText(text)
        self.pick_all.setVisible(total > 1 and len(ids) < total)
        shown = (
            {"restore", "purge"} if self.in_trash else {"room", "move", "tags", "ignore", "delete"}
        )
        for name, action in self.tools.items():
            action.setVisible(bool(ids) and name in shown)
        thrown = self.ctx.db.runs.trash_count()
        self.trash_link.setVisible(not ids and not self.in_trash and thrown > 0)
        again = self._all_ignored(ids)
        self.tools["ignore"].setText(tr("Voltar a considerar") if again else tr("Desconsiderar"))
        self.tools["ignore"].setAccessibleName(self.tools["ignore"].text())
        self._arrange_again()  # with the buttons there, the line may no longer fit

    # --- actions --------------------------------------------------------------------------------

    def _open(self, index: QModelIndex) -> None:
        if index.column() != PICK:
            self._activated(str(index.siblingAtColumn(0).data(RUN_ROLE)))

    def _activated(self, run_id: str) -> None:
        if not self.in_trash:
            self.open_run.emit(run_id)

    def _menu(self, where: QPoint) -> None:
        index = self.table.indexAt(where)
        if not index.isValid():
            return
        if not self.table.selectionModel().isRowSelected(index.row(), QModelIndex()):
            self.table.selectRow(index.row())
        ids = self.selected()
        menu = QMenu(self)
        if self.in_trash:
            menu.addAction(tr("Restaurar"), self.restore_selected)
            menu.addAction(tr("Apagar de vez…"), self.purge_selected)
        else:
            if len(ids) == 1:
                menu.addAction(tr("Abrir"), lambda: self.open_run.emit(ids[0]))
                menu.addSeparator()
            menu.addAction(tr("Dizer o cômodo…"), self.room_of_selected)
            menu.addAction(tr("Mover para outro cenário…"), self.move_selected)
            menu.addAction(tr("Etiquetas…"), self.tags_of_selected)
            menu.addAction(tr("Favorita, ou não mais"), self.star_selected)
            menu.addAction(self.tools["ignore"].text(), self.ignore_selected)
            menu.addSeparator()
            menu.addAction(tr("Apagar"), self.discard_selected)
        menu.exec(self.table.viewport().mapToGlobal(where))
        menu.deleteLater()

    def discard_selected(self) -> None:
        ids = self.selected()
        if not ids:
            return
        if self.in_trash:
            self.purge_selected()
            return
        library.throw_away(self.ctx, ids)

    def ignore_selected(self) -> None:
        ids = self.selected()
        if not ids:
            return
        library.ignore(self.ctx, ids, not self._all_ignored(ids))

    def star_selected(self) -> None:
        ids = self.selected()
        runs = [run for i in ids if (run := self.ctx.db.runs.get(i))]
        if runs:
            library.star(self.ctx, ids, not all(run.starred for run in runs))

    def _star_one(self, index: QModelIndex) -> None:
        if index.column() == STAR and not self.in_trash:
            run_id = str(index.data(RUN_ROLE))
            library.star(self.ctx, [run_id], not index.data(SORT_ROLE))

    def tags_of_selected(self) -> TagsPopup | None:
        ids = self.selected()
        runs = [run for i in ids if (run := self.ctx.db.runs.get(i))]
        if not runs:
            return None
        counts = Counter(tag for run in runs for tag in run.tags)
        share = {tag: n / len(runs) for tag, n in counts.items()}
        popup = TagsPopup(self, self.ctx.db.runs.tags(), share)
        popup.changed.connect(lambda tag, on: library.put_tag(self.ctx, ids, tag, on))
        popup.open_under(self.tools["tags"])
        return popup

    def room_of_selected(self) -> None:
        ids = self.selected()
        runs = [run for i in ids if (run := self.ctx.db.runs.get(i))]
        scenario = self.ctx.db.scenarios.get(runs[0].scenario_id) if runs else None
        if scenario is None:
            return
        n = len(ids)
        accepted, room = ask_room(
            self,
            trn(
                "Em que cômodo foi feita {n} medição?",
                "Em que cômodo foram feitas {n} medições?",
                n,
            ).format(n=n),
            known_rooms(self.ctx.db, scenario),
            can_clear=any(run.room for run in runs),
        )
        if not accepted:
            return
        before = library.set_room(self.ctx, ids, room)
        text = (
            trn("{n} medição sem cômodo.", "{n} medições sem cômodo.", n).format(n=n)
            if room is None
            else trn("{n} medição em: {room}.", "{n} medições em: {room}.", n).format(
                n=n, room=room
            )
        )
        self.ctx.did(text, partial(library.put_rooms_back, self.ctx, before))

    def move_selected(self) -> None:
        ids = self.selected()
        before = {i: run.scenario_id for i in ids if (run := self.ctx.db.runs.get(i))}
        target = library.move(self.ctx, self, ids)
        if target is not None:
            self.ctx.did(
                library.moved_text(len(ids), target),
                partial(library.move_back, self.ctx, before),
            )

    def restore_selected(self) -> None:
        ids = self.selected()
        library.restore(self.ctx, ids)
        self.ctx.did(
            trn(
                "{n} medição voltou ao histórico.", "{n} medições voltaram ao histórico.", len(ids)
            ).format(n=len(ids)),
            partial(library.discard, self.ctx, ids),
        )

    def purge_selected(self) -> None:
        self._purge(self.selected())

    def _empty_trash(self) -> None:
        self._purge([run.id for run, _ in self.ctx.db.runs.trash()])

    def _purge(self, run_ids: Sequence[str]) -> None:
        n = len(run_ids)
        if not n or not dialogs.confirm(
            self,
            trn("Apagar {n} medição de vez?", "Apagar {n} medições de vez?", n).format(n=n),
            tr("Os números são perdidos. Isto não dá para desfazer."),
            tr("Apagar de vez"),
            destructive=True,
        ):
            return
        self.ctx.db.runs.purge(run_ids=run_ids)
        self.ctx.data_changed.emit()

    def make_report(self) -> None:
        chosen = self.scenario_filter.currentData()
        scenarios = self.ctx.db.scenarios.list(include_archived=bool(chosen))
        if chosen:
            scenarios = [s for s in scenarios if s.id == chosen]
        reports.save_report(self, self.ctx, scenarios[:4])


def _offer(combo: NameCombo, nothing: str, entries: Sequence[tuple[str, str]]) -> None:
    """Fill a filter again, keeping what was chosen."""
    chosen = combo.currentData()
    combo.blockSignals(True)
    combo.clear()
    combo.addItem(nothing, None)
    for name, value in entries:
        combo.addItem(name, value)
    combo.setCurrentIndex(max(0, combo.findData(chosen)))
    combo.setEnabled(bool(entries))
    combo.blockSignals(False)


class ColumnsPopup(Popup):
    """Which columns the table has: a ready set, or one by one."""

    changed = Signal(object)

    def __init__(self, parent: QWidget, tokens: Tokens, shown: Sequence[str], config: Config
                 ) -> None:  # fmt: skip
        super().__init__(parent, tr("Colunas"))
        now = config.history_columns
        which = next((key for key, _, columns in SETS if columns == now), "own")
        self.sets = Segments(tokens, tr("Colunas"), [(k, tr(n), "") for k, n, _ in SETS], which)
        self.sets.chosen.connect(self._set)
        self.body.addWidget(self.sets)
        self.boxes: dict[str, QCheckBox] = {}
        grid = QGridLayout()
        grid.setHorizontalSpacing(18)
        grid.setVerticalSpacing(6)
        self.order = [k for k in shown if k in KEYS]
        choices = [(k, n) for k, n in COLUMNS if n and k != "when"]
        half = (len(choices) + 1) // 2
        for index, (key, name) in enumerate(choices):
            box = self.boxes[key] = QCheckBox(tr(name))
            box.setChecked(key in self.order)
            box.toggled.connect(partial(self._turn, key))
            grid.addWidget(box, index % half, index // half)
        self.body.addLayout(grid)
        self.setFocusProxy(self.boxes["star"])

    def _set(self, which: str) -> None:
        columns = next(columns for key, _, columns in SETS if key == which)
        self.order = list(columns or USUAL)
        for key, box in self.boxes.items():
            box.blockSignals(True)
            box.setChecked(key in self.order)
            box.blockSignals(False)
        self.changed.emit(columns)

    def _turn(self, key: str, on: bool) -> None:
        """A new one goes where it usually is."""
        if on:
            usual = SETS[-1][2]
            before = usual[: usual.index(key)] if key in usual else usual
            place = max((self.order.index(k) + 1 for k in before if k in self.order), default=0)
            self.order.insert(place, key)
        else:
            self.order.remove(key)
        self.changed.emit(tuple(self.order))


def _others(item: Measured) -> list[tuple[str, object]]:
    """The columns that are only there when the person asks for them."""
    m, run = item.metrics, item.run
    steady = stability(m)
    wired = run.iface_kind is Medium.ETHERNET
    signal = item.seen.signal_dbm
    numbers: list[tuple[str, float | None]] = [
        (textfmt.unit(steady.score, textfmt.SCORE) if steady else textfmt.DASH,
         steady.score if steady else None),
        (textfmt.ms(m.jitter_ms), m.jitter_ms),
        (m.bufferbloat_grade or textfmt.DASH, m.bufferbloat_ms),
        (textfmt.unit(signal, "dBm") if signal is not None else textfmt.DASH, signal),
        (str(run.wifi_channel or textfmt.DASH), run.wifi_channel),
        (textfmt.mbps(m.wifi_rate_mbps), m.wifi_rate_mbps),
        (textfmt.link(run.link_mbps) if wired and run.link_mbps else textfmt.DASH,
         run.link_mbps if wired else None),
    ]  # fmt: skip
    texts = (run.isp_name_seen, run.router_name)
    return [
        *((text, -1e9 if key is None else key) for text, key in numbers),
        *((text or textfmt.DASH, text or "\uffff") for text in texts),
    ]


def _marks(item: Measured) -> list[str]:
    return [f for f in item.run.flags if f != run_flags.LEGACY_IMPORT]
