"""The runs as a table: what the history shows of each one. Only what is in sight is written, so ten
thousand runs open as fast as ten."""

from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

from PySide6.QtCore import QAbstractTableModel, QModelIndex, QObject, QPersistentModelIndex, Qt
from PySide6.QtGui import QColor, QFont

from ispbench import textfmt
from ispbench.analysis.stability import stability
from ispbench.domain import Medium, RunStatus
from ispbench.domain import flags as run_flags
from ispbench.environment import Scene, Trait, connection_of
from ispbench.gui.pages.run import PROFILE_NAMES
from ispbench.gui.theme import Tokens
from ispbench.i18n import N_, tr, trn
from ispbench.services import Measured

STATUS = {
    RunStatus.OK: N_("Concluída"),
    RunStatus.PARTIAL: N_("Em parte"),
    RunStatus.FAILED: N_("Falhou"),
    RunStatus.CANCELLED: N_("Interrompida"),
}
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
_NO_NUMBER = float("inf")


@dataclass(slots=True)
class Shelf:
    """The runs of the table and what is needed to write them."""

    items: Sequence[Measured] = ()
    titles: dict[str, str] = field(default_factory=dict)
    where: Scene | None = None
    since: dict[str, datetime] = field(default_factory=dict)
    """When each one was thrown away; only in the trash."""


type _Cell = tuple[str, object]
"""What it says, and what puts it in order."""


def _number(text: str, value: float | None, missing: float = -_NO_NUMBER) -> _Cell:
    return text, missing if value is None else value


def _text(value: str | None) -> _Cell:
    return value or textfmt.DASH, value or "\uffff"


class RunsModel(QAbstractTableModel):
    def __init__(self, tokens: Tokens, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self.tokens = tokens
        self.shelf = Shelf()
        self.rows: list[Measured] = []
        self._cells: dict[tuple[str, int], _Cell] = {}
        self._tips: dict[str, str] = {}
        self._year = datetime.now().astimezone().year
        self._italic: QFont | None = None
        self._write: dict[int, Callable[[Measured], _Cell]] = {
            PICK: lambda i: ("", i.metrics.started_at),
            WHEN: lambda i: (
                textfmt.when(i.metrics.local_time, year=i.metrics.local_time.year != self._year),
                i.metrics.started_at,
            ),
            SCENARIO: self._scenario,
            LINK: _link,
            ROOM: lambda i: (i.run.room or "—", i.run.room or ""),
            COMPUTER: self._computer,
            PROFILE: lambda i: (
                tr(PROFILE_NAMES.get(str(i.run.profile), str(i.run.profile))), str(i.run.profile)
            ),
            DOWN: lambda i: _number(textfmt.mbps(i.metrics.download_mbps),
                                    i.metrics.download_mbps),
            UP: lambda i: _number(textfmt.mbps(i.metrics.upload_mbps), i.metrics.upload_mbps),
            LATENCY: lambda i: _number(textfmt.ms(i.metrics.latency_ms), i.metrics.latency_ms,
                                       _NO_NUMBER),
            LOSS: lambda i: _number(textfmt.pct(i.metrics.loss_pct), i.metrics.loss_pct,
                                    _NO_NUMBER),
            STATE: self._state,
            STAR: lambda i: ("", int(i.run.starred)),
            TAGS: lambda i: (", ".join(i.run.tags), ", ".join(i.run.tags) or "\uffff"),
            STEADY: _steady,
            JITTER: lambda i: _number(textfmt.ms(i.metrics.jitter_ms), i.metrics.jitter_ms),
            BLOAT: lambda i: _number(i.metrics.bufferbloat_grade or textfmt.DASH,
                                     i.metrics.bufferbloat_ms),
            SIGNAL: _signal,
            CHANNEL: lambda i: _number(str(i.run.wifi_channel or textfmt.DASH),
                                       i.run.wifi_channel),
            RATE: lambda i: _number(textfmt.mbps(i.metrics.wifi_rate_mbps),
                                    i.metrics.wifi_rate_mbps),
            PORT: _port,
            ISP: lambda i: _text(i.run.isp_name_seen),
            ROUTER: lambda i: _text(i.run.router_name),
        }  # fmt: skip

    def show(self, shelf: Shelf, column: int, order: Qt.SortOrder) -> None:
        self.beginResetModel()
        self.shelf = shelf
        self._cells.clear()
        self._tips.clear()
        self._year = datetime.now().astimezone().year
        self.rows = self._ordered(shelf.items, column, order)
        self.endResetModel()

    # --- Qt ------------------------------------------------------------------------------------

    def rowCount(self, parent: QModelIndex | QPersistentModelIndex | None = None) -> int:  # noqa: N802 - Qt
        return 0 if parent is not None and parent.isValid() else len(self.rows)

    def columnCount(self, parent: QModelIndex | QPersistentModelIndex | None = None) -> int:  # noqa: N802 - Qt
        return 0 if parent is not None and parent.isValid() else len(COLUMNS)

    def data(
        self, index: QModelIndex | QPersistentModelIndex, role: int = Qt.ItemDataRole.DisplayRole
    ) -> Any:
        if not index.isValid():
            return None
        item, column = self.rows[index.row()], index.column()
        if role == Qt.ItemDataRole.DisplayRole:
            return self.cell(item, column)[0]
        if role == Qt.ItemDataRole.TextAlignmentRole:
            return _RIGHT if column in _NUMBERS else _LEFT
        if role == RUN_ROLE:
            return item.run.id
        if role == SORT_ROLE:
            return self.cell(item, column)[1]
        if role == Qt.ItemDataRole.ToolTipRole:
            return self._tip(item)
        if item.run.ignored and role == Qt.ItemDataRole.ForegroundRole:
            return QColor(self.tokens.text_muted)
        if item.run.ignored and role == Qt.ItemDataRole.FontRole:
            if self._italic is None:
                self._italic = QFont()
                self._italic.setItalic(True)
            return self._italic
        return None

    def headerData(  # noqa: N802 - Qt
        self, section: int, orientation: Qt.Orientation, role: int = Qt.ItemDataRole.DisplayRole
    ) -> Any:
        if orientation is not Qt.Orientation.Horizontal or not 0 <= section < len(COLUMNS):
            return None
        if role == Qt.ItemDataRole.DisplayRole:
            if section == STAR:
                return ""
            if section == STATE and self.shelf.since:
                return tr("Apagada")
            name = COLUMNS[section][1]
            return tr(name) if name else ""
        if role == Qt.ItemDataRole.ToolTipRole and section == STAR:
            return tr("Favorita")
        if role == Qt.ItemDataRole.TextAlignmentRole:
            return _RIGHT if section in _NUMBERS else _LEFT
        return None

    def sort(self, column: int, order: Qt.SortOrder = Qt.SortOrder.AscendingOrder) -> None:
        if not self.rows or not PICK <= column < len(COLUMNS):
            return
        self.layoutAboutToBeChanged.emit()
        before = self.persistentIndexList()
        held = [(self.rows[i.row()].run.id, i.column()) for i in before]
        self.rows = self._ordered(self.rows, column, order)
        if held:
            places = self.places()
            self.changePersistentIndexList(
                before, [self.index(places[name], at) for name, at in held]
            )
        self.layoutChanged.emit()

    # --- what it says ---------------------------------------------------------------------------

    def cell(self, item: Measured, column: int) -> _Cell:
        name = item.run.id, column
        known = self._cells.get(name)
        if known is None:
            known = self._cells[name] = self._write[column](item)
        return known

    def places(self) -> dict[str, int]:
        """In which line each run is."""
        return {item.run.id: number for number, item in enumerate(self.rows)}

    def _ordered(
        self, items: Sequence[Measured], column: int, order: Qt.SortOrder
    ) -> list[Measured]:
        found = [
            # The usual order needs no text: writing thousands of dates takes longer than sorting.
            (
                item.metrics.started_at if column in (PICK, WHEN) else self.cell(item, column)[1],
                item,
            )
            for item in items
        ]
        found.sort(key=lambda pair: pair[0], reverse=order is Qt.SortOrder.DescendingOrder)  # type: ignore[arg-type,return-value]
        return [item for _, item in found]

    def _scenario(self, item: Measured) -> _Cell:
        title = self.shelf.titles.get(item.run.scenario_id, "—")
        return item.run.title or title, title

    def _computer(self, item: Measured) -> _Cell:
        known = self.shelf.where.of(item.run, Trait.COMPUTER) if self.shelf.where else None
        return (known[1], known[1]) if known else ("—", "")

    def _state(self, item: Measured) -> _Cell:
        run, thrown = item.run, self.shelf.since.get(item.run.id)
        if thrown is not None:
            return textfmt.ago(thrown.astimezone()), thrown.timestamp()
        state = tr(STATUS.get(run.status, str(run.status)))
        if run.ignored:
            return tr("Desconsiderada"), state
        if count := len(marks(item)):
            return f"{state} · {trn('{n} aviso', '{n} avisos', count).format(n=count)}", state
        return state, state

    def _tip(self, item: Measured) -> str | None:
        run, where = item.run, self.shelf.where
        if run.id not in self._tips:
            seen = [known[1] for trait in Trait if where and (known := where.of(run, trait))]
            self._tips[run.id] = "\n".join([*seen, *(run_flags.describe(f) for f in marks(item))])
        return self._tips[run.id] or None


_NUMBERS = frozenset(NUMBERS)
_RIGHT = Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter
_LEFT = Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter


def _link(item: Measured) -> _Cell:
    kind = connection_of(item.run)
    return (kind.short, str(kind.order)) if kind else ("—", "9")


def _steady(item: Measured) -> _Cell:
    found = stability(item.metrics)
    if found is None:
        return textfmt.DASH, -_NO_NUMBER
    return textfmt.unit(found.score, textfmt.SCORE), found.score


def _signal(item: Measured) -> _Cell:
    signal = item.seen.signal_dbm
    return _number(textfmt.unit(signal, "dBm") if signal is not None else textfmt.DASH, signal)


def _port(item: Measured) -> _Cell:
    run = item.run
    known = run.link_mbps if run.iface_kind is Medium.ETHERNET else None
    return _number(textfmt.link(known) if known else textfmt.DASH, known)


def marks(item: Measured) -> list[str]:
    """What is worth a warning about it."""
    return [f for f in item.run.flags if f != run_flags.LEGACY_IMPORT]
