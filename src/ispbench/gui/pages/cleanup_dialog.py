"""The measurements that may be about something else, by reason, to leave out or to keep."""

from __future__ import annotations

from collections.abc import Sequence

from PySide6.QtWidgets import QCheckBox, QDialog, QVBoxLayout, QWidget

from ispbench import textfmt
from ispbench.analysis.cleanup import Suspect
from ispbench.gui.widgets import button, label, link, row
from ispbench.i18n import tr


class CleanupDialog(QDialog):
    def __init__(self, parent: QWidget, found: Sequence[Suspect]) -> None:
        super().__init__(parent)
        self.setWindowTitle(tr("Medições a rever"))
        self.keep = False
        """The person looked, and they are fine as they are."""
        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 22, 24, 18)
        layout.setSpacing(8)
        layout.addWidget(label(tr("Medições a rever"), "h2"))
        layout.addWidget(label(tr(
            "Algo além da internet pode ter pesado nestas. As desconsideradas continuam no "
            "histórico, mas saem das médias e das comparações."
        ), "muted"))  # fmt: skip
        layout.addSpacing(6)
        self.boxes: list[tuple[QCheckBox, Suspect]] = []
        for suspect in found:
            box = QCheckBox(f"{tr(suspect.title)} · {textfmt.runs(len(suspect.run_ids))}")
            box.setAccessibleDescription(tr(suspect.text))
            box.toggled.connect(self._changed)
            self.boxes.append((box, suspect))
            layout.addWidget(box)
            hint = label(tr(suspect.text), "small")
            hint.setContentsMargins(26, 0, 0, 6)
            layout.addWidget(hint)
        layout.addStretch(1)
        self.go = button(tr("Desconsiderar"), "primary", on_click=self.accept)
        layout.addLayout(row(link(tr("Deixar todas como estão"), self._as_they_are), None,
                             button(tr("Cancelar"), on_click=self.reject), self.go))  # fmt: skip
        self._changed()
        self.ensurePolished()
        self.setMinimumWidth(540)
        self.setMinimumHeight(layout.totalHeightForWidth(540))

    def _changed(self, *_: object) -> None:
        self.go.setEnabled(bool(self.chosen))

    def _as_they_are(self) -> None:
        self.keep = True
        self.accept()

    @property
    def chosen(self) -> list[str]:
        return [i for box, suspect in self.boxes if box.isChecked() for i in suspect.run_ids]


__all__ = ["CleanupDialog"]
