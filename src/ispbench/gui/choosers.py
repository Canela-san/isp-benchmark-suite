"""Small windows that open under a button to choose something: from a list with a search, among the
values of a filter with how many runs each has, between two numbers or two dates. And the chips
that show what was chosen."""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, replace
from datetime import date
from functools import partial

from PySide6.QtCore import QDate, QModelIndex, QPersistentModelIndex, QPoint, QSize, Qt, Signal
from PySide6.QtGui import QColor, QKeyEvent, QPainter
from PySide6.QtWidgets import (
    QCheckBox,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QStyledItemDelegate,
    QStyleOptionViewItem,
    QToolButton,
    QVBoxLayout,
    QWidget,
)  # fmt: skip

from ispbench import textfmt
from ispbench.explore import fields, metrics
from ispbench.explore.filters import METRIC, TEXT, UNKNOWN, WHEN, Filter, between, plain
from ispbench.explore.table import Table
from ispbench.gui import icons
from ispbench.gui.theme import Tokens
from ispbench.gui.widgets import DateBox, button, label, row, show_if
from ispbench.i18n import tr

KEY = Qt.ItemDataRole.UserRole
NOTE = Qt.ItemDataRole.UserRole + 1
WORDS = Qt.ItemDataRole.UserRole + 2
MANY = 8
"""With more choices than this there is a field to search."""
Index = QModelIndex | QPersistentModelIndex


class Popup(QFrame):
    """Closes with a click elsewhere or Esc."""

    def __init__(self, parent: QWidget, title: str = "") -> None:
        super().__init__(parent, Qt.WindowType.Popup | Qt.WindowType.FramelessWindowHint)
        self.setProperty("role", "popup")
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        self.body = QVBoxLayout(self)
        self.body.setContentsMargins(12, 12, 12, 12)
        self.body.setSpacing(8)
        if title:
            self.setAccessibleName(title)
            self.body.addWidget(label(title, "strong"))

    def open_under(self, anchor: QWidget) -> None:
        self.ensurePolished()
        self.adjustSize()
        screen = anchor.screen().availableGeometry()
        place = anchor.mapToGlobal(QPoint(0, anchor.height() + 6))
        place.setX(max(screen.left() + 8, min(place.x(), screen.right() - self.width() - 8)))
        if place.y() + self.height() > screen.bottom() - 8:
            above = anchor.mapToGlobal(QPoint(0, 0)).y() - self.height() - 6
            place.setY(max(screen.top() + 8, above))
        self.move(place)
        self.show()


@dataclass(frozen=True, slots=True)
class Entry:
    key: str
    name: str
    group: str = ""
    note: str = ""
    """At the right: how many runs, or what it answers."""
    enabled: bool = True
    words: str = ""
    """More to find it by."""


class _Lines(QStyledItemDelegate):
    """Puts the note of a line at its right end, quieter than the name."""

    def __init__(self, tokens: Tokens, parent: QWidget) -> None:
        super().__init__(parent)
        self.tokens = tokens

    def sizeHint(self, option: QStyleOptionViewItem, index: Index) -> QSize:  # noqa: N802 - Qt
        size = super().sizeHint(option, index)
        note = str(index.data(NOTE) or "")
        extra = option.fontMetrics.horizontalAdvance(note) + 26 if note else 0
        return QSize(size.width() + extra, max(30, size.height()))

    def paint(self, painter: QPainter, option: QStyleOptionViewItem, index: Index) -> None:
        super().paint(painter, option, index)
        note = str(index.data(NOTE) or "")
        if note:
            painter.save()
            painter.setPen(QColor(self.tokens.text_muted))
            space = option.rect.adjusted(0, 0, -10, 0)
            painter.drawText(
                space, Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter, note
            )
            painter.restore()


class _List(QListWidget):
    def __init__(self, tokens: Tokens, name: str) -> None:
        super().__init__()
        self.setProperty("role", "choices")
        self.setAccessibleName(name)
        self.setItemDelegate(_Lines(tokens, self))
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setVerticalScrollMode(QListWidget.ScrollMode.ScrollPerPixel)
        self.setUniformItemSizes(False)

    def fit(self, most: int = 380) -> None:
        """As tall as what is in it, up to a comfortable height."""
        high = sum(self.sizeHintForRow(i) for i in range(self.count()) if not self.isRowHidden(i))
        self.setFixedHeight(min(most, high + 10))
        self.setMinimumWidth(min(560, max(250, self.sizeHintForColumn(0) + 34)))

    def heading(self, text: str, tokens: Tokens) -> None:
        item = QListWidgetItem(text)
        item.setFlags(Qt.ItemFlag.NoItemFlags)
        font = self.font()
        font.setPixelSize(12)
        font.setBold(True)
        item.setFont(font)
        item.setForeground(QColor(tokens.text_muted))
        self.addItem(item)

    def search(self, text: str) -> None:
        """Only what has every word typed; a group with nothing left goes too."""
        words = plain(text).split()
        heading: int | None = None
        for index in range(self.count()):
            item = self.item(index)
            if item.data(KEY) is None:
                heading = index
                self.setRowHidden(index, bool(words))
                continue
            hit = all(w in str(item.data(WORDS)) for w in words)
            self.setRowHidden(index, not hit)
            if hit and heading is not None:
                self.setRowHidden(heading, False)

    def first(self) -> QListWidgetItem | None:
        for index in range(self.count()):
            item = self.item(index)
            if not self.isRowHidden(index) and item.flags() & Qt.ItemFlag.ItemIsEnabled:
                return item
        return None


class _Search(QLineEdit):
    """Down goes to the list; Enter takes the first of it."""

    def __init__(
        self, tokens: Tokens, found: _List, take: Callable[[QListWidgetItem], object]
    ) -> None:
        super().__init__()
        self.setPlaceholderText(tr("Procurar"))
        self.setAccessibleName(tr("Procurar"))
        self.setClearButtonEnabled(True)
        self.addAction(icons.icon("search", tokens.text_muted, 16),
                       QLineEdit.ActionPosition.LeadingPosition)  # fmt: skip
        self.found = found
        self.take = take
        self.textChanged.connect(found.search)

    def keyPressEvent(self, event: QKeyEvent) -> None:  # noqa: N802 - Qt
        first = self.found.first()
        if event.key() == Qt.Key.Key_Down and first is not None:
            self.found.setFocus()
            self.found.setCurrentItem(first)
        elif event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            if first is not None:
                self.take(first)
        else:
            super().keyPressEvent(event)


class ListPopup(Popup):
    chosen = Signal(str)

    def __init__(self, parent: QWidget, tokens: Tokens, title: str, entries: Sequence[Entry],
                 current: str = "") -> None:  # fmt: skip
        super().__init__(parent)
        self.setAccessibleName(title)
        self.list = _List(tokens, title)
        self.search = _Search(tokens, self.list, self._take)
        show_if(self.search, len(entries) > MANY)
        group = None
        for entry in entries:
            if entry.group and entry.group != group:
                self.list.heading(entry.group, tokens)
                group = entry.group
            item = QListWidgetItem(entry.name)
            item.setData(KEY, entry.key)
            item.setData(NOTE, entry.note)
            item.setData(WORDS, plain(f"{entry.name} {entry.group} {entry.note} {entry.words}"))
            if not entry.enabled:
                item.setFlags(Qt.ItemFlag.NoItemFlags)
            self.list.addItem(item)
            if entry.key == current:
                self.list.setCurrentItem(item)
        self.list.itemClicked.connect(self._take)
        self.list.itemActivated.connect(self._take)
        self.body.addWidget(self.search)
        self.body.addWidget(self.list)
        self.list.fit()
        self.setFocusProxy(self.search if len(entries) > MANY else self.list)

    def pick(self, key: str) -> None:
        """As if clicked."""
        for index in range(self.list.count()):
            if self.list.item(index).data(KEY) == key:
                self._take(self.list.item(index))
                return
        raise KeyError(key)

    def _take(self, item: QListWidgetItem) -> None:
        key = item.data(KEY)
        if key is None or not item.flags() & Qt.ItemFlag.ItemIsEnabled or not self.isEnabled():
            return
        self.setEnabled(False)  # Enter and a click may both arrive
        self.close()
        self.chosen.emit(str(key))


class FilterPopup(Popup):
    """What every editor of a filter has: it tells each change at once, and the numbers of the
    screen follow while it is still open."""

    changed = Signal(object)
    """The ``Filter``; an empty one takes it away."""

    def __init__(self, parent: QWidget, tokens: Tokens, title: str, wanted: Filter) -> None:
        super().__init__(parent, title)
        self.tokens = tokens
        self.wanted = wanted

    def _tell(self, **changes: object) -> None:
        self.wanted = replace(self.wanted, **changes)  # type: ignore[arg-type]
        self.changed.emit(self.wanted)

    def _all_but(self) -> QCheckBox:
        turned = QCheckBox(tr("Todas menos estas"))
        turned.setChecked(self.wanted.exclude)
        turned.toggled.connect(lambda on: self._tell(exclude=on))
        return turned


class ValuesPopup(FilterPopup):
    def __init__(self, parent: QWidget, tokens: Tokens, table: Table, wanted: Filter,
                 counts: Mapping[str, int]) -> None:  # fmt: skip
        super().__init__(parent, tokens, fields.named(wanted.field).title, wanted)
        self.list = _List(tokens, fields.named(wanted.field).title)
        names = dict(table.names(wanted.field))
        column = table.column(wanted.field)
        unknown = sum(1 for k in column if k is None or k == ())
        if unknown and not fields.named(wanted.field).several:
            names[UNKNOWN] = tr("Sem registro")
        for gone in wanted.values:
            names.setdefault(gone, fields.named(wanted.field).name_of(gone))
        for key, name in names.items():
            count = counts.get(key, 0)
            item = QListWidgetItem(name)
            item.setData(KEY, key)
            item.setData(NOTE, "" if key == UNKNOWN else textfmt.number(count, 0))
            item.setData(WORDS, plain(name))
            item.setCheckState(
                Qt.CheckState.Checked if key in wanted.values else Qt.CheckState.Unchecked
            )
            if not count and key != UNKNOWN and key not in wanted.values:
                item.setFlags(Qt.ItemFlag.NoItemFlags)
            self.list.addItem(item)
        self.list.itemChanged.connect(self._checked)
        self.list.itemClicked.connect(self._clicked)
        self._state = {k: k in wanted.values for k in names}
        if len(names) > MANY:
            search = _Search(tokens, self.list, self._flip)
            self.body.addWidget(search)
            self.setFocusProxy(search)
        else:
            self.setFocusProxy(self.list)
        self.body.addWidget(self.list)
        if not names:
            self.body.addWidget(label(tr("Nenhuma medição tem esse registro."), "muted"))
        self.list.fit()
        clear = button(tr("Limpar"), "ghost", on_click=self._clear)
        self.body.addLayout(row(self._all_but(), None, clear))

    def _flip(self, item: QListWidgetItem) -> None:
        on = item.checkState() is Qt.CheckState.Checked
        item.setCheckState(Qt.CheckState.Unchecked if on else Qt.CheckState.Checked)

    def _clicked(self, item: QListWidgetItem) -> None:
        """Anywhere on the line, not only on the box; the box itself already changed."""
        key = str(item.data(KEY))
        on = item.checkState() is Qt.CheckState.Checked
        if item.data(KEY) is not None and self._state.get(key) == on and self._told != key:
            self._flip(item)
        self._told = ""

    _told = ""

    def _checked(self, item: QListWidgetItem) -> None:
        key = str(item.data(KEY))
        self._state[key] = item.checkState() is Qt.CheckState.Checked
        self._told = key
        self._tell(values=tuple(k for k, on in self._state.items() if on))

    def choose(self, *keys: str) -> None:
        """As if checked, one after the other."""
        for index in range(self.list.count()):
            item = self.list.item(index)
            if item.data(KEY) in keys:
                item.setCheckState(Qt.CheckState.Checked)

    def _clear(self) -> None:
        self._state = dict.fromkeys(self._state, False)
        self.list.blockSignals(True)
        for index in range(self.list.count()):
            self.list.item(index).setCheckState(Qt.CheckState.Unchecked)
        self.list.blockSignals(False)
        self._tell(values=())


class NumberField(QLineEdit):
    """A number or nothing, with a comma or a point."""

    changed = Signal(object)

    def __init__(self, name: str, value: float | None = None) -> None:
        super().__init__("" if value is None else f"{value:g}".replace(".", ","))
        self.setAccessibleName(name)
        self.setPlaceholderText(name)
        self.setMaximumWidth(130)
        self.editingFinished.connect(self._done)
        self._last = value

    @property
    def value(self) -> float | None:
        try:
            return float(self.text().replace(",", ".")) if self.text().strip() else None
        except ValueError:
            return self._last

    def _done(self) -> None:
        value = self.value
        if value != self._last:
            self._last = value
            self.changed.emit(value)


class RangePopup(FilterPopup):
    def __init__(self, parent: QWidget, tokens: Tokens, table: Table, wanted: Filter) -> None:
        metric = metrics.named(wanted.field.removeprefix(METRIC))
        super().__init__(parent, tokens, metric.title, wanted)
        known = [v for v in table.numbers(metric.key) if v is not None]
        if known:
            text = tr("As suas medições vão de {a} a {b}.").format(
                a=textfmt.unit(min(known), metric.unit), b=textfmt.unit(max(known), metric.unit)
            )
            self.body.addWidget(label(text, "muted"))
        self.low = NumberField(tr("De"), wanted.low)
        self.high = NumberField(tr("Até"), wanted.high)
        self.low.changed.connect(lambda v: self._tell(low=v))
        self.high.changed.connect(lambda v: self._tell(high=v))
        unit = label(metric.unit, "muted", wrap=False)
        self.body.addLayout(row(self.low, self.high, unit, None))
        done = button(tr("Aplicar"), "primary", on_click=self.close)
        self.body.addLayout(row(self._all_but(), None, done))
        self.low.returnPressed.connect(self.close)
        self.high.returnPressed.connect(self.close)
        self.setFocusProxy(self.low)


class TextPopup(FilterPopup):
    def __init__(self, parent: QWidget, tokens: Tokens, wanted: Filter) -> None:
        super().__init__(parent, tokens, tr("Texto"), wanted)
        self.body.addWidget(
            label(
                tr("Procura no título, nas notas, nas etiquetas, no cômodo e no cenário."), "muted"
            )
        )
        self.field = QLineEdit(" ".join(wanted.values))
        self.field.setAccessibleName(tr("Texto"))
        self.field.setMinimumWidth(300)
        self.field.returnPressed.connect(self.close)
        self.field.editingFinished.connect(self._done)
        self.body.addWidget(self.field)
        done = button(tr("Aplicar"), "primary", on_click=self.close)
        self.body.addLayout(row(self._all_but(), None, done))
        self.setFocusProxy(self.field)

    def _done(self) -> None:
        words = (self.field.text().strip(),) if self.field.text().strip() else ()
        if words != self.wanted.values:
            self._tell(values=words)


class DatesPopup(FilterPopup):
    """From one day to another, both included."""

    def __init__(self, parent: QWidget, tokens: Tokens, first: date, last: date) -> None:
        super().__init__(parent, tokens, tr("De um dia a outro"), between(first, last))
        self.first, self.last = DateBox(tokens), DateBox(tokens)
        for box, day, name in ((self.first, first, tr("De")), (self.last, last, tr("Até"))):
            box.setDisplayFormat(box.displayFormat().replace("  HH:mm", ""))
            box.setDate(QDate(day.year, day.month, day.day))
            box.setAccessibleName(name)
            box.setMinimumWidth(150)
            self.body.addLayout(row(label(name, "label", wrap=False), None, box))
        self.body.addLayout(row(None, button(tr("Aplicar"), "primary", on_click=self.apply)))

    def apply(self) -> None:
        days = [date(d.year(), d.month(), d.day()) for d in (self.first.date(), self.last.date())]
        self.changed.emit(between(min(days), max(days)))
        self.close()


# --- chips ----------------------------------------------------------------------------------------


class Chip(QFrame):
    """What was chosen: a click changes it, and the cross takes it away."""

    opened = Signal()
    removed = Signal()

    def __init__(self, text: str, tokens: Tokens, *, color: str = "", removable: bool = True,
                 tip: str = "", faded: bool = False) -> None:  # fmt: skip
        super().__init__()
        self.setProperty("role", "chip")
        line = QHBoxLayout(self)
        line.setContentsMargins(4, 0, 4 if removable else 10, 0)
        line.setSpacing(0)
        if color:
            mark = QLabel()
            mark.setFixedSize(12, 12)
            mark.setStyleSheet(f"background: {color}; border-radius: 6px;")
            line.addSpacing(6)
            line.addWidget(mark)
        self.name = QToolButton()
        self.name.setProperty("role", "chipName")
        self.name.setText(text)
        self.name.setAccessibleName(text)
        self.name.setCursor(Qt.CursorShape.PointingHandCursor)
        self.name.clicked.connect(self.opened.emit)
        if tip:
            self.name.setToolTip(tip)
        if faded:
            self.name.setProperty("faded", True)
        line.addWidget(self.name)
        if removable:
            cross = QToolButton()
            cross.setProperty("role", "chipCross")
            cross.setIcon(icons.icon("x", tokens.text_muted, 13))
            cross.setIconSize(icons.size(13))
            cross.setAccessibleName(tr("Tirar {what}").format(what=text))
            cross.setToolTip(cross.accessibleName())
            cross.setCursor(Qt.CursorShape.PointingHandCursor)
            cross.clicked.connect(self.removed.emit)
            line.addWidget(cross)


def chip_button(text: str, tokens: Tokens, icon_name: str = "", *,
                on_click: Callable[[QWidget], object]) -> QToolButton:  # fmt: skip
    """A dashed one, to add something."""
    widget = QToolButton()
    widget.setProperty("role", "chipAdd")
    widget.setText(f" {text}" if icon_name else text)
    widget.setAccessibleName(text)
    if icon_name:
        widget.setIcon(icons.icon(icon_name, tokens.text_muted, 14))
        widget.setIconSize(icons.size(14))
        widget.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
    widget.setCursor(Qt.CursorShape.PointingHandCursor)
    widget.clicked.connect(partial(on_click, widget))
    return widget


# --- lists of what there is -----------------------------------------------------------------------


def filter_entries(table: Table) -> list[Entry]:
    """Every filter, by group; the ones no run knows anything about are faded."""
    found = []
    for group in fields.Group:
        for field in fields.FIELDS:
            if field.group is not group or field.key in fields.HIDDEN or field.key == "medium":
                continue
            names = table.names(field.key)
            note = tr("sem registro") if not names else ""
            if len(names) == 1:
                note = next(iter(names.values()))
            found.append(Entry(field.key, field.title, tr(fields.GROUP_NAMES[group]), note,
                               enabled=bool(names)))  # fmt: skip
    found.append(Entry(TEXT, tr("Texto"), tr("Mais")))
    return found


def metric_entries(table: Table, *, prefix: str = "") -> list[Entry]:
    found = []
    for subject, name in metrics.SUBJECT_NAMES.items():
        for metric in metrics.CATALOG.values():
            if metric.subject is not subject:
                continue
            some = any(v is not None for v in table.numbers(metric.key))
            found.append(Entry(prefix + metric.key, metric.title, tr(name),
                               "" if some else tr("sem dados"), enabled=some,
                               words=tr(metric.help)))  # fmt: skip
    services = metrics.services(table)
    found += [Entry(prefix + key, metrics.named(key).title, tr("Serviços")) for key in services]
    return found


def split_entries(table: Table) -> list[Entry]:
    """What can make sides: only what has at least two values is worth it."""
    found = [Entry("", tr("Nada: tudo junto"))]
    count = len(table.names("source"))
    found.append(Entry("source", tr("Cenário e conexão"), note=str(count), enabled=count > 0))
    found += [
        Entry(fields.EVENT + e.id, tr("Antes e depois: {event}").format(event=e.title))
        for e in table.around.events[:6]
    ]
    for group in fields.Group:
        for field in fields.FIELDS:
            month = field.key in ("month", "week")
            if (
                field.group is not group
                or not field.split
                or (field.key in fields.HIDDEN and not month)
            ):
                continue
            size = len(table.names(field.key))
            found.append(Entry(field.key, field.title, tr(fields.GROUP_NAMES[group]),
                               str(size) if size else "", enabled=size > 1))  # fmt: skip
    return found


def editor_for(parent: QWidget, tokens: Tokens, table: Table, wanted: Filter,
               counts: Mapping[str, int]) -> FilterPopup:  # fmt: skip
    if wanted.field == TEXT:
        return TextPopup(parent, tokens, wanted)
    if wanted.field.startswith(METRIC):
        return RangePopup(parent, tokens, table, wanted)
    if wanted.field == WHEN:
        raise ValueError(wanted.field)
    return ValuesPopup(parent, tokens, table, wanted, counts)


__all__ = [
    "Chip",
    "DatesPopup",
    "Entry",
    "FilterPopup",
    "ListPopup",
    "NumberField",
    "Popup",
    "RangePopup",
    "TextPopup",
    "ValuesPopup",
    "chip_button",
    "editor_for",
    "filter_entries",
    "metric_entries",
    "split_entries",
]
