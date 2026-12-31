"""The notices on the phone, in Configurações (``ispbench.phone``)."""

from __future__ import annotations

import threading
from typing import TYPE_CHECKING

from PySide6.QtCore import QObject, Signal
from PySide6.QtGui import QGuiApplication
from PySide6.QtWidgets import QCheckBox, QInputDialog, QWidget

from ispbench import phone
from ispbench.config import NTFY
from ispbench.gui import dialogs
from ispbench.gui.widgets import CARD_MARGINS, Card, button, column, label, link, row
from ispbench.i18n import tr

if TYPE_CHECKING:
    from ispbench.gui.pages.settings import SettingsPage


class PhoneCard(QObject):
    changed = Signal()
    _sent = Signal(bool)

    def __init__(self, page: SettingsPage) -> None:
        super().__init__(page)
        self.page = page
        self.ctx = page.ctx
        self.sending = False
        self._sent.connect(self._answered)

    def card(self) -> Card:
        ctx, t = self.ctx, self.ctx.tokens
        settings = ctx.config
        card = Card(margins=(22, 18, 22, 18))
        card.add(label(tr("Avisos no celular"), "h3"))
        on = QCheckBox(tr("Mandar os avisos também para o celular"))
        on.setChecked(phone.is_on(settings))
        on.toggled.connect(self.turn)
        card.add(on)
        if not phone.is_on(settings):
            card.add(label(tr(
                "Quedas da internet, cabo lento e campanhas chegam pelo ntfy, um app gratuito que "
                "não pede conta."
            ), "muted"))  # fmt: skip
            return card
        name = label(settings.phone_topic, "strong", selectable=True, wrap=False)
        name.setAccessibleName(tr("Seu tópico: {name}").format(name=settings.phone_topic))
        steps = column(
            label(tr("1. Instale o app ntfy no celular.")),
            label(tr("2. Nele, adicione este tópico:")),
            row(name, button(tr("Copiar"), icon_name="copy", tokens=t, on_click=self.copy),
                link(tr("Sortear outro"), self.draw), None),
            spacing=6,
        )  # fmt: skip
        if settings.phone_server != NTFY:
            steps.addWidget(label(tr("Servidor: {address}").format(address=settings.phone_server)))
        card.add(steps)
        test = button(tr("Mandando…") if self.sending else tr("Mandar um aviso de teste"),
                      icon_name="bell-ring", tokens=t, on_click=self.test)  # fmt: skip
        test.setEnabled(not self.sending)
        card.add(self.page.fold(
            row(test, link(tr("Usar outro servidor…"), self.choose_server), None),
            inside=CARD_MARGINS,
        ))  # fmt: skip
        card.add(label(tr(
            "O texto do aviso passa pelo servidor do ntfy, que o guarda por algumas horas. O nome "
            "do tópico vale como uma senha: quem souber lê os avisos. Uma queda só é avisada "
            "quando a internet volta."
        ), "small"))  # fmt: skip
        return card

    def turn(self, on: bool) -> None:
        settings = self.ctx.config
        topic = settings.phone_topic or phone.new_topic()
        self.ctx.save_config(settings.with_(phone=on, phone_topic=topic))
        self.changed.emit()

    def copy(self) -> None:
        clipboard = QGuiApplication.clipboard()
        if clipboard is not None:
            clipboard.setText(self.ctx.config.phone_topic)
        self.ctx.say(tr("Tópico copiado"))

    def draw(self) -> None:
        """For when the name was seen by who should not."""
        self.ctx.save_config(self.ctx.config.with_(phone_topic=phone.new_topic()))
        self.changed.emit()
        self.ctx.say(tr("Tópico novo: troque também no celular"))

    def choose_server(self) -> None:
        parent: QWidget = self.page
        text, ok = QInputDialog.getText(
            parent, tr("Usar outro servidor"),
            tr("Endereço do seu servidor ntfy (vazio para o ntfy.sh):"),
            text="" if self.ctx.config.phone_server == NTFY else self.ctx.config.phone_server,
        )  # fmt: skip
        if not ok:
            return
        address = text.strip().rstrip("/") or NTFY
        if phone.server_problem(address):
            dialogs.inform(parent, tr("Este endereço não serve"),
                           tr("Ele precisa começar com https://. Sem criptografia, só dentro da "
                              "sua rede."), error=True)  # fmt: skip
            return
        self.ctx.save_config(self.ctx.config.with_(phone_server=address))
        self.changed.emit()

    def test(self) -> None:
        settings = self.ctx.config
        title, text = "ISP Bench", tr("Funcionou: os avisos vão chegar aqui.")
        self.sending = True
        self.changed.emit()

        def work() -> None:
            self._sent.emit(phone.send(settings, title, text, tries=1))

        threading.Thread(target=work, name="ispbench-phone", daemon=True).start()

    def _answered(self, arrived: bool) -> None:
        self.sending = False
        self.changed.emit()
        self.ctx.say(
            tr("Aviso mandado: olhe o celular") if arrived
            else tr("Não deu para mandar. Confira a internet e o endereço do servidor.")
        )  # fmt: skip


__all__ = ["PhoneCard"]
