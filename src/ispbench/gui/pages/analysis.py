"""Análise: a panel with its filters, its sides, the conclusion in words and the charts behind it
(docs/plano/12, 12.13). The numbers are worked out in another thread by ``ispbench.explore``; this
screen only shows them and changes the question."""

from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import replace
from datetime import datetime, timedelta
from functools import partial
from typing import Any

from PySide6.QtCore import QPoint, Qt, QTimer, Signal
from PySide6.QtGui import QCursor, QKeySequence, QResizeEvent, QShortcut
from PySide6.QtWidgets import (
    QCheckBox,
    QColorDialog,
    QFrame,
    QInputDialog,
    QMenu,
    QWidget,
)  # fmt: skip

from ispbench import textfmt
from ispbench.analysis.compare import Outcome, lowered, sample
from ispbench.analysis.stability import word
from ispbench.domain.clock import utc_now
from ispbench.domain.flags import PORT_BELOW, PORT_SLOWED
from ispbench.domain.ids import new_id
from ispbench.domain.models import Arranged
from ispbench.explore import Board, Chart, Filter, Side, Table, View, fields, metrics
from ispbench.explore.answer import Answer, Leader, Notice
from ispbench.explore.board import CHARTS, COLUMNS, MOST_SIDES, loads
from ispbench.explore.explain import explain
from ispbench.explore.filters import METRIC, PRESETS, WHEN, between, describe, when_name
from ispbench.explore.panels import COMPARE, OTHERS, READY, ready, restored, suggested, usual
from ispbench.explore.sides import short_names
from ispbench.gui import dialogs, icons, palette, reports, takeaway
from ispbench.gui.adjust import WIDTH, AdjustDrawer
from ispbench.gui.analyst import Analyst
from ispbench.gui.chart_card import ChartCard
from ispbench.gui.choosers import (
    Chip,
    DatesPopup,
    Entry,
    ListPopup,
    chip_button,
    editor_for,
    filter_entries,
    metric_entries,
    split_entries,
)  # fmt: skip
from ispbench.gui.context import AppContext
from ispbench.gui.events import note as note_event
from ispbench.gui.lines_bar import Choice, LineSwitch, Segments, Tabs, named
from ispbench.gui.pages.analysis_dialogs import AssembleDialog, PanelsDialog, SideDialog
from ispbench.gui.widgets import (
    Card,
    Flow,
    LeaderTile,
    MediumPicker,
    Page,
    button,
    clear_layout,
    empty_state,
    grid,
    label,
    row,
)  # fmt: skip
from ispbench.i18n import N_, tr

WIDE = 1560
"""The charts may use more of a big window than words would."""
CARD = 400
"""The least width of a chart beside another."""
MOST_UNDO = 50
SLOW_MS = 350
"""After this long without an answer, the screen says it is working."""
ONLY_ONE = {
    "room": N_(
        "Só há medições de um cômodo. Diga em Início, no campo Onde, em que cômodo está antes de "
        "medir. As medições já feitas ganham um cômodo no Histórico."
    ),
    "computer": N_(
        "Todas as medições são do mesmo computador. Para comparar, meça também em outro e traga as "
        "medições dele com Exportar e Importar, em Configurações."
    ),
    "adapter": N_("Todas as medições usaram a mesma placa de rede."),
    "connection": N_("Todas as medições usaram o mesmo tipo de conexão."),
    "medium": N_(
        "Todas as medições usaram o mesmo meio de conexão. Meça também pelo outro, no mesmo "
        "cenário, para comparar cabo e Wi-Fi."
    ),
    "network": N_("Todas as medições foram na mesma rede."),
    "isp": N_("Todas as medições são da mesma operadora. Para comparar com outra, crie um segundo "
              "cenário para ela e meça nele."),
    "source": N_(
        "Para comparar cabo e Wi-Fi, meça pelos dois no mesmo cenário: cada conexão vira uma "
        "linha. Para comparar operadoras ou casas, crie um segundo cenário."
    ),
}  # fmt: skip
TAB_ICONS = {
    "one": "chart-line", "isps": "git-compare-arrows", "medium": "ethernet-port",
    "home": "door-open",
}  # fmt: skip
SPLITS = {
    "one": ("source",),
    "isps": ("scenario", "source"),
    "medium": ("medium", "connection"),
    "home": ("room",),
}
"""What each of the four comparisons may have as its lines. Separated by anything else, it is
another analysis, with the tools of one."""
MOST_SWITCHES = 10
"""Lines in sight to turn on; the others are in the list of "+ Linha"."""
Question = Board | Callable[[Table], Board]


def _short(text: str, most: int = 42) -> str:
    return text if len(text) <= most else text[: most - 1].rstrip() + "…"


class AnalysisPage(QWidget):
    open_run = Signal(str)
    see_example = Signal()
    show_runs = Signal(list, str)
    """The runs behind something, and what it is."""

    def __init__(self, ctx: AppContext) -> None:
        super().__init__()
        self.ctx = ctx
        self.board: Board | None = None
        self.answer: Answer | None = None
        self.saved: str | None = None
        """The id of the panel of the person's that is open."""
        self._undo: list[Board] = []
        self._redo: list[Board] = []
        self._why = ""
        self._pending: Question | None = None
        self.explaining = False
        self.cards: list[ChartCard] = []
        self.analyst = Analyst(ctx.db_path, self)
        self.analyst.answered.connect(self._answered)
        self.analyst.failed.connect(self._failed)
        self.page = Page(WIDE)
        self.page.setParent(self)
        self.drawer = AdjustDrawer(ctx.tokens, self)
        self.drawer.hide()
        self.drawer.changed.connect(self._view_changed)
        self.drawer.asked.connect(self._chart_asked)
        self.drawer.closed.connect(self.close_drawer)
        self._slow = QTimer(self, singleShot=True, interval=SLOW_MS)
        self._slow.timeout.connect(self._say_working)
        self._build()
        for keys, act in (
            (QKeySequence.StandardKey.Redo, self.redo),  # the window has the way back
        ):
            shortcut = QShortcut(QKeySequence(keys), self)
            shortcut.setContext(Qt.ShortcutContext.WidgetWithChildrenShortcut)
            shortcut.activated.connect(act)

    # --- the fixed parts ------------------------------------------------------------------------

    def _build(self) -> None:
        t, page = self.ctx.tokens, self.page
        self.title = label(tr("Análise"), "h1", wrap=False)
        self.tabs = Tabs(t, [(r.key, r.title, TAB_ICONS[r.key], tr(r.question)) for r in COMPARE])
        self.tabs.chosen.connect(self.open_ready)
        self.tabs.asked.connect(self._pick_panel)
        self.question = label("", "muted")
        self.save_button = button(tr("Salvar"), icon_name="bookmark", tokens=t)
        self.save_button.clicked.connect(lambda: self._menu(self._save_menu(), self.save_button))
        self.export_button = button(tr("Exportar"), icon_name="download", tokens=t)
        self.export_button.clicked.connect(
            lambda: self._menu(self._export_menu(), self.export_button)
        )
        head = row(self.title, None, self.save_button, self.export_button)
        page.add(page.fold(head))
        page.add(self.tabs)
        page.add(self.question)

        bar = Card(margins=(18, 14, 18, 14))
        bar.body.setSpacing(12)
        self.medium = MediumPicker(t)
        self.medium.chosen.connect(self._look_only_at)
        self.count = label("", "muted", wrap=False)
        self.add_filter = chip_button(tr("Filtro"), t, "plus", on_click=self._pick_filter)
        self.add_filter.setAccessibleName(tr("Mais um filtro"))
        self.filters = Flow()
        self.filters.show_only([self.medium, self.add_filter, self.count])
        holder = QWidget()
        holder.setLayout(self.filters)
        bar.add(holder)
        self.split_button = chip_button("", t, "git-compare-arrows", on_click=self._pick_split)
        self.add_side = chip_button(tr("Linha"), t, "plus", on_click=self._pick_side)
        self.add_side.setAccessibleName(tr("Mais uma linha"))
        self.lines_word = label(tr("Linhas"), "muted", wrap=False)
        self.sides_line = Flow()
        holder = QWidget()
        holder.setLayout(self.sides_line)
        bar.add(holder)
        self.even = QCheckBox(tr("Igualar condições"))
        self.even.setToolTip(
            tr(
                "Deixa em todas as linhas só o que dá para comparar: as mesmas horas, os mesmos "
                "dias da semana, cabo com cabo e o mesmo teste de velocidade."
            )
        )
        self.even.clicked.connect(lambda on: self.change(even=on))
        self.sides_line.show_only([self.lines_word, self.split_button, self.add_side, self.even])
        page.add(bar)

        self.summary = Card(margins=(24, 20, 24, 20))
        page.add(self.summary)
        self.holder = QWidget()
        self.area = grid(3, 18)
        self.holder.setLayout(self.area)
        page.add(self.holder)
        page.fit(self.holder, self._arrange)
        self.add_chart = chip_button(tr("Gráfico"), t, "plus", on_click=self._pick_chart)
        self.columns = QFrame()
        self.columns.setProperty("role", "segments")
        self.columns.setLayout(row(spacing=2))
        self._column_buttons = {}
        for n in COLUMNS:
            choice = chip_button(str(n), t, on_click=lambda _, n=n: self.change(columns=n))  # type: ignore[misc]
            choice.setProperty("role", "segment")
            choice.setCheckable(True)
            choice.setAccessibleName(
                tr("Um gráfico por linha") if n == 1 else tr("{n} gráficos por linha").format(n=n)
            )
            choice.setToolTip(choice.accessibleName())
            layout = self.columns.layout()
            assert layout is not None  # noqa: S101 - for the type checker
            layout.addWidget(choice)
            self._column_buttons[n] = choice
        page.add(row(self.add_chart, None, self.columns))
        page.body.addStretch(1)
        for part in (self.summary, self.holder, self.columns, self.add_chart):
            part.hide()

    def resizeEvent(self, event: QResizeEvent) -> None:  # noqa: N802 - Qt
        super().resizeEvent(event)
        self._place()

    def _place(self) -> None:
        """The drawer beside the charts, or over them in a narrow window."""
        room = self.width() - (WIDTH if self.drawer.isVisibleTo(self) else 0)
        self.page.setGeometry(0, 0, room if room >= 700 else self.width(), self.height())
        self.drawer.setGeometry(self.width() - WIDTH, 0, WIDTH, self.height())
        self.drawer.raise_()

    # --- asking ---------------------------------------------------------------------------------

    def refresh(self) -> None:
        """New runs, or the first time: the same question again."""
        self._ask(self._pending or self.board or self._opening())

    def preload(self) -> None:
        """Read the runs while nobody is waiting, so the screen opens at once."""
        if self.board is None and self._pending is None:
            self.refresh()

    def _opening(self) -> Question:
        """The panel that was open the last time."""
        key = self.ctx.config.panel
        mine = self.ctx.db.boards.get(key)
        if mine is not None:
            try:
                board = Board.from_dict(mine.data).with_(name=mine.name)
            except ValueError:
                pass
            else:
                self.saved = mine.id
                return board
        return self._ready(key if any(r.key == key for r in READY) else "")

    def _ready(self, key: str, when: Filter | None = None) -> Question:
        """A ready-made panel, looking inside the active home; without a ``key``, the comparison
        there is most to see in."""
        medium = self.ctx.config.medium(None)
        home = self.ctx.config.active_scenario or ""

        def make(table: Table) -> Board:
            board = ready(key or usual(table), table, home)
            if medium and board.ready not in SPLITS and board.filter("medium") is None:
                board = board.only(medium)
            return board if when is None else board.with_filter(when)

        return make

    def _ask(self, question: Question) -> None:
        self._pending = question
        self._slow.start()
        self.analyst.ask(question)

    def change(self, **changes: Any) -> None:
        if self.board is not None:
            self.show_board(self.board.with_(**changes))

    def show_board(self, board: Board) -> None:
        """Another question; the one before stays one Ctrl+Z away."""
        if board == self.board:
            return
        if self.board is not None:
            self._undo.append(self.board)
            del self._undo[:-MOST_UNDO]
            self._redo.clear()
        self.board = board
        self._ask(board)

    def undo(self) -> bool:
        return self._go_back(self._undo, self._redo)

    def redo(self) -> None:
        self._go_back(self._redo, self._undo)

    def _go_back(self, source: list[Board], target: list[Board]) -> bool:
        if not source or self.board is None:
            return False
        target.append(self.board)
        self.board = source.pop()
        self._ask(self.board)
        return True

    def show_metric(self, metric: str) -> None:
        """One number of every line, in the comparison that is open."""
        views = (View(Chart.DAY, metric, summary="mean", wide=True),
                 View(Chart.TIME, metric, wide=True), View(Chart.SPREAD, metric),
                 View(Chart.WEEK, metric))  # fmt: skip
        if self.board is not None:
            self.show_board(self.board.with_(views=views))
        else:
            self._elsewhere(lambda table: ready(usual(table), table).with_(views=views))

    def open_ready(self, key: str) -> None:
        """The dates stay: they are about what is being looked at, not about how."""
        when = self.board.filter(WHEN) if self.board is not None else None
        self.saved = None
        self._why = ""
        self._remember(key)
        self._start(self._ready(key, when if key in SPLITS else None))

    def open_saved(self, item: Arranged) -> None:
        try:
            board = Board.from_dict(item.data).with_(name=item.name)
        except ValueError as exc:
            dialogs.inform(self, tr("Não deu para abrir este painel"), str(exc), error=True)
            return
        self.saved = item.id
        self._remember(item.id)
        self._start(board)

    def _start(self, question: Question) -> None:
        self.close_drawer()
        self.explaining = False
        if self.board is not None:
            self._undo.append(self.board)
        self.board = None
        self._ask(question)
        self.page.verticalScrollBar().setValue(0)

    def _remember(self, key: str) -> None:
        if key != self.ctx.config.panel:
            self.ctx.save_config(self.ctx.config.with_(panel=key))

    # --- opened from other screens --------------------------------------------------------------

    def choose(self, first: str, second: str) -> None:
        """Two sides, as the other screens call them: a scenario, or one of its connections."""

        def make(table: Table) -> Board:
            names = list(table.names("source"))

            def own(wanted: str) -> str:
                scenario = wanted.partition("|")[0]
                kin = [n for n in names if n.partition("|")[0] == scenario]
                return wanted if wanted in names else (kin or [wanted])[0]

            picked = tuple(dict.fromkeys((own(first), own(second))))
            board = ready("isps", table).without("medium")
            return board.with_(split="source", picked=picked, reference=picked[0])

        self._elsewhere(make)

    def choose_rooms(self, scenario_id: str, first: str, second: str) -> None:
        def make(table: Table) -> Board:
            return ready("home", table, scenario_id).with_(picked=(first, second),
                                                           reference=first)  # fmt: skip

        self._elsewhere(make)

    def choose_event(self, event_id: str) -> None:
        self._elsewhere(lambda table: ready("event", table).with_(split=fields.EVENT + event_id))

    def look_at(self, wanted: Sequence[Filter]) -> None:
        """The usual panel with these filters: from the history."""
        self._elsewhere(lambda table: ready("free", table).with_(filters=tuple(wanted)))

    def _elsewhere(self, question: Question) -> None:
        self.saved = None
        self._why = ""
        self._start(question)

    # --- the answer -----------------------------------------------------------------------------

    def _say_working(self) -> None:
        if self.analyst.busy:
            self.count.setText(tr("Calculando…"))
            if self.answer is None:
                self.question.setText(tr("Lendo as medições…"))

    def _failed(self, text: str) -> None:
        self._slow.stop()
        self._pending = None
        self.question.setText(tr("Não deu para calcular: {error}").format(error=text))

    def _answered(self, found: Answer) -> None:
        self._slow.stop()
        self._pending = None
        self.answer, self.board = found, found.board
        self._show_head(found)
        self._show_filters(found)
        self._show_sides(found)
        self._show_summary(found)
        self._show_charts(found)
        if self.drawer.isVisibleTo(self):
            self._fill_drawer()

    def _show_head(self, found: Answer) -> None:
        board = found.board
        name = board.name or tr("Análise")
        own = self.saved is not None or board.ready not in SPLITS
        self.tabs.select("" if own else board.ready, f"{name} •" if self._changed() else name)
        about = next((r for r in READY if r.key == board.ready), None)
        text = tr(about.question) if about is not None and not self.saved else board.note
        self.question.setText(text)
        self.question.setVisible(bool(text))

    def _changed(self) -> bool:
        """Whether a saved panel has something not saved yet."""
        if self.saved is None or self.board is None:
            return False
        item = self.ctx.db.boards.get(self.saved)
        return item is not None and dict(item.data) != self.board.to_dict()

    # --- filters --------------------------------------------------------------------------------

    def _show_filters(self, found: Answer) -> None:
        t, board, table = self.ctx.tokens, found.board, found.table
        kind = self._kind(board)
        context, shown_already = self._context(found, kind) if kind else ([], set())
        self.medium.setVisible(not kind)
        self.medium.select(board.medium)
        self.medium.show_counts({k or None: n for k, n in found.media.items()})
        when = board.filter(WHEN)
        text = describe(when, table) if when else tr("Qualquer data")
        chip = Chip(_short(text), t, removable=when is not None, tip=text, faded=when is None)
        chip.opened.connect(lambda: self._pick_when(chip))
        chip.removed.connect(lambda: self.show_board(board.without(WHEN)))
        self.when_chip = chip
        chips = [chip]
        for wanted in board.filters:
            if wanted.field == WHEN or (wanted.field == "medium" and board.medium):
                continue
            if wanted.field in shown_already and not wanted.exclude:
                continue
            text = describe(wanted, table)
            name = fields.named(wanted.field).title if fields.known(wanted.field) else ""
            chip = Chip(_short(text), t, tip=f"{name}: {text}" if name else text)
            chip.opened.connect(partial(self._edit_filter, wanted, chip))
            chip.removed.connect(partial(self._without, wanted.field))
            chips.append(chip)
        shown, total = (textfmt.number(n, 0) for n in (found.shown, found.total))
        text = tr("{n} de {total} medições").format(n=shown, total=total)
        self.count.setText(text)
        self.filters.show_only([self.medium, *context, *chips, self.add_filter, self.count])

    # --- what is held equal ---------------------------------------------------------------------

    @staticmethod
    def _kind(board: Board) -> str:
        """Which of the four comparisons it still is, after whatever was changed in it."""
        found = board.ready if board.split in SPLITS.get(board.ready, ()) else ""
        return "" if board.sides else found

    def _context(self, found: Answer, kind: str) -> tuple[list[QWidget], set[str]]:
        """The controls of a comparison: what is the same for every line. And the filters they
        already show, which then have no chip."""
        board, table, t = found.board, found.table, self.ctx.tokens
        parts: list[QWidget] = []
        shown = {"scenario", "medium"} if kind != "isps" else {"medium"}
        homes = table.names("scenario")
        if kind != "isps" and len(homes) > 1:
            now = board.filter("scenario")
            key = now.values[0] if now and len(now.values) == 1 else ""
            self.home_choice = Choice(t, _short(homes.get(key, tr("Todas"))), tr("Internet"))
            self.home_choice.clicked.connect(self._pick_home)
            parts.append(named(tr("Internet"), self.home_choice))
        if kind == "isps":
            by = {"": tr("Os dois, separados"), "ethernet": tr("Cabo"), "wifi": tr("Wi-Fi")}
            icon_names = {"": "", "ethernet": "ethernet-port", "wifi": "wifi"}
            options = [
                (value, f"{by[value]} · {textfmt.number(found.media.get(value, 0), 0)}"
                 if value else by[value], icon_names[value])
                for value in ("ethernet", "wifi", "")
            ]  # fmt: skip
            self.by = Segments(t, tr("Meio"), options, board.medium)
            self.by.chosen.connect(self._isps_by)
            parts.append(named(tr("Meio"), self.by))
        if kind == "medium":
            options = [("medium", tr("Cabo e Wi-Fi"), ""),
                       ("connection", tr("Cada tipo de Wi-Fi"), "")]  # fmt: skip
            self.by = Segments(t, tr("Uma linha para"), options, board.split)
            self.by.chosen.connect(lambda split: self.change(split=split, picked=(), reference=""))
            parts.append(named(tr("Uma linha para"), self.by))
        if kind == "home":
            bands = table.counts("band", board.filters)
            names = table.names("band")
            now = board.filter("band")
            if len(bands) > 1 or now is not None:
                shown.add("band")
                options = [("", tr("Todo o Wi-Fi"), ""), *((k, names[k], "") for k in names)]
                self.by = Segments(t, tr("Por"), options, now.values[0] if now else "")
                self.by.chosen.connect(
                    lambda band: self._set_filter(Filter("band", (band,) if band else ()))
                )
                parts.append(named(tr("Por"), self.by))
        rooms = table.counts("room", board.filters)
        now = board.filter("room")
        if kind in ("one", "isps") and board.medium != "ethernet" and (len(rooms) > 1 or now):
            shown.add("room")
            text = describe(now, table) if now else tr("Todos")
            self.room_choice = Choice(t, _short(text, 28), tr("Cômodo"))
            self.room_choice.clicked.connect(
                lambda: self._edit_filter(now or Filter("room"), self.room_choice)
            )
            parts.append(named(tr("Cômodo"), self.room_choice))
        return parts, shown

    def _isps_by(self, medium: str) -> None:
        """Apart, never added up: a line by the cable and another by each Wi-Fi."""
        if self.board is None:
            return
        split = "scenario" if medium else "source"
        board = self.board.only(medium).with_(split=split, picked=(), reference="")
        self.show_board(board.without("room") if medium == "ethernet" else board)

    def _pick_home(self) -> ListPopup | None:
        if self.answer is None or self.board is None:
            return None
        table = self.answer.table
        counts = table.counts("scenario")
        entries = [
            Entry(key, name, note=textfmt.number(counts[key], 0))
            for key, name in table.names("scenario").items()
        ]
        now = self.board.filter("scenario")
        popup = ListPopup(self, self.ctx.tokens, tr("Internet"), entries,
                          now.values[0] if now else "")  # fmt: skip
        popup.chosen.connect(self.look_inside)
        popup.open_under(self.home_choice)
        return popup

    def look_inside(self, scenario_id: str) -> None:
        """The same comparison, in another home."""
        if self.board is None or self.answer is None:
            return
        board = ready(self.board.ready, self.answer.table, scenario_id)
        when = self.board.filter(WHEN)
        board = board.with_(views=self.board.views, columns=self.board.columns)
        self.show_board(board.with_filter(when) if when is not None else board)

    def _without(self, field: str) -> None:
        if self.board is not None:
            self.show_board(self.board.without(field))

    def _look_only_at(self, medium: str) -> None:
        self._why = ""
        self.ctx.save_config(self.ctx.config.with_medium(None, medium))
        if self.board is not None:
            self.show_board(self.board.only(medium))

    def _set_filter(self, wanted: Filter) -> None:
        if self.board is not None:
            self.show_board(self.board.with_filter(wanted))

    def _pick_when(self, anchor: QWidget) -> ListPopup | None:
        if self.answer is None or self.board is None:
            return None
        table, board = self.answer.table, self.board
        others = board.without(WHEN).filters

        def many(value: str) -> str:
            return textfmt.number(sum(table.mask((*others, Filter(WHEN, (value,))))), 0)

        entries = [Entry("", tr("Qualquer data"))]
        entries += [Entry(key, tr(name), note=many(key)) for key, name in PRESETS]
        entries.append(Entry("dates", tr("De um dia a outro…")))
        for event in table.around.events[:8]:
            for side in ("before", "after"):
                key = f"event:{event.id}:{side}"
                entries.append(Entry(key, _short(when_name(key, table), 60), tr("Eventos anotados"),
                                     many(key)))  # fmt: skip
        popup = ListPopup(self, self.ctx.tokens, tr("Quando"), entries, board.when)
        popup.chosen.connect(partial(self._take_when, anchor))
        popup.open_under(anchor)
        return popup

    def _take_when(self, anchor: QWidget, key: str) -> None:
        if key != "dates":
            self._set_filter(Filter(WHEN, (key,) if key else ()))
            return
        today = datetime.now().astimezone().date()
        popup = DatesPopup(self, self.ctx.tokens, today - timedelta(days=30), today)
        popup.changed.connect(self._set_filter)
        popup.open_under(self.when_chip)
        del anchor

    def _pick_filter(self, anchor: QWidget) -> ListPopup | None:
        if self.answer is None:
            return None
        table = self.answer.table
        entries = [
            Entry(f"saved:{f.id}", f.name, tr("Guardados")) for f in self.ctx.db.filters.list()
        ]
        entries += filter_entries(table)
        entries += [
            replace(e, group=tr("Valor de: {subject}").format(subject=e.group))
            for e in metric_entries(table, prefix=METRIC)
        ]
        popup = ListPopup(self, self.ctx.tokens, tr("Mais um filtro"), entries)
        popup.chosen.connect(self._new_filter)
        popup.open_under(anchor)
        return popup

    def _new_filter(self, key: str) -> None:
        if key.startswith("saved:"):
            self._use_saved_filters(key.removeprefix("saved:"))
        elif self.board is not None:
            self._edit_filter(self.board.filter(key) or Filter(key), self.add_filter)

    def _edit_filter(self, wanted: Filter, anchor: QWidget) -> QWidget | None:
        if self.answer is None or self.board is None:
            return None
        table = self.answer.table
        counts = {}
        if not wanted.field.startswith(METRIC) and fields.known(wanted.field):
            counts = dict(table.counts(wanted.field, self.board.filters))
        popup = editor_for(self, self.ctx.tokens, table, wanted, counts)
        popup.changed.connect(self._set_filter)
        popup.open_under(anchor)
        return popup

    def _use_saved_filters(self, item_id: str) -> None:
        item = self.ctx.db.filters.get(item_id)
        if item is None or self.board is None:
            return
        board = self.board
        try:
            for data in item.data.get("filters", ()):
                board = board.with_filter(Filter.from_dict(data))
        except (ValueError, TypeError) as exc:
            dialogs.inform(self, tr("Não deu para usar este filtro"), str(exc), error=True)
            return
        self.show_board(board)

    def save_filters(self) -> None:
        if self.board is None or not self.board.filters:
            self.ctx.say(tr("Não há nenhum filtro ligado"))
            return
        table = self.answer.table if self.answer else None
        usual = _short(", ".join(describe(f, table) for f in self.board.filters), 60)
        name, ok = QInputDialog.getText(self, tr("Guardar os filtros"), tr("Nome"), text=usual)
        if not ok or not name.strip():
            return
        now = utc_now()
        same = next((f for f in self.ctx.db.filters.list() if f.name == name.strip()), None)
        self.ctx.db.filters.save(
            Arranged(
                id=same.id if same else new_id(),
                name=name.strip(),
                data={"filters": [f.to_dict() for f in self.board.filters]},
                created_at=same.created_at if same else now,
                updated_at=now,
            )
        )
        self.ctx.say(tr("Filtros guardados: {name}").format(name=name.strip()))

    # --- sides ----------------------------------------------------------------------------------

    def _show_sides(self, found: Answer) -> None:
        """A switch for each line there could be. The separation by anything else is for the
        panels that are not one of the four comparisons."""
        board = found.board
        several = len(found.sides) > 1
        self.even.setChecked(board.even)
        self.even.setVisible(several)
        if board.sides:
            chips = self._own_lines(found)
        else:
            chips = self._switches(found) if board.split else []
        self.add_side.setVisible(bool(board.split or board.sides))
        kind = self._kind(board)
        if not kind:
            name = tr("linhas sob medida") if board.sides else (
                fields.named(board.split).title if board.split else tr("nada")
            )  # fmt: skip
            text = tr("Separar por: {what}").format(what=_short(lowered(name), 34))
            if board.sides and board.ready in SPLITS:
                text = tr("Voltar às linhas da aba")
            self.split_button.setText(f" {text}")
            self.split_button.setAccessibleName(text)
        self.split_button.setVisible(not kind)
        self.lines_word.setText(tr("Conexão") if kind == "one" else tr("Linhas"))
        self.lines_word.setVisible(bool(chips))
        self.sides_line.show_only(
            [self.split_button, self.lines_word, *chips, self.add_side, self.even]
        )

    def _switches(self, found: Answer) -> list[QWidget]:
        t, board = self.ctx.tokens, found.board
        sides = {s.key: s for s in found.sides}
        some = [c for c in found.choices if c.chosen or c.count]
        most = sorted(some, key=lambda c: (not c.chosen, -c.count))[:MOST_SWITCHES]
        shown = [c for c in some if c in most]
        texts = short_names([c.name for c in shown])
        chips: list[QWidget] = []
        for choice, text in zip(shown, texts, strict=True):
            side = sides.get(choice.key)
            on = choice.chosen and side is not None
            tip = "" if text == choice.name else choice.name
            if on and side is not None and side.place == found.sides[0].place and len(sides) > 2:
                tip = f"{choice.name}\n" + tr("As outras são comparadas com esta.")
            chip = LineSwitch(
                t, _short(board.names.get(choice.key) or text),
                len(side.rows) if side is not None else choice.count, on=on,
                color=palette.shade(t, side.color) if side is not None else "", tip=tip,
            )  # fmt: skip
            chip.toggled.connect(partial(self.switch_line, choice.key))
            chip.asked.connect(partial(self._side_menu, choice.key, chip))
            chips.append(chip)
        return chips

    def _own_lines(self, found: Answer) -> list[QWidget]:
        """The ones made by hand: there is no list of others to turn on."""
        t = self.ctx.tokens
        chips: list[QWidget] = []
        for side in found.sides:
            text = f"{_short(side.name)} · {textfmt.number(len(side.rows), 0)}"
            chip = Chip(text, t, color=palette.shade(t, side.color),
                        removable=len(found.sides) > 1, tip=side.name)  # fmt: skip
            chip.opened.connect(partial(self._side_menu, side.key, chip))
            chip.removed.connect(partial(self._drop_side, side.key))
            chips.append(chip)
        return chips

    def switch_line(self, key: str) -> None:
        """On or off; in "Uma conexão", this one in the place of the other."""
        if self.board is None or self.answer is None:
            return
        now = [c.key for c in self.answer.choices if c.chosen]
        if self._kind(self.board) == "one":
            self.change(picked=(key,), reference="")
        elif key in now:
            if len(now) > 1:
                self._drop_side(key)
            else:
                self.ctx.say(tr("O gráfico precisa de pelo menos uma linha"))
        elif len(now) >= MOST_SIDES:
            self.ctx.say(
                tr("São no máximo {n} linhas no mesmo gráfico: tire uma antes").format(n=MOST_SIDES)
            )
        else:
            self.change(
                picked=tuple(c.key for c in self.answer.choices if c.chosen or c.key == key)
            )
        # A switch that was clicked and did not change must not look as if it had.
        self._show_sides(self.answer)

    def only_line(self, key: str) -> None:
        """This connection by itself, in the same charts."""
        self.change(picked=(key,), reference="")

    def _pick_split(self, anchor: QWidget) -> ListPopup | None:
        if self.answer is None or self.board is None:
            return None
        if self.board.sides and self.board.ready in SPLITS:
            self.open_ready(self.board.ready)
            return None
        popup = ListPopup(self, self.ctx.tokens, tr("Separar por"),
                          split_entries(self.answer.table), self.board.split)  # fmt: skip
        popup.chosen.connect(self.split_by)
        popup.open_under(anchor)
        return popup

    def split_by(self, key: str) -> None:
        self.change(split=key, sides=(), picked=(), reference="", names={}, colors={})

    def _keys(self) -> list[str]:
        """The sides on the screen, in order."""
        return [s.key for s in self.answer.sides] if self.answer else []

    def _drop_side(self, key: str) -> None:
        board = self.board
        if board is None:
            return
        if board.sides:
            place = int(key.partition(":")[2])
            self.change(sides=tuple(s for i, s in enumerate(board.sides) if i != place))
            return
        left = tuple(k for k in self._keys() if k != key)
        if left:
            self.change(picked=left, reference="" if board.reference == key else board.reference)

    def _pick_side(self, anchor: QWidget) -> ListPopup | None:
        """What did not fit among the switches, and one made to measure."""
        if self.answer is None:
            return None
        entries = [
            Entry(c.key, _short(c.name, 60), note=textfmt.number(c.count, 0), enabled=c.count > 0)
            for c in self.answer.choices
            if c.key not in self._keys()
        ]
        if len(entries) <= MOST_SWITCHES and self.board is not None and self._kind(self.board):
            entries = []  # they are all in sight already
        if not entries:
            self.edit_side(None)
            return None
        entries.append(Entry("own", tr("Uma linha sob medida…")))
        popup = ListPopup(self, self.ctx.tokens, tr("Mais uma linha"), entries)
        popup.chosen.connect(self._add_side)
        popup.open_under(anchor)
        return popup

    def _add_side(self, key: str) -> None:
        if key == "own":
            self.edit_side(None)
        else:
            self.switch_line(key)

    def _by_hand(self) -> Board | None:
        """The panel with each line as filters of its own. What was the same for all of them (whose
        internet, by what, where) goes into each, so a new one can be of somewhere else."""
        board, answer = self.board, self.answer
        if board is None or answer is None or board.sides:
            return board
        equal = tuple(
            f for f in board.filters
            if f.field in ("scenario", "medium", "room", "band") and not f.exclude
        )  # fmt: skip
        own = (lambda key: (Filter(board.split, (key,)),)) if board.split else (lambda _: ())
        return board.with_(
            sides=tuple(Side(s.name, (*own(s.key), *equal), s.color) for s in answer.sides)
            if board.split
            else (),
            filters=tuple(f for f in board.filters if f not in equal),
            picked=(), reference="", names={}, colors={},
        )  # fmt: skip

    def edit_side(self, place: int | None) -> None:
        board = self._by_hand()
        if self.answer is None or board is None:
            return
        sides = list(board.sides)
        dialog = SideDialog(
            self.ctx, self, self.answer.table, sides[place] if place is not None else None
        )
        if dialog.exec() and dialog.side is not None:
            if place is None:
                sides.append(dialog.side)
            else:
                sides[place] = dialog.side
            self.show_board(board.with_(sides=tuple(sides)))
        dialog.deleteLater()

    def _side_menu(self, key: str, chip: QWidget) -> None:
        self._menu(self.side_menu(key), chip)

    def side_menu(self, key: str) -> QMenu:
        menu, t, board = QMenu(self), self.ctx.tokens, self.board
        side = next((s for s in self.answer.sides if s.key == key), None) if self.answer else None
        if side is None or board is None:
            return menu
        place = self._keys().index(key)

        def add(icon_name: str, text: str, act: Callable[[], object]) -> None:
            menu.addAction(icons.icon(icon_name, t.text_muted, 16), text, act)

        add("pencil", tr("Mudar o nome…"), lambda: self._rename_side(key, side.name))
        colors = menu.addMenu(icons.icon("palette", t.text_muted, 16), tr("Cor"))
        from ispbench.explore.sides import COLORS

        names = (N_("Azul"), N_("Laranja"), N_("Verde"), N_("Rosa"), N_("Azul-claro"),
                 N_("Vermelho"))  # fmt: skip
        for color, name in zip(COLORS, names, strict=True):
            mark = icons.pixmap("square", palette.shade(t, color), 16, stroke=8)
            colors.addAction(mark, tr(name), partial(self.color_side, key, color))
        colors.addSeparator()
        colors.addAction(tr("Outra cor…"), lambda: self._other_color(key, side.color))
        if len(self._keys()) > 2 and place > 0 and not board.sides:
            keys = tuple(self._keys())
            add("flag", tr("Comparar as outras com esta"),
                lambda: self.change(picked=keys, reference=key))  # fmt: skip
        if board.sides:
            add("sliders-horizontal", tr("Mudar os filtros…"), lambda: self.edit_side(place))
        add("rotate-ccw-clock", tr("Ver estas medições"),
            lambda: self._runs_of(side.rows, side.name))  # fmt: skip
        if len(self._keys()) > 1:
            if not board.sides:
                add("chart-line", tr("Ver só esta linha"), lambda: self.only_line(key))
            menu.addSeparator()
            add("x", tr("Tirar esta linha"), lambda: self._drop_side(key))
        return menu

    def _rename_side(self, key: str, now: str) -> None:
        name, ok = QInputDialog.getText(self, tr("Mudar o nome"), tr("Nome"), text=now)
        if ok:
            self.name_side(key, name.strip()[:80])

    def name_side(self, key: str, name: str) -> None:
        self._side_with(key, name=name)

    def color_side(self, key: str, color: str) -> None:
        self._side_with(key, color=color)

    def _side_with(self, key: str, *, name: str | None = None, color: str = "") -> None:
        board = self.board
        if board is None:
            return
        if board.sides:
            place = int(key.partition(":")[2])
            side = board.sides[place]
            side = replace(side, name=name or side.name, color=color or side.color)
            self.change(sides=(*board.sides[:place], side, *board.sides[place + 1 :]))
            return
        if color:
            self.change(colors={**board.colors, key: color})
        elif name is not None:
            names = {k: v for k, v in board.names.items() if k != key}
            self.change(names={**names, key: name} if name else names)

    def _other_color(self, key: str, now: str) -> None:
        chosen = QColorDialog.getColor(now, self, tr("Cor"))
        if chosen.isValid():
            self.color_side(key, chosen.name().upper())

    # --- in short -------------------------------------------------------------------------------

    def _show_summary(self, found: Answer) -> None:
        t, card = self.ctx.tokens, self.summary
        clear_layout(card.body)
        card.show()
        waiting = self._waiting(found)
        if waiting is not None:
            card.hide()
            clear_layout(self.area)
            self.cards = []
            self.area.addWidget(waiting, 0, 0, 1, 3)
            return
        if found.headline:
            headline = label(found.headline, "h3")
            headline.setAccessibleName(found.headline)
            card.add(headline)
        if found.detail:
            card.add(label(found.detail, "muted"))
        if found.leaders:
            tiles = QWidget()  # they go together, and the page stops arranging them
            tiles.setLayout(
                self.page.flow([self._leader(found, one) for one in found.leaders], most=4)
            )
            card.add(tiles)
        notices = list(found.notices)
        if self._why and found.board.medium:
            notices.insert(0, Notice(self._why))
        split = found.board.split
        kind = self._kind(found.board)
        if len(found.sides) < 2 and split and not found.board.sides and kind != "one":
            text = ONLY_ONE.get(split, N_("Só há uma linha para comparar."))
            if split.startswith(fields.EVENT):
                text = N_("Falta uma das linhas: ainda não há medições de antes ou de depois do "
                          "evento.")  # fmt: skip
            notices.append(Notice(tr(text)))
        clash = palette.too_close([palette.shade(t, s.color) for s in found.sides])
        if clash is not None and any(s.key in found.board.colors for s in found.sides):
            a, b = (found.sides[i].name for i in clash)
            notices.append(Notice(tr(
                "As cores de {a} e {b} se parecem, e quem é daltônico pode confundir."
            ).format(a=a, b=b)))  # fmt: skip
        for notice in notices:
            card.add(self._notice(notice))
        if found.left_out:
            card.add(label(tr("Ficaram fora da comparação: {what}.").format(
                what="; ".join(found.left_out)), "small"))  # fmt: skip
        if found.not_even and not found.notices:
            card.add(label(tr("Não deu para igualar: {what}.").format(
                what=", ".join(found.not_even)), "small"))  # fmt: skip
        if len(found.sides) > 1:
            text = tr("Esconder a explicação") if self.explaining else tr("Explicar esta diferença")
            more = button(text, icon_name="search", tokens=t, on_click=self.toggle_explanation)
            card.add(row(more, None))
            if self.explaining:
                card.add(self._explanation(found))
        if not card.body.count():
            card.hide()

    def _leader(self, found: Answer, one: Leader) -> QWidget:
        """One of the four main numbers: who is ahead and by how much. A click goes to its chart."""
        about = metrics.named(one.metric)
        unit = about.unit
        titles = {
            "latency_ms": (N_("Menor latência"), N_("Latência")),
            "download_mbps": (N_("Maior download"), N_("Download")),
            "upload_mbps": (N_("Maior upload"), N_("Upload")),
            "stability": (N_("Mais estável"), N_("Estabilidade")),
        }
        title, alone = titles[one.metric]
        value = textfmt.unit(one.value, unit)
        if one.metric == "stability":
            value = f"{value} · {word(one.value)}"
        other = "" if one.second_value is None else textfmt.unit(one.second_value, unit)
        match one.outcome:
            case None:
                detail = self._of_the_plan(found, one)
            case Outcome.B_BETTER:
                far = textfmt.unit(abs(one.value - (one.second_value or 0.0)), unit)
                more = tr("{far} a mais que {name}") if about.higher_is_better else tr(
                    "{far} a menos que {name}")  # fmt: skip
                detail = more.format(far=far, name=one.second)
            case Outcome.SAME:
                detail = tr("diferença pequena; {name} tem {value}").format(
                    name=one.second, value=other
                )
            case Outcome.FEW_DATA:
                detail = tr("poucos dias; {name} tem {value}").format(name=one.second, value=other)
            case _:
                detail = tr("sem certeza; {name} tem {value}").format(name=one.second, value=other)
        if one.last:
            worst = textfmt.unit(one.last_value, unit)
            detail += "\n" + tr("o pior: {name} ({value})").format(name=one.last, value=worst)
        color = palette.shade(self.ctx.tokens, found.sides[0].color)
        for side in found.sides:
            if side.place == one.side:
                color = palette.shade(self.ctx.tokens, side.color)
        tile = LeaderTile(tr(title if one.outcome is not None else alone), value,
                          one.name if one.outcome is not None else "", color, detail,
                          sure=one.outcome in (None, Outcome.B_BETTER))  # fmt: skip
        tile.clicked.connect(partial(self._go_to_chart, one.metric))
        return tile

    @staticmethod
    def _of_the_plan(found: Answer, one: Leader) -> str:
        if one.metric not in ("download_mbps", "upload_mbps") or not found.sides:
            return ""
        key = "plan_down_pct" if one.metric == "download_mbps" else "plan_up_pct"
        share = sample(found.sides[0].points(key), key).value
        return "" if share is None else tr("{pct} do plano").format(pct=textfmt.pct(share, 0))

    def _go_to_chart(self, metric: str) -> None:
        for card, view in zip(self.cards, self.board.views if self.board else (), strict=False):
            if (view.metric == metric and view.chart is Chart.DAY) or (
                metric == "stability" and view.chart is Chart.STABILITY
            ):  # fmt: skip
                self.page.ensureWidgetVisible(card, 0, 40)
                return

    def _notice(self, notice: Notice) -> QWidget:
        actions = {
            "ethernet": (tr("Usar só cabo"), lambda: self._look_only_at("ethernet")),
            "wifi": (tr("Usar só Wi-Fi"), lambda: self._look_only_at("wifi")),
            "even": (tr("Igualar condições"), lambda: self.change(even=True)),
            "port": (tr("Tirar estas medições"), self.without_slow_port),
        }
        if notice.action not in actions:
            return label(notice.text, "callout")
        bar = QFrame()
        bar.setProperty("role", "noticeBar")
        text, act = actions[notice.action]
        line = row(label(notice.text), button(text, on_click=act))
        line.setContentsMargins(16, 10, 10, 10)
        line.setStretch(0, 1)
        bar.setLayout(line)
        return bar

    def without_slow_port(self) -> None:
        self._set_filter(Filter("flag", (PORT_BELOW, PORT_SLOWED), exclude=True))

    def toggle_explanation(self) -> None:
        self.explaining = not self.explaining
        if self.answer is not None:
            self._show_summary(self.answer)

    def _explanation(self, found: Answer) -> QWidget:
        """What is different between the runs of the sides: "mudou junto", never "causou"."""
        box = Card("quiet", margins=(16, 12, 16, 14))
        box.body.setSpacing(6)
        box.add(label(tr("O que mudou junto com o resultado"), "strong"))
        reference = found.sides[0]
        some = False
        for other in found.sides[1:]:
            causes = explain(reference, other, found.board.split)
            if len(found.sides) > 2:
                names = tr("{a} e {b}").format(a=reference.name, b=other.name)
                box.add(label(names, "label"))
            for cause in causes[:6]:
                some = True
                line = tr("{name}: {a} em {side_a}; {b} em {side_b}.").format(
                    name=cause.name, a=cause.a, b=cause.b, side_a=reference.name, side_b=other.name
                )
                box.add(label("•  " + line))
            if not causes:
                box.add(label(tr("Nada do que o app registra: as medições dos dois lados foram "
                                 "feitas nas mesmas condições."), "muted"))  # fmt: skip
        if some:
            box.add(label(tr("Mudar junto não quer dizer que foi a causa. Para tirar a dúvida, "
                             "iguale uma destas coisas com um filtro e veja se a diferença "
                             "continua."), "small"))  # fmt: skip
        return box

    def _waiting(self, found: Answer) -> Card | None:
        """Nothing to show yet: what to do about it."""
        t, board = self.ctx.tokens, found.board
        if not found.total:
            return empty_state(
                "git-compare-arrows", tr("Ainda não há medições para analisar"),
                tr(
                    "Faça a primeira em Início. Para comparar operadoras ou casas, crie um segundo "
                    "cenário; para comparar cabo e Wi-Fi, meça pelos dois no mesmo cenário."
                ),
                t,
                button(tr("Ver com dados de exemplo"), on_click=self.see_example.emit),
            )  # fmt: skip
        event = (
            board.split.removeprefix(fields.EVENT) if board.split.startswith(fields.EVENT) else ""
        )
        if (board.ready == "event" and not found.table.around.events) or (
            event and not any(e.id == event for e in found.table.around.events)
        ):
            return empty_state(
                "flag", tr("Nenhum evento anotado ainda"),
                tr(
                    "Trocou o roteador, mudou de plano ou o técnico veio? Anote quando foi, e aqui "
                    "você vê se a internet melhorou."
                ),
                t,
                button(tr("Anotar um evento"), "primary", on_click=self._note_event),
            )  # fmt: skip
        if found.shown:
            return None
        cable = found.media.get("ethernet", 0)
        if board.split == "room" and cable and cable == found.media.get(""):
            return empty_state(
                "wifi", tr("Nenhuma medição por Wi-Fi"),
                tr("Você tem {n} por cabo, que é igual na casa toda. Desligue o cabo, ande com o "
                   "computador e meça em cada cômodo.").format(n=textfmt.runs(cable)), t,
            )  # fmt: skip
        if board.medium and found.media.get(""):
            by_cable = board.medium == "ethernet"
            other = found.media.get("wifi" if by_cable else "ethernet", 0)
            text = (
                tr("Você tem {n} por Wi-Fi e nenhuma por cabo. Ligue o cabo: as próximas da "
                   "campanha já contam.")
                if by_cable
                else tr("Você tem {n} por cabo e nenhuma por Wi-Fi.")
            )  # fmt: skip
            return empty_state(
                "ethernet-port" if by_cable else "wifi",
                tr("Nenhuma medição por cabo") if by_cable else tr("Nenhuma medição por Wi-Fi"),
                text.format(n=textfmt.runs(other)), t,
                button(tr("Mostrar tudo"), on_click=lambda: self._look_only_at("")),
            )  # fmt: skip
        return empty_state(
            "list-filter", tr("Nenhuma medição passa por estes filtros"),
            tr("Tire um deles, ou aumente o período."), t,
            button(tr("Tirar os filtros"), on_click=lambda: self.change(filters=())),
        )  # fmt: skip

    def _note_event(self) -> None:
        found = note_event(self.ctx, self)
        if found is not None:
            self.choose_event(found.id)

    # --- charts ---------------------------------------------------------------------------------

    def _show_charts(self, found: Answer) -> None:
        self.holder.show()
        waiting = self._waiting(found) is not None
        self.columns.setVisible(not waiting and len(found.charts) > 1)
        self.add_chart.setVisible(not waiting)
        if waiting:
            return
        if not self.cards:
            clear_layout(self.area)  # what was there instead of them
        while len(self.cards) > len(found.charts):
            gone = self.cards.pop()
            self.area.removeWidget(gone)
            gone.hide()
            gone.deleteLater()
        for place, chart in enumerate(found.charts):
            if place == len(self.cards):
                card = ChartCard(self.ctx.tokens, place)
                card.adjust.connect(self.adjust)
                card.asked.connect(self._chart_asked)
                card.dropped.connect(self.move_chart)
                card.opened.connect(self._open_row)
                card.picked.connect(self._picked)
                card.pointed.connect(self._pointed)
                card.zoomed.connect(self._zoomed)
                self.cards.append(card)
            self.cards[place].show_chart(found, chart)
        for n, choice in self._column_buttons.items():
            choice.setChecked(n == found.board.columns)
        self._shape: tuple[object, ...] = ()
        self._arrange(self.page._room())

    def _arrange(self, room: int) -> None:
        """As many charts beside each other as the person wants and the window has room for."""
        if self.board is None or not self.cards:
            return
        columns = max(1, min(self.board.columns, (room + 18) // (CARD + 18)))
        wide = tuple(v.wide for v in self.board.views)
        shape = (columns, wide, len(self.cards))
        if shape == getattr(self, "_shape", ()):
            return
        self._shape = shape
        line, column = 0, 0
        for card, alone in zip(self.cards, wide, strict=False):
            if alone and column:
                line, column = line + 1, 0
            self.area.addWidget(card, line, column, 1, columns if alone else 1)
            column += columns if alone else 1
            if column >= columns:
                line, column = line + 1, 0
        for index in range(3):
            self.area.setColumnStretch(index, 1 if index < columns else 0)

    def _pointed(self, axis: str, place: Any, plot: object) -> None:
        """Every other chart points at the same moment."""
        for card in self.cards:
            card.point(axis, place, plot)

    def _zoomed(self, window: Any, plot: object) -> None:
        for card in self.cards:
            card.come_to(window, plot)

    def _open_row(self, index: int) -> None:
        if self.answer is not None:
            self.open_run.emit(self.answer.table.items[index].run.id)

    def _pick_chart(self, anchor: QWidget) -> ListPopup | None:
        if self.board is None:
            return None
        metric = next((v.metric for v in self.board.views), "download_mbps")
        there = {(v.chart, v.metric) for v in self.board.views}
        entries = []
        for place, view in enumerate(suggested(metric)):
            if (view.chart, view.metric) not in there:
                name = f"{tr(CHARTS[view.chart][0])}: {metrics.named(view.metric).title}"
                entries.append(Entry(f"near:{place}", name, tr("Combinam com esta análise")))
        entries += [
            Entry(str(chart), tr(name), tr("Todos os gráficos"), tr(question))
            for chart, (name, question) in CHARTS.items()
        ]
        popup = ListPopup(self, self.ctx.tokens, tr("Mais um gráfico"), entries)
        popup.chosen.connect(partial(self._take_chart, metric))
        popup.open_under(anchor)
        return popup

    def _take_chart(self, metric: str, key: str) -> None:
        if key.startswith("near:"):
            view = suggested(metric)[int(key.partition(":")[2])]
        else:
            chart = Chart(key)
            view = View(chart, metric, wide=chart is Chart.DIFFERENCE)
        self.new_chart(view)

    def new_chart(self, view: View, place: int | None = None) -> None:
        if self.board is not None:
            at = len(self.board.views) if place is None else place
            self.show_board(self.board.adding(view, at))
            self.adjust(at)

    def move_chart(self, place: int, to: int) -> None:
        if self.board is not None and place != to:
            self.show_board(self.board.moving(place, to))

    def _view_changed(self, place: int, view: View) -> None:
        if self.board is not None and place < len(self.board.views):
            self.show_board(self.board.with_view(place, view))

    def _chart_asked(self, place: int, what: str) -> None:
        board, answer = self.board, self.answer
        if board is None or answer is None or place >= len(board.views):
            return
        chart = answer.charts[place] if place < len(answer.charts) else None
        if what == "remove":
            before = board
            if self.drawer.isVisibleTo(self):
                self.close_drawer()
            self.show_board(board.without_view(place))
            self.ctx.say(tr("Gráfico tirado do painel"), tr("Desfazer"),
                         lambda: self.show_board(before))  # fmt: skip
        elif what == "again":
            self.show_board(board.adding(board.views[place], place + 1))
        elif what in ("before", "after"):
            self.move_chart(place, max(0, place + (1 if what == "after" else -1)))
        elif chart is None or not chart.parts:
            return
        elif what == "table":
            dialogs.show_table(self, chart.title, chart)
        elif what == "copy":
            takeaway.copy_chart(self.ctx, answer, chart)
        elif what == "copy_data":
            takeaway.copy_table(self.ctx, chart)
        elif what == "image":
            takeaway.save_chart(self.ctx, self, answer, chart)
        elif what == "data":
            takeaway.save_chart_data(self.ctx, self, chart)

    # --- choosing in a chart --------------------------------------------------------------------

    def _picked(self, place: int, pick: tuple[str, ...]) -> None:
        actions = self.pick_actions(place, pick)
        if not actions:
            return
        menu = QMenu(self)
        for text, act in actions:
            menu.addAction(text, act)
        menu.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        menu.popup(QCursor.pos())

    def pick_actions(
        self, place: int, pick: tuple[str, ...]
    ) -> list[tuple[str, Callable[[], object]]]:
        """What can be done with a stretch of a chart, or a piece of it that was clicked."""
        board, answer = self.board, self.answer
        if board is None or answer is None:
            return []
        kind, *rest = pick
        table = answer.table
        if kind == "metric":
            metric = metrics.named(rest[0])
            return [
                (f"{tr(CHARTS[chart][0])}: {metric.title}",
                 partial(self.new_chart, View(chart, metric.key), place + 1))
                for chart in (Chart.DAY, Chart.TIME, Chart.SPREAD)
            ]  # fmt: skip
        only: tuple[Filter, ...]
        out: Filter | None = None
        zoom: tuple[float, float] | None = None
        if kind == "time":
            start, end = (float(v) for v in rest)
            zoom = (start, end)
            days = [datetime.fromtimestamp(v).astimezone().date() for v in (start, end)]
            only = (between(*days),)
            count = (days[1] - days[0]).days + 1
            out = Filter("day", tuple((days[0] + timedelta(days=i)).isoformat()
                                      for i in range(count)), exclude=True)  # fmt: skip
        elif kind == "hour":
            first, last = (max(0, min(23, round(float(v)))) for v in rest)
            hours = tuple(str(h) for h in range(first, last + 1))
            only, out = (Filter("hour", hours),), Filter("hour", hours, exclude=True)
        elif kind == "cell":
            only = (Filter("weekday", (rest[0],)), Filter("hour", (rest[1],)))
        elif kind == "day":
            only = (Filter("day", (rest[0],)),)
            out = Filter("day", (rest[0],), exclude=True)
        else:
            only = (Filter(rest[0], (rest[1],)),)
            out = Filter(rest[0], (rest[1],), exclude=True)
        before = out and board.filter(out.field)
        if out is not None and before is not None and before.exclude:
            out = replace(out, values=tuple(dict.fromkeys((*before.values, *out.values))))
        shown = {i for s in answer.sides for i in s.rows}
        rows = [i for i in table.rows(only) if i in shown]
        said = ", ".join(describe(f, table) for f in only)
        found: list[tuple[str, Callable[[], object]]] = []
        if zoom is not None:
            found.append((tr("Aproximar"), partial(self._come_closer, zoom)))
        narrowed = board
        for wanted in only:
            narrowed = narrowed.with_filter(wanted)
        found.append((tr("Ver só isto: {what}").format(what=_short(said, 60)),
                      partial(self.show_board, narrowed)))  # fmt: skip
        if out is not None:
            found.append((tr("Tirar isto"), partial(self._set_filter, out)))
        if rows:
            found.append((tr("Ver as medições ({n})").format(n=len(rows)),
                          partial(self._runs_of, rows, said)))  # fmt: skip
        return found

    def _come_closer(self, window: tuple[float, float]) -> None:
        for card in self.cards:
            card.come_to(window)

    def _runs_of(self, rows: Sequence[int], said: str) -> None:
        if self.answer is not None:
            items = self.answer.table.items
            self.show_runs.emit([items[i].run.id for i in rows], said)

    # --- the drawer -----------------------------------------------------------------------------

    def adjust(self, place: int) -> None:
        self._adjusting = place
        self.drawer.show()
        self._place()
        self._fill_drawer()
        self.drawer.setFocus()

    def _fill_drawer(self) -> None:
        place = getattr(self, "_adjusting", 0)
        if self.board is None or self.answer is None or place >= len(self.board.views):
            self.close_drawer()
            return
        self.drawer.show_view(place, self.board.views[place], self.answer.table)

    def close_drawer(self) -> None:
        self.drawer.hide()
        self._place()

    # --- panels ---------------------------------------------------------------------------------

    def _menu(self, menu: QMenu, anchor: QWidget) -> None:
        menu.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        menu.popup(anchor.mapToGlobal(QPoint(0, anchor.height() + 4)))

    def _pick_panel(self) -> ListPopup:
        mine = [
            Entry(f"mine:{b.id}", b.name, tr("Meus painéis")) for b in self.ctx.db.boards.list()
        ]
        entries = [Entry(r.key, r.title, tr("Prontos"), tr(r.question)) for r in OTHERS]
        current = f"mine:{self.saved}" if self.saved else (self.board.ready if self.board else "")
        popup = ListPopup(self, self.ctx.tokens, tr("Mais análises"), [*mine, *entries], current)
        popup.chosen.connect(self._open_panel)
        popup.open_under(self.tabs.more)
        return popup

    def _open_panel(self, key: str) -> None:
        if not key.startswith("mine:"):
            self.open_ready(key)
            return
        item = self.ctx.db.boards.get(key.removeprefix("mine:"))
        if item is not None:
            self.open_saved(item)

    def _save_menu(self) -> QMenu:
        menu, t = QMenu(self), self.ctx.tokens

        def add(icon_name: str, text: str, act: Callable[[], object], on: bool = True) -> None:
            menu.addAction(icons.icon(icon_name, t.text_muted, 16), text, act).setEnabled(on)

        if self.saved:
            add("save", tr("Guardar as mudanças"), self.save, self._changed())
        add("bookmark", tr("Guardar como painel meu…"), self.save_as)
        add("pencil", tr("Nome e comentário…"), self.describe_panel)
        add("undo-2", tr("Voltar os gráficos ao padrão"), self.restore,
            bool(self.board and self.board.ready))  # fmt: skip
        menu.addSeparator()
        add("list-filter", tr("Guardar os filtros…"), self.save_filters,
            bool(self.board and self.board.filters))  # fmt: skip
        add("layers", tr("Organizar meus painéis…"), self.organize)
        add("folder-open", tr("Abrir de um arquivo…"), self.open_file)
        return menu

    def save(self) -> None:
        """Over the saved one it came from."""
        item = self.ctx.db.boards.get(self.saved) if self.saved else None
        if item is None or self.board is None:
            self.save_as()
            return
        self._keep(replace(item, name=self.board.name or item.name, data=self.board.to_dict(),
                           updated_at=utc_now()))  # fmt: skip

    def save_as(self) -> None:
        if self.board is None:
            return
        mine = tr("{name} (meu)").format(name=self.board.name) if self.board.ready else ""
        name, ok = QInputDialog.getText(
            self, tr("Guardar como painel meu"), tr("Nome"), text=mine or self.board.name
        )
        if ok and name.strip():
            self.keep_as(name.strip()[:80])

    def keep_as(self, name: str) -> None:
        assert self.board is not None  # noqa: S101 - for the type checker
        now = utc_now()
        board = self.board.with_(name=name)
        self.board = board
        self._keep(
            Arranged(id=new_id(), name=name, data=board.to_dict(), created_at=now, updated_at=now)
        )

    def _keep(self, item: Arranged) -> None:
        self.ctx.db.boards.save(item)
        self.saved = item.id
        self._remember(item.id)
        self.ctx.say(tr("Painel guardado: {name}").format(name=item.name))
        if self.board is not None:
            self._ask(self.board)

    def describe_panel(self) -> None:
        if self.board is None:
            return
        found = PanelsDialog.name_and_note(self, self.board.name, self.board.note)
        if found is not None:
            self.change(name=found[0], note=found[1])

    def restore(self) -> None:
        if self.board is not None and self.answer is not None:
            self.show_board(restored(self.board, self.answer.table))

    def organize(self) -> None:
        dialog = PanelsDialog(self.ctx, self)
        dialog.exec()
        chosen = dialog.chosen
        dialog.deleteLater()
        if self.saved and self.ctx.db.boards.get(self.saved) is None:
            self.saved = None
            self._remember("")
        if chosen is not None:
            self.open_saved(chosen)
        elif self.answer is not None:
            self._show_head(self.answer)

    def open_file(self) -> None:
        text = takeaway.open_board_file(self)
        if text is None:
            return
        try:
            board = loads(text)
        except ValueError as exc:
            dialogs.inform(self, tr("Não deu para abrir"), str(exc), error=True)
            return
        self.saved = None
        self._start(board)

    # --- taking it out --------------------------------------------------------------------------

    def _export_menu(self) -> QMenu:
        menu, t, answer = QMenu(self), self.ctx.tokens, self.answer
        some = answer is not None and answer.shown > 0

        def add(
            icon_name: str, text: str, act: Callable[[Answer], object], on: bool = some
        ) -> None:
            action = menu.addAction(icons.icon(icon_name, t.text_muted, 16), text)
            action.triggered.connect(lambda: act(answer) if answer is not None else None)
            action.setEnabled(on)

        ctx = self.ctx
        add("file-text", tr("PDF…"), lambda a: takeaway.save_pdf(ctx, self, [a]))
        add("image", tr("Imagem…"), lambda a: takeaway.save_board_picture(ctx, self, a))
        add("copy", tr("Copiar como imagem"), lambda a: takeaway.copy_board(ctx, a))
        add("globe", tr("Página da web…"), lambda a: takeaway.save_page(ctx, self, [a]))
        add("smartphone", tr("Cartão para compartilhar…"),
            lambda a: takeaway.save_card(ctx, self, a))  # fmt: skip
        menu.addSeparator()
        add("table-2", tr("Dados das medições…"), lambda a: takeaway.save_data(ctx, self, a))
        add("bookmark", tr("Este painel, para outro computador…"),
            lambda a: takeaway.save_board_file(ctx, self, a), answer is not None)  # fmt: skip
        menu.addSeparator()
        add("layers", tr("Relatório com vários painéis…"), lambda _: self.assemble())
        add("file-text", tr("Relatório para a operadora…"), lambda _: self._report())
        return menu

    def assemble(self) -> None:
        if self.answer is None:
            return
        dialog = AssembleDialog(self.ctx, self, self.answer)
        dialog.exec()
        dialog.deleteLater()

    def _report(self) -> None:
        """The one for a complaint, of the scenarios that are in the sides."""
        if self.answer is None:
            return
        found = {s.id: s for side in self.answer.sides for s in side.scenarios}
        reports.save_report(self, self.ctx, list(found.values()))

    def shut_down(self) -> None:
        self.analyst.close()


__all__ = ["AnalysisPage"]
