"""Histórico: every run, with search and filters; a row opens its detail. Runs are picked here to
be thrown away, set aside or moved, and what was thrown away waits in the trash."""

from __future__ import annotations

import re
import unicodedata
from collections import Counter
from collections.abc import Callable, Sequence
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
    Qt,
    QTimer,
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

from ispbench.analysis.cleanup import suspects
from ispbench.config import Config
from ispbench.domain import Medium, Run, RunStatus
from ispbench.domain.clock import utc_now
from ispbench.environment import Scene, Trait
from ispbench.explore import Filter
from ispbench.explore.table import table_of
from ispbench.gui import dialogs, icons, library, reports
from ispbench.gui.choosers import Chip, Popup
from ispbench.gui.context import AppContext
from ispbench.gui.events import EventsDialog
from ispbench.gui.lines_bar import Segments
from ispbench.gui.pages.cleanup_dialog import CleanupDialog
from ispbench.gui.palette import star_color
from ispbench.gui.rooms import ask_room
from ispbench.gui.runs_model import (
    COLUMNS,
    COMPUTER,
    KEYS,
    LATENCY,
    LOSS,
    PICK,
    PROFILE,
    ROOM,
    RUN_ROLE,
    SCENARIO,
    SORT_ROLE,
    STAR,
    TAGS,
    UP,
    WHEN,
    RunsModel,
    Shelf,
    marks,
)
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
IN_STATE: dict[str, Callable[[Measured], bool]] = {
    "counted": lambda m: not m.run.ignored,
    "ignored": lambda m: m.run.ignored,
    "bad": lambda m: m.run.status in (RunStatus.FAILED, RunStatus.CANCELLED),
    "flagged": lambda m: bool(marks(m)),
    "starred": lambda m: m.run.starred,
}
UNKNOWN = "?"
"""Runs from before the app looked at the computer, or of a system that did not say."""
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
MEASURED_ROWS = 60
"""How many lines are looked at to say how wide a column is."""
AT_ONCE = 1500
"""With more runs than this, a search waits for the person to stop typing for ``PAUSE_MS``."""
PAUSE_MS = 120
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


_ACCENTS = re.compile("[\u0300-\u036f]+")


def _plain(text: str) -> str:
    """Without accents or capitals, so ``agua`` finds ``Água``."""
    text = text.casefold()
    return text if text.isascii() else _ACCENTS.sub("", unicodedata.normalize("NFKD", text))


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
        self._wide: dict[int, int] = {}
        """What the words of each column need, asked once for each set of runs."""
        self._fitted_to = 0

    def _needs(self, column: int) -> int:
        header = self.horizontalHeader()
        if column in (SCENARIO, COMPUTER):
            return NAME_WIDTH
        if column in (PICK, STAR):
            return header.minimumSectionSize()
        if column not in self._wide:  # a hidden one says that its title needs no room
            self.setColumnHidden(column, False)
            self._wide[column] = max(header.sectionSizeHint(column),
                                     self.sizeHintForColumn(column))  # fmt: skip
        return self._wide[column]

    def fit_columns(self, *, fresh: bool = False) -> None:
        """The usual columns that fit with the names still readable; the result has them all. The
        ones the person chose are all there, and the table scrolls when they do not fit. ``fresh``:
        there are other runs in the table."""
        if fresh:
            self._wide.clear()
        header = self.horizontalHeader()
        wanted = [KEYS.index(k) for k in self.chosen or USUAL if k in KEYS]
        if not self.chosen:
            wanted = [c for c in wanted if c not in self.empty]
        shown = [PICK, *wanted]
        needed = {c: self._needs(c) for c in shown}
        room = self._fitted_to = self.viewport().width()
        for column in () if self.chosen else LEAST_WANTED:
            if sum(needed.values()) <= room:
                break
            needed.pop(column, None)
        for column in range(len(COLUMNS)):
            if self.isColumnHidden(column) is (column in needed):
                self.setColumnHidden(column, column not in needed)
        # A name takes what is left; without anything left, it keeps a width that can be read.
        tight = sum(needed.values()) > room
        modes = QHeaderView.ResizeMode
        names = [c for c in (SCENARIO, COMPUTER) if c in needed]
        header.blockSignals(True)
        for place, column in enumerate(shown):
            if header.visualIndex(column) != place:
                header.moveSection(header.visualIndex(column), place)
        for column, wide in needed.items():
            header.setSectionResizeMode(column, modes.Fixed)
            header.resizeSection(column, wide)
        header.blockSignals(False)
        for column in names:
            header.setSectionResizeMode(column, modes.Fixed if tight else modes.Stretch)
        header.setStretchLastSection(not names)
        self.updateGeometries()

    def order(self) -> tuple[str, ...]:
        """The columns on the screen, from left to right."""
        header = self.horizontalHeader()
        places = [header.logicalIndex(v) for v in range(header.count())]
        return tuple(KEYS[c] for c in places if c != PICK and not self.isColumnHidden(c))

    def resizeEvent(self, event: QResizeEvent) -> None:  # noqa: N802 - Qt
        super().resizeEvent(event)
        if self.model() is not None and self.viewport().width() != self._fitted_to:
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
        self._shelf: Shelf | None = None
        """What was read of the scenario and the time chosen, before the other filters."""
        self._texts: dict[str, str] = {}
        self._typing = QTimer(self, singleShot=True, interval=PAUSE_MS)
        self._typing.timeout.connect(lambda: self._sift())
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
        self.clean_line = QWidget()
        self.clean_text = label("", "small")
        self.clean_line.setLayout(row(self.clean_text, link(tr("Rever"), self.clean_up), None,
                                      spacing=6))  # fmt: skip
        self.clean_line.hide()
        self.add(self.clean_line)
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
        self.search.textChanged.connect(lambda _: self._look_for())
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
        for each in (self.scenario_filter, self.period_filter):
            each.currentIndexChanged.connect(lambda _: self._fill())
        for each in self._in_panel():
            each.currentIndexChanged.connect(lambda _: self._sift())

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
        self.model = RunsModel(self.ctx.tokens, self)
        self.table = _Table()
        self.table.setModel(self.model)
        self.table.selectionModel().selectionChanged.connect(lambda *_: self._picked())
        self.table.setItemDelegateForColumn(PICK, _PickBox(self.ctx.tokens, self.table))
        self.table.setItemDelegateForColumn(STAR, _Star(self.ctx.tokens, self.table))
        self.table.horizontalHeader().setSortIndicator(WHEN, Qt.SortOrder.DescendingOrder)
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
        header.setSectionResizeMode(QHeaderView.ResizeMode.Fixed)
        header.setMinimumSectionSize(36)
        header.setResizeContentsPrecision(MEASURED_ROWS)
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
        self._sift()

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
            there = where.among((item.run for item in items), trait)
            unknown = None in there
            found = dict(sorted(known for known in there if known is not None))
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

    def _words_of(self, item: Measured, where: Scene, scenario: str) -> str:
        """Everything the search looks at in a run, kept while the same runs are on the screen."""
        run = item.run
        text = self._texts.get(run.id)
        if text is None:
            names = [known[1] for trait in Trait if (known := where.of(run, trait))]
            parts = (scenario, run.title, run.notes, run.router_name, run.isp_name_seen, *run.tags,
                     *names)  # fmt: skip
            text = self._texts[run.id] = _plain(" ".join(p for p in parts if p))
        return text

    def _sifted(self, shelf: Shelf, where: Scene) -> list[Measured]:
        """The runs that pass by every filter."""
        items = self._kept_by_saved(list(shelf.items))
        if tag := self.tag_filter.currentData():
            items = [m for m in items if tag in m.run.tags]
        for trait, combo in self.trait_filters.items():
            if (wanted := combo.currentData()) is not None:
                found = [(m, where.of(m.run, trait)) for m in items]
                items = [m for m, k in found if (UNKNOWN if k is None else k[0]) == wanted]
        if state := self.state_filter.currentData():
            items = [m for m in items if IN_STATE[state](m)]
        if words := _plain(self.search.text()).split():
            titles = shelf.titles
            texts = [self._words_of(m, where, titles.get(m.run.scenario_id, "")) for m in items]
            items = [
                m for m, text in zip(items, texts, strict=True) if all(w in text for w in words)
            ]
        return items

    def _look_for(self) -> None:
        """While the person types. With thousands of runs, only when they stop for a moment: the
        letters never wait for the table."""
        if self._shelf is None or len(self._shelf.items) > AT_ONCE:
            self._typing.start()
        else:
            self._sift()

    def _fill(self) -> None:
        """Read the runs of the scenario and the time chosen, and show the ones that pass."""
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
        self._texts.clear()
        self._shelf = Shelf(items, titles, where, since)
        if not self.in_trash:
            self._fill_traits(items, where)
        self._sift(fresh=True)

    def _sift(self, *, fresh: bool = False) -> None:
        """What is shown of what was read. ``fresh``: there are other runs, and the columns are
        measured again; while searching they stay as they are, which is also calmer to look at."""
        self._typing.stop()
        shelf = self._shelf
        if shelf is None or shelf.where is None:
            self._fill()
            return
        items = list(shelf.items)
        if not self.in_trash:
            items = self._sifted(shelf, shelf.where)
            only = "" if self.only else self.ctx.config.medium(self.scenario_filter.currentData())
            self.medium.select(only)
            self.medium.show_counts(media_count(items))
            items = by_medium(items, Medium(only) if only else None)
        self._label_more()
        self._fill_table(items, shelf.titles, shelf.where, shelf.since, fresh=fresh)
        self._show_mode(len(items))
        self._picked()
        self._suggest([m.run for m in items])

    def _suggest(self, runs: Sequence[Run]) -> None:
        """Of the ones on the screen, how many say less about the internet than they seem to."""
        self.suspects = [] if self.in_trash else suspects(runs, self.ctx.config.cleanup_since)
        count = sum(len(s.run_ids) for s in self.suspects)
        self.clean_line.setVisible(count > 0)
        self.clean_text.setText(
            trn("{n} destas medições pode ter sofrido com algo além da internet.",
                "{n} destas medições podem ter sofrido com algo além da internet.", count)
            .format(n=count)
        )  # fmt: skip

    def clean_up(self) -> None:
        dialog = CleanupDialog(self, self.suspects)
        if dialog.exec() != CleanupDialog.DialogCode.Accepted:
            return
        if dialog.keep:
            before = self.ctx.config
            self.ctx.save_config(before.with_(cleanup_since=utc_now()))
            self._fill()
            self.ctx.did(tr("Ficam como estão"), lambda: self._ask_again(before.cleanup_since))
        elif dialog.chosen:
            library.ignore(self.ctx, dialog.chosen, True)

    def _ask_again(self, since: str) -> None:
        self.ctx.save_config(self.ctx.config.with_(cleanup_since=since))
        self._fill()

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
        *,
        fresh: bool,
    ) -> None:
        picked = set(self.selected())
        header = self.table.horizontalHeader()
        column, order = header.sortIndicatorSection(), header.sortIndicatorOrder()
        if not WHEN <= column < len(COLUMNS):
            column, order = WHEN, Qt.SortOrder.DescendingOrder
        self.table.setUpdatesEnabled(False)
        header.blockSignals(True)
        header.setSortIndicator(column, order)
        header.blockSignals(False)
        self.model.show(Shelf(items, titles, where, since), column, order)
        # With a single computer, its name on every row would only take room.
        empty = {
            COMPUTER: len(where.computers) < 2,
            ROOM: not any(m.run.room for m in items),
            TAGS: not any(m.run.tags for m in items),
        }
        self.table.empty = frozenset(c for c, nothing in empty.items() if nothing)
        self.table.chosen = self.ctx.config.history_columns
        self.table.fit_columns(fresh=fresh)
        self._pick(picked)
        self.table.setUpdatesEnabled(True)

    # --- what is picked -------------------------------------------------------------------------

    def selected(self) -> list[str]:
        """Ids of the picked runs, in the order they are shown."""
        return [run.id for run in self._runs()]

    def shown(self) -> list[Run]:
        """What is on the list now, with its filters."""
        return [item.run for item in self.model.rows]

    def _runs(self) -> list[Run]:
        # By stretches: an index for each of thousands of rows was a tenth of a second each time.
        picked = {
            row
            for stretch in self.table.selectionModel().selection().toList()
            for row in range(stretch.top(), stretch.bottom() + 1)
        }
        return [self.model.rows[row].run for row in sorted(picked)]

    def _pick(self, run_ids: set[str]) -> None:
        places = self.model.places() if run_ids else {}
        rows = sorted(places[i] for i in run_ids if i in places)
        selection = QItemSelection()
        while rows:  # line after line, together
            count = next((n for n, r in enumerate(rows) if r != rows[0] + n), len(rows))
            selection.select(self.model.index(rows[0], PICK),
                             self.model.index(rows[count - 1], PICK))  # fmt: skip
            rows = rows[count:]
        flag = QItemSelectionModel.SelectionFlag
        self.table.selectionModel().select(selection, flag.ClearAndSelect | flag.Rows)

    def pick(self, run_ids: Sequence[str]) -> None:
        self._pick(set(run_ids))

    def _all_ignored(self) -> bool:
        runs = self._runs()
        return bool(runs) and all(run.ignored for run in runs)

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
        again = self._all_ignored()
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
        library.ignore(self.ctx, ids, not self._all_ignored())

    def star_selected(self) -> None:
        runs = self._runs()
        ids = [run.id for run in runs]
        if runs:
            library.star(self.ctx, ids, not all(run.starred for run in runs))

    def _star_one(self, index: QModelIndex) -> None:
        if index.column() == STAR and not self.in_trash:
            run_id = str(index.data(RUN_ROLE))
            library.star(self.ctx, [run_id], not index.data(SORT_ROLE))

    def tags_of_selected(self) -> TagsPopup | None:
        runs = self._runs()
        ids = [run.id for run in runs]
        if not runs:
            return None
        counts = Counter(tag for run in runs for tag in run.tags)
        share = {tag: n / len(runs) for tag, n in counts.items()}
        popup = TagsPopup(self, self.ctx.db.runs.tags(), share)
        popup.changed.connect(lambda tag, on: library.put_tag(self.ctx, ids, tag, on))
        popup.open_under(self.tools["tags"])
        return popup

    def room_of_selected(self) -> None:
        runs = self._runs()
        ids = [run.id for run in runs]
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
        before = {run.id: run.scenario_id for run in self._runs()}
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
