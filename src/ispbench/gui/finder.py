"""Ctrl+K: one field to go anywhere (docs/plano/13, 13.2): what the app does, its screens, the
homes, the rooms, the charts and each measurement."""

from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import dataclass

from PySide6.QtCore import QPoint
from PySide6.QtWidgets import QListWidgetItem, QWidget

from ispbench.explore.filters import plain
from ispbench.gui.choosers import KEY, NOTE, Popup, _List, _Search
from ispbench.gui.theme import Tokens
from ispbench.gui.widgets import label
from ispbench.i18n import tr

WIDTH = 620
MOST_OF_EACH = 6


@dataclass(frozen=True, slots=True)
class Place:
    """Somewhere to go, or something to do."""

    name: str
    group: str
    go: Callable[[], object]
    note: str = ""
    words: str = ""
    """More to find it by."""
    usual: bool = False
    """Shown before anything is typed."""


def found(places: Sequence[Place], text: str) -> list[Place]:
    """What has every word typed. In each group, the names that start with what was typed first."""
    words = plain(text).split()
    if not words:
        return [p for p in places if p.usual]
    hits: dict[str, list[tuple[int, int, Place]]] = {}
    for index, place in enumerate(places):
        name = plain(place.name)
        everything = f"{name} {plain(place.note)} {plain(place.words)} {plain(place.group)}"
        if not all(w in everything for w in words):
            continue
        in_name = all(w in name for w in words)
        rank = 0 if name.startswith(words[0]) and in_name else 1 if in_name else 2
        hits.setdefault(place.group, []).append((rank, index, place))
    groups = sorted(hits.values(), key=lambda g: min(g)[0])
    return [p for group in groups for _, _, p in sorted(group)[:MOST_OF_EACH]]


class Finder(Popup):
    def __init__(
        self, parent: QWidget, tokens: Tokens, places: Callable[[], Sequence[Place]],
        more: Callable[[], Sequence[Place]],
    ) -> None:  # fmt: skip
        """``more``: the many, asked for only once something is typed."""
        super().__init__(parent)
        self.setAccessibleName(tr("Ir para"))
        self.tokens = tokens
        self._places = list(places())
        self._more: Callable[[], Sequence[Place]] | None = more
        self.shown: list[Place] = []
        self.list = _List(tokens, tr("O que foi achado"))
        self.search = _Search(tokens, self.list, self._take)
        self.search.setPlaceholderText(tr("Ir para, fazer ou achar…"))
        self.search.textChanged.disconnect()
        self.search.textChanged.connect(self.look)
        self.nothing = label(tr("Nada com estas palavras."), "muted")
        self.list.itemClicked.connect(self._take)
        self.list.itemActivated.connect(self._take)
        for part in (self.search, self.list, self.nothing):
            self.body.addWidget(part)
        self.body.addStretch(1)
        self.setFixedWidth(WIDTH)
        self.setFocusProxy(self.search)
        self.look("")

    def look(self, text: str) -> None:
        if text.strip() and self._more is not None:
            self._places += self._more()
            self._more = None
        self.shown = found(self._places, text)
        self.list.clear()
        group = None
        for index, place in enumerate(self.shown):
            if place.group != group:
                self.list.heading(place.group, self.tokens)
                group = place.group
            item = QListWidgetItem(place.name)
            item.setData(KEY, str(index))
            item.setData(NOTE, place.note)
            self.list.addItem(item)
        self.list.setVisible(bool(self.shown))
        self.nothing.setVisible(not self.shown)
        self.list.fit(480)
        first = self.list.first()
        if first is not None:
            self.list.setCurrentItem(first)
        self.adjustSize()

    def open_over(self, window: QWidget) -> None:
        self.ensurePolished()
        self.adjustSize()
        corner = window.mapToGlobal(QPoint((window.width() - self.width()) // 2, 84))
        self.move(corner)
        self.show()
        self.search.setFocus()

    def _take(self, item: QListWidgetItem) -> None:
        key = item.data(KEY)
        if key is None or not self.isEnabled():
            return
        self.setEnabled(False)  # Enter and a click may both arrive
        place = self.shown[int(key)]
        self.close()
        place.go()


__all__ = ["Finder", "Place", "found"]
