"""The measurements that may be about something else, by reason, to leave out or to keep."""

from __future__ import annotations

from collections.abc import Sequence

from PySide6.QtWidgets import QCheckBox, QWidget

from ispbench import textfmt
from ispbench.analysis.cleanup import Suspect
from ispbench.gui.widgets import Sheet, button, label, link
from ispbench.i18n import tr


class CleanupDialog(Sheet):
    def __init__(self, parent: QWidget, found: Sequence[Suspect]) -> None:
        super().__init__(parent, tr("Medições a rever"), width=540, spacing=8)
        self.keep = False
        """The person looked, and they are fine as they are."""
        layout = self.body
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
        self.go = button(tr("Desconsiderar"), "primary", on_click=self.accept)
        self.buttons(link(tr("Deixar todas como estão"), self._as_they_are), None,
                     button(tr("Cancelar"), on_click=self.reject), self.go)  # fmt: skip
        self._changed()

    def _changed(self, *_: object) -> None:
        self.go.setEnabled(bool(self.chosen))

    def _as_they_are(self) -> None:
        self.keep = True
        self.accept()

    @property
    def chosen(self) -> list[str]:
        return [i for box, suspect in self.boxes if box.isChecked() for i in suspect.run_ids]


__all__ = ["CleanupDialog"]
