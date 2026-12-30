"""The windows of the analysis: a side with filters of its own, the panels the person keeps, and
the report put together from several of them."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import replace
from functools import partial

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QApplication,
    QCheckBox,
    QDialog,
    QLineEdit,
    QMenu,
    QPlainTextEdit,
    QScrollArea,
    QToolButton,
    QVBoxLayout,
    QWidget,
)  # fmt: skip

from ispbench import textfmt
from ispbench.domain.clock import utc_now
from ispbench.domain.ids import new_id
from ispbench.domain.models import Arranged
from ispbench.explore import Board, Filter, Side, Table, fields
from ispbench.explore.answer import Answer, answer
from ispbench.explore.filters import METRIC, PRESETS, WHEN, describe
from ispbench.explore.panels import READY, ready
from ispbench.explore.table import speed_samples
from ispbench.gui import dialogs, icons, takeaway
from ispbench.gui.choosers import (
    Chip,
    Entry,
    ListPopup,
    chip_button,
    editor_for,
    filter_entries,
    metric_entries,
)  # fmt: skip
from ispbench.gui.context import AppContext
from ispbench.gui.widgets import (
    Card,
    Flow,
    button,
    clear_layout,
    dots,
    label,
    row,
)  # fmt: skip
from ispbench.i18n import N_, tr


def _dialog(dialog: QDialog, title: str) -> QVBoxLayout:
    dialog.setWindowTitle(title)
    layout = QVBoxLayout(dialog)
    layout.setContentsMargins(24, 22, 24, 18)
    layout.setSpacing(12)
    layout.addWidget(label(title, "h3"))
    return layout


OWN_ROWS = (
    ("scenario", N_("Internet")),
    ("connection", N_("Meio")),
    ("room", N_("Cômodo")),
)
"""What makes most of the lines, each in a line of its own: whose internet, by what, and where."""


class SideDialog(QDialog):
    """``Operadora A · Cabo``, or ``Operadora B · Wi-Fi 6 · Quarto``: a line made of whose internet
    it is, by what and where, and of any other filter."""

    def __init__(self, ctx: AppContext, parent: QWidget, table: Table, side: Side | None) -> None:
        super().__init__(parent)
        self.ctx = ctx
        self.table = table
        self.side: Side | None = side
        self.filters = list(side.filters) if side else []
        self._named = side is not None
        layout = _dialog(self, tr("Uma linha sob medida"))
        layout.addWidget(label(tr("Escolha o que entra nela. O que ficar sem escolha entra todo."),
                               "muted"))  # fmt: skip
        self.rows: dict[str, Flow] = {}
        for field, name in OWN_ROWS:
            holder = QWidget()
            flow = self.rows[field] = Flow()
            holder.setLayout(flow)
            title = label(tr(name), "label")
            layout.addWidget(title)
            layout.addWidget(holder)
        layout.addWidget(label(tr("Horário, data e o que mais quiser"), "label"))
        holder = QWidget()
        self.line = Flow()
        holder.setLayout(self.line)
        layout.addWidget(holder)
        layout.addWidget(label(tr("Nome"), "label"))
        self.name = QLineEdit(side.name if side else "")
        self.name.setAccessibleName(tr("Nome"))
        self.name.setMaxLength(80)
        self.name.textEdited.connect(lambda _: setattr(self, "_named", True))
        layout.addWidget(self.name)
        layout.addStretch(1)
        self.count = label("", "muted", wrap=False)
        self.done_button = button(tr("Pôr no gráfico"), "primary", on_click=self._done)
        self.done_button.setDefault(True)
        layout.addLayout(
            row(self.count, None, button(tr("Cancelar"), on_click=self.reject), self.done_button)
        )
        self.setMinimumSize(600, 440)
        self._fill()

    def _fill(self) -> None:
        t = self.ctx.tokens
        own = [field for field, _ in OWN_ROWS]
        for field in own:
            self._fill_row(field)
        clear_layout(self.line)
        for wanted in self.filters:
            if wanted.field in own and not wanted.exclude:
                continue
            chip = Chip(describe(wanted, self.table), t)
            chip.opened.connect(partial(self._edit, wanted, chip))
            chip.removed.connect(partial(self.put, Filter(wanted.field)))
            self.line.addWidget(chip)
        self.more = chip_button(tr("Filtro"), t, "plus", on_click=self._pick)
        self.line.addWidget(self.more)
        n = sum(self.table.mask(self.filters))
        of_all = (textfmt.number(v, 0) for v in (n, self.table.size))
        self.count.setText(tr("{n} de {total} medições").format(n=next(of_all), total=next(of_all)))
        if not self._named:
            order = {field: place for place, field in enumerate((own[0], "medium", *own[1:]))}
            known = sorted(self.filters, key=lambda f: order.get(f.field, len(order)))
            self.name.setText(" · ".join(describe(f, self.table) for f in known)[:80])
        self.done_button.setEnabled(n > 0)

    def _now(self, field: str) -> tuple[str, ...]:
        found = next((f for f in self.filters if f.field == field), None)
        return found.values if found is not None and not found.exclude else ()

    def _fill_row(self, field: str) -> None:
        flow, chosen = self.rows[field], self._now(field)
        counts = self.table.counts(field, self.filters)
        clear_layout(flow)
        for key, name in self.table.names(field).items():
            choice = QToolButton()
            choice.setProperty("role", "tool")
            choice.setCheckable(True)
            choice.setChecked(key in chosen)
            choice.setText(f"{name} · {textfmt.number(counts[key], 0)}")
            choice.setAccessibleName(f"{name}, {textfmt.runs(counts[key])}")
            choice.setEnabled(counts[key] > 0 or key in chosen)
            choice.setCursor(Qt.CursorShape.PointingHandCursor)
            choice.clicked.connect(partial(self.turn, field, key))
            flow.addWidget(choice)
        if not self.table.names(field):
            flow.addWidget(label(tr("Nenhuma medição diz isto"), "small"))

    def turn(self, field: str, key: str, on: bool | None = None) -> None:
        """One of the values, in or out. None in is the same as all of them."""
        del on
        now = self._now(field)
        kept = tuple(v for v in now if v != key) if key in now else (*now, key)
        self.put(Filter(field, kept))

    def _pick(self, anchor: QWidget) -> None:
        entries = [Entry(WHEN + ":" + key, tr(name), tr("Quando")) for key, name in PRESETS]
        entries.append(Entry("medium", fields.named("medium").title,
                             tr(fields.GROUP_NAMES[fields.Group.LINK])))  # fmt: skip
        entries += filter_entries(self.table)
        entries += metric_entries(self.table, prefix=METRIC)
        popup = ListPopup(self, self.ctx.tokens, tr("Mais um filtro"), entries)
        popup.chosen.connect(self._new)
        popup.open_under(anchor)

    def _new(self, key: str) -> None:
        if key.startswith(WHEN + ":"):
            self.put(Filter(WHEN, (key.partition(":")[2],)))
            return
        now = next((f for f in self.filters if f.field == key), Filter(key))
        self._edit(now, self.more)

    def _edit(self, wanted: Filter, anchor: QWidget) -> None:
        if wanted.field == WHEN:
            return
        counts = {}
        if fields.known(wanted.field):
            counts = dict(self.table.counts(wanted.field, self.filters))
        popup = editor_for(self, self.ctx.tokens, self.table, wanted, counts)
        popup.changed.connect(self.put)
        popup.open_under(anchor)

    def put(self, wanted: Filter) -> None:
        self.filters = list(Board(filters=tuple(self.filters)).with_filter(wanted).filters)
        self._fill()

    def _done(self) -> None:
        color = self.side.color if self.side else ""
        name = self.name.text().strip() or tr("Minha linha")
        self.side = Side(name, tuple(self.filters), color)
        self.accept()


class PanelsDialog(QDialog):
    """The person's own panels: their order, their names, copies and what goes away."""

    def __init__(self, ctx: AppContext, parent: QWidget) -> None:
        super().__init__(parent)
        self.ctx = ctx
        self.chosen: Arranged | None = None
        layout = _dialog(self, tr("Meus painéis"))
        area = QScrollArea()
        area.setWidgetResizable(True)
        inside = QWidget()
        self.lines = QVBoxLayout(inside)
        self.lines.setContentsMargins(0, 0, 0, 0)
        self.lines.setSpacing(8)
        area.setWidget(inside)
        layout.addWidget(area, 1)
        layout.addLayout(row(None, button(tr("Fechar"), on_click=self.accept)))
        self.resize(560, 460)
        self.fill()

    def fill(self) -> None:
        clear_layout(self.lines)
        items = self.ctx.db.boards.list()
        if not items:
            self.lines.addWidget(
                label(
                    tr(
                        "Nenhum ainda. Monte um painel do seu jeito e escolha Salvar, Guardar como "
                        "painel meu."
                    ),
                    "muted",
                )
            )
        for place, item in enumerate(items):
            self.lines.addWidget(self._line(place, item, len(items)))
        self.lines.addStretch(1)

    def _line(self, place: int, item: Arranged, count: int) -> Card:
        t = self.ctx.tokens
        card = Card(margins=(16, 8, 10, 8))
        name = button(item.name, "ghost", on_click=partial(self._open, item))
        menu = QMenu()

        def add(icon_name: str, text: str, act: Callable[[], object], on: bool = True) -> None:
            menu.addAction(icons.icon(icon_name, t.text_muted, 16), text, act).setEnabled(on)

        add("arrow-up", tr("Subir"), partial(self.move_item, place, place - 1), place > 0)
        add(
            "arrow-down", tr("Descer"), partial(self.move_item, place, place + 1), place < count - 1
        )
        add("pencil", tr("Nome e comentário…"), partial(self._rename, item))
        add("copy", tr("Duplicar"), partial(self.copy_item, item))
        add("trash-2", tr("Apagar"), partial(self.remove, item))
        more = dots(menu, tr("O que fazer com {name}").format(name=item.name), t)
        card.add(row(name, None, more))
        return card

    def _open(self, item: Arranged) -> None:
        self.chosen = item
        self.accept()

    def move_item(self, place: int, to: int) -> None:
        ids = [b.id for b in self.ctx.db.boards.list()]
        ids.insert(to, ids.pop(place))
        self.ctx.db.boards.arrange(ids)
        self.fill()

    def _rename(self, item: Arranged) -> None:
        found = self.name_and_note(self, item.name, str(item.data.get("note", "")))
        if found is not None and found[0]:
            data = {**item.data, "name": found[0], "note": found[1]}
            self.ctx.db.boards.save(replace(item, name=found[0], data=data, updated_at=utc_now()))
            self.fill()

    def copy_item(self, item: Arranged) -> None:
        now = utc_now()
        name = tr("{name} (cópia)").format(name=item.name)
        data = {**item.data, "name": name}
        self.ctx.db.boards.save(
            Arranged(id=new_id(), name=name, data=data, created_at=now, updated_at=now)
        )
        self.fill()

    def remove(self, item: Arranged) -> None:
        boards = self.ctx.db.boards
        order = [b.id for b in boards.list()]
        boards.delete(item.id)
        self.fill()

        def back() -> None:
            boards.save(item)
            boards.arrange(order)

        self.ctx.did(tr("Painel apagado: {name}").format(name=item.name), back)

    @staticmethod
    def name_and_note(parent: QWidget, name: str, note: str) -> tuple[str, str] | None:
        dialog = QDialog(parent)
        layout = _dialog(dialog, tr("Nome e comentário"))
        field = QLineEdit(name)
        field.setAccessibleName(tr("Nome"))
        field.setMaxLength(80)
        layout.addWidget(label(tr("Nome"), "label"))
        layout.addWidget(field)
        text = QPlainTextEdit(note)
        text.setAccessibleName(tr("Comentário"))
        text.setTabChangesFocus(True)
        layout.addWidget(label(tr("O que você quer dizer com este painel. Vai junto no relatório."),
                               "label"))  # fmt: skip
        layout.addWidget(text)
        save = button(tr("Guardar"), "primary", on_click=dialog.accept)
        save.setDefault(True)
        layout.addLayout(row(None, button(tr("Cancelar"), on_click=dialog.reject), save))
        dialog.setMinimumWidth(480)
        accepted = dialog.exec() == QDialog.DialogCode.Accepted
        found = field.text().strip(), text.toPlainText().strip()[:400]
        dialog.deleteLater()
        return found if accepted else None


class AssembleDialog(QDialog):
    """Which panels go into the report, in which order, and what the person says of each."""

    def __init__(self, ctx: AppContext, parent: QWidget, now: Answer) -> None:
        super().__init__(parent)
        self.ctx = ctx
        self.now = now
        layout = _dialog(self, tr("Relatório com vários painéis"))
        layout.addWidget(
            label(tr("Escolha o que entra, a ordem e o que dizer de cada um."), "muted")
        )
        self.heading = QLineEdit(tr("Relatório da internet"))
        self.heading.setAccessibleName(tr("Título"))
        self.heading.setMaxLength(120)
        layout.addWidget(label(tr("Título"), "label"))
        layout.addWidget(self.heading)
        area = QScrollArea()
        area.setWidgetResizable(True)
        inside = QWidget()
        self.lines = QVBoxLayout(inside)
        self.lines.setContentsMargins(0, 0, 6, 0)
        self.lines.setSpacing(8)
        area.setWidget(inside)
        layout.addWidget(area, 1)
        self.boards: list[tuple[QCheckBox, QLineEdit, Board | str]] = []
        found: list[tuple[str, Board | str, bool]] = [
            (tr("{name} (como está na tela)").format(name=now.board.name or tr("Análise")),
             now.board, True)
        ]  # fmt: skip
        for item in ctx.db.boards.list():
            try:
                found.append((item.name, Board.from_dict(item.data).with_(name=item.name), False))
            except ValueError:
                continue
        found += [(r.title, r.key, False) for r in READY if r.key != now.board.ready]
        self._cards: list[Card] = []
        for place, (name, board, on) in enumerate(found):
            self._add(place, name, board, on)
        self.lines.addStretch(1)
        self.pdf = button(tr("Guardar em PDF"), "primary", on_click=lambda: self._save(pdf=True))
        self.web = button(tr("Página da web"), on_click=lambda: self._save(pdf=False))
        layout.addLayout(
            row(None, button(tr("Cancelar"), on_click=self.reject), self.web, self.pdf)
        )
        self.resize(640, 620)
        self._count()

    def _add(self, place: int, name: str, board: Board | str, on: bool) -> None:
        t = self.ctx.tokens
        card = Card(margins=(14, 10, 10, 10))
        check = QCheckBox(name)
        check.setChecked(on)
        check.toggled.connect(lambda _: self._count())
        note = QLineEdit(board.note if isinstance(board, Board) else "")
        note.setPlaceholderText(tr("O que dizer dele (opcional)"))
        note.setAccessibleName(tr("O que dizer de {name}").format(name=name))
        note.setVisible(on)
        check.toggled.connect(note.setVisible)
        up = button("", "ghost", icon_name="arrow-up", tokens=t)
        up.setAccessibleName(tr("Subir {name}").format(name=name))
        down = button("", "ghost", icon_name="arrow-down", tokens=t)
        down.setAccessibleName(tr("Descer {name}").format(name=name))
        up.clicked.connect(lambda: self.move_card(card, -1))
        down.clicked.connect(lambda: self.move_card(card, 1))
        card.add(row(check, None, up, down, spacing=2))
        card.add(note)
        self.boards.append((check, note, board))
        self._cards.append(card)
        self.lines.insertWidget(place, card)

    def move_card(self, card: Card, way: int) -> None:
        place = self._cards.index(card)
        to = place + way
        if not 0 <= to < len(self._cards):
            return
        self._cards.insert(to, self._cards.pop(place))
        self.boards.insert(to, self.boards.pop(place))
        self.lines.removeWidget(card)
        self.lines.insertWidget(to, card)

    def _count(self) -> None:
        some = any(check.isChecked() for check, _, _ in self.boards)
        for made in (self.pdf, self.web):
            made.setEnabled(some)

    def answers(self) -> list[Answer]:
        found = []
        table, db = self.now.table, self.ctx.db
        for check, note, board in self.boards:
            if not check.isChecked():
                continue
            made = ready(board, table) if isinstance(board, str) else board
            made = made.with_(note=note.text().strip())
            one = answer(table, made, samples=partial(speed_samples, db))
            if one.shown:
                found.append(one)
        return found

    def _save(self, *, pdf: bool) -> None:
        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        try:
            found = self.answers()
        finally:
            QApplication.restoreOverrideCursor()
        if not found:
            dialogs.inform(self, tr("Não há o que relatar"),
                           tr("Nenhum dos painéis escolhidos tem medições."))  # fmt: skip
            return
        save = takeaway.save_pdf if pdf else takeaway.save_page
        if save(self.ctx, self, found, self.heading.text().strip()):
            self.accept()


__all__ = ["AssembleDialog", "PanelsDialog", "SideDialog"]
