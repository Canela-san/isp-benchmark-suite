"""Going back to a copy of the database: each one with its date, why it was made and what it has."""

from __future__ import annotations

from PySide6.QtWidgets import QButtonGroup, QDialog, QRadioButton, QScrollArea, QVBoxLayout, QWidget

from ispbench import textfmt
from ispbench.domain.clock import parse_utc
from ispbench.gui.context import AppContext
from ispbench.gui.widgets import button, label, row, within_screen
from ispbench.i18n import N_, tr
from ispbench.storage import copies
from ispbench.storage.copies import Copy, Kind

KIND_TEXT = {
    Kind.AUTO: N_("cópia da semana"),
    Kind.UPDATE: N_("feita antes de atualizar o app"),
    Kind.UNDO: N_("feita antes de voltar a uma cópia"),
}


def contents(copy: Copy) -> str:
    """``312 medições, a última em 24/12 às 10:31``."""
    text = textfmt.runs(copy.runs)
    if copy.last_run_at is None:
        return text
    when = textfmt.when(parse_utc(copy.last_run_at).astimezone(), year=True)
    return tr("{runs}, a última em {when}").format(runs=text, when=when)


class CopiesDialog(QDialog):
    def __init__(self, ctx: AppContext, parent: QWidget) -> None:
        super().__init__(parent)
        self.setWindowTitle(tr("Voltar a uma cópia"))
        self.found = copies.copies(ctx.db.copies_folder)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 22, 24, 18)
        layout.setSpacing(14)
        layout.addWidget(label(tr("Voltar a uma cópia"), "h2"))
        layout.addWidget(
            label(
                tr(
                    "Os cenários, as medições e as campanhas voltam a ser os da cópia. O que há "
                    "agora ({runs}) é copiado antes, então dá para desfazer."
                ).format(runs=textfmt.runs(ctx.db.runs.count())),
                "muted",
            )
        )
        holder = QWidget()
        inside = QVBoxLayout(holder)
        inside.setContentsMargins(0, 0, 0, 0)
        inside.setSpacing(4)
        self.group = QButtonGroup(self)
        for index, copy in enumerate(self.found):
            made = textfmt.when(copy.made_at.astimezone(), year=True)
            choice = QRadioButton(f"{made} · {tr(KIND_TEXT[copy.kind])}")
            choice.setAccessibleDescription(contents(copy))
            self.group.addButton(choice, index)
            hint = label(contents(copy), "small")
            hint.setContentsMargins(26, 0, 0, 8)
            inside.addWidget(choice)
            inside.addWidget(hint)
        inside.addStretch(1)
        area = QScrollArea()
        area.setObjectName("plainScroll")
        area.setWidgetResizable(True)
        area.setFrameShape(QScrollArea.Shape.NoFrame)
        area.setWidget(holder)
        area.setMinimumHeight(min(320, holder.sizeHint().height() + 8))
        layout.addWidget(area, 1)
        self.accept_button = button(tr("Voltar a esta cópia"), "primary", on_click=self.accept)
        self.accept_button.setEnabled(False)
        self.group.idToggled.connect(lambda *_: self.accept_button.setEnabled(True))
        layout.addLayout(
            row(None, button(tr("Cancelar"), on_click=self.reject), self.accept_button)
        )
        within_screen(self, 540, self.sizeHint().height())

    @property
    def chosen(self) -> Copy | None:
        index = self.group.checkedId()
        return self.found[index] if index >= 0 else None


__all__ = ["CopiesDialog", "contents"]
