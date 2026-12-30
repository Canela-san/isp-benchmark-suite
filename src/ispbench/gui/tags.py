"""Labels of the runs: ``chuva``, ``festa``, ``roteador novo``. A person writes them once and they
become a filter in the history and in the analysis."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from functools import partial

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import QCheckBox, QLineEdit, QWidget

from ispbench.explore.filters import plain
from ispbench.gui.choosers import Chip, Popup, chip_button
from ispbench.gui.theme import Tokens
from ispbench.gui.widgets import Flow, clear_layout, label
from ispbench.i18n import tr

LONGEST = 30
SHOWN = 12


class TagsPopup(Popup):
    """The labels there are, ticked when the runs have them, and a field for a new one."""

    changed = Signal(str, bool)

    def __init__(self, parent: QWidget, known: Sequence[str], share: Mapping[str, float]) -> None:
        """``share``: of the chosen runs, how many have each label, from 0 to 1."""
        super().__init__(parent, tr("Etiquetas"))
        self.new = QLineEdit()
        self.new.setMaxLength(LONGEST)
        self.new.setPlaceholderText(tr("Nova etiqueta e Enter"))
        self.new.setAccessibleName(tr("Nova etiqueta"))
        self.new.setMinimumWidth(230)
        self.new.returnPressed.connect(self._add)
        self.body.addWidget(self.new)
        self.boxes: dict[str, QCheckBox] = {}
        names = sorted({*known, *share}, key=lambda n: (-share.get(n, 0.0), plain(n)))
        for name in names[:SHOWN]:
            self._box(name, share.get(name, 0.0))
        if not names:
            self.body.addWidget(
                label(tr("Ex.: chuva, festa, roteador novo. Depois dá para filtrar por ela."),
                      "small")
            )  # fmt: skip
        self.setFocusProxy(self.new)

    def _box(self, name: str, share: float) -> None:
        box = QCheckBox(name)
        some = 0 < share < 1
        box.setTristate(some)
        box.setCheckState(
            Qt.CheckState.PartiallyChecked
            if some
            else Qt.CheckState.Checked
            if share
            else Qt.CheckState.Unchecked
        )
        box.clicked.connect(partial(self._clicked, name))
        self.boxes[name] = box
        self.body.addWidget(box)

    def _clicked(self, name: str) -> None:
        box = self.boxes[name]
        on = box.checkState() is not Qt.CheckState.Unchecked
        box.setTristate(False)
        box.setChecked(on)
        self.changed.emit(name, on)

    def _add(self) -> None:
        text = " ".join(self.new.text().replace(",", " ").split())
        if not text:
            return
        self.new.clear()
        same = next((n for n in self.boxes if plain(n) == plain(text)), None)
        if same is None:
            self._box(text, 1.0)
            self.adjustSize()
        else:
            text = same
            self.boxes[same].setTristate(False)
            self.boxes[same].setChecked(True)
        self.changed.emit(text, True)


class TagsLine(QWidget):
    """The labels of one run, to read, take out and add."""

    changed = Signal(str, bool)

    def __init__(self, tokens: Tokens, tags: Sequence[str], known: Sequence[str]) -> None:
        super().__init__()
        self.tokens = tokens
        self.tags = list(tags)
        self.known = list(known)
        self.line = Flow()
        self.setLayout(self.line)
        self._fill()

    def _fill(self) -> None:
        clear_layout(self.line)
        for tag in self.tags:
            chip = Chip(tag, self.tokens)
            chip.opened.connect(partial(self.open, chip))
            chip.removed.connect(partial(self.put, tag, on=False))
            self.line.addWidget(chip)
        self.add_button = chip_button(tr("Etiqueta"), self.tokens, "tag", on_click=self.open)
        self.line.addWidget(self.add_button)

    def open(self, anchor: QWidget) -> TagsPopup:
        del anchor  # it goes away with the first change
        popup = TagsPopup(self, self.known, dict.fromkeys(self.tags, 1.0))
        popup.changed.connect(lambda name, on: self.put(name, on=on))
        popup.open_under(self)
        return popup

    def put(self, tag: str, *, on: bool) -> None:
        self.tags = [t for t in self.tags if t != tag] + ([tag] if on else [])
        self._fill()
        self.changed.emit(tag, on)


__all__ = ["TagsLine", "TagsPopup"]
