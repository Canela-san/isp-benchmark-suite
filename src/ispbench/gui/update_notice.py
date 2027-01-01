"""There is a newer version: what it says and how to get it, in the way this computer does it."""

from __future__ import annotations

from collections.abc import Callable

from PySide6.QtGui import QGuiApplication
from PySide6.QtWidgets import QWidget

from ispbench import __version__, updates
from ispbench.gui import desktop
from ispbench.gui.context import AppContext
from ispbench.gui.widgets import Card, Sheet, button, label, link, row
from ispbench.i18n import tr


class UpdateDialog(Sheet):
    def __init__(
        self, ctx: AppContext, parent: QWidget, version: str, open_again: Callable[[], object]
    ) -> None:
        """Without ``version``, it is already here and only waits for the app to open again."""
        title = tr("Saiu a versão {v}").format(v=version) if version else tr("O app foi atualizado")
        super().__init__(parent, title)
        self.ctx, self.version = ctx, version
        self._open_again = open_again
        if not version:
            self.body.addWidget(label(tr(
                "A versão nova já está instalada, e esta janela ainda é a antiga. Abra de novo "
                "para usar: nada seu se perde."
            )))  # fmt: skip
            later = button(tr("Depois"), on_click=self.reject)
            self.now = button(tr("Abrir de novo"), "primary", icon_name="refresh-cw",
                              tokens=ctx.tokens, on_click=self._again)  # fmt: skip
            self.buttons(None, later, self.now)
            self.now.setDefault(True)
            return
        self.body.addWidget(
            label(tr("Você usa a {v}. Nada seu se perde.").format(v=__version__), "muted")
        )
        by_apt = updates.kind() == "deb"
        if by_apt:
            self.body.addWidget(label(tr(
                "Ela chega com as atualizações do sistema, na loja de aplicativos. Para ter agora, "
                "cole isto no terminal:"
            )))  # fmt: skip
            box = Card(role="quiet", margins=(16, 12, 16, 12))
            self.command = label(updates.APT, "strong", selectable=True)
            box.add(self.command)
            self.body.addWidget(box)
            self.said = label("", "small")
            self.said.hide()
            self.body.addWidget(self.said)
        else:
            self.body.addWidget(label(tr("Baixe na página da versão e instale por cima.")))
        self.body.addLayout(row(link(tr("Ver o que mudou"), self._notes), None))
        skip = link(tr("Pular esta versão"), self._skip)
        later = button(tr("Depois"), on_click=self.reject)
        self.now = button(
            tr("Copiar o comando") if by_apt else tr("Abrir a página"),
            "primary",
            icon_name="copy" if by_apt else "external-link",
            tokens=ctx.tokens,
            on_click=self._copy if by_apt else self._page,
        )
        self.now.setDefault(True)
        self.buttons(skip, None, later, self.now)
        self.now.setFocus()

    def _notes(self) -> None:
        desktop.open_url(updates.NOTES.format(version=self.version))

    def _copy(self) -> None:
        QGuiApplication.clipboard().setText(updates.APT)
        self.said.show()
        self.said.setText(tr("Copiado. Depois de instalar, abra o app de novo."))

    def _page(self) -> None:
        desktop.open_url(updates.PAGE)
        self.accept()

    def _skip(self) -> None:
        self.ctx.save_config(self.ctx.config.with_(updates_off=self.version))
        self.accept()

    def _again(self) -> None:
        self.accept()
        self._open_again()


__all__ = ["UpdateDialog"]
