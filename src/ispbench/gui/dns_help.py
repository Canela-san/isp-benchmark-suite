"""The DNS notice, on the home screen and on a result, and how to change the DNS.

The app never changes the system's network: it says what is slow, compares, and teaches."""

from __future__ import annotations

import sys
from collections.abc import Callable, Sequence
from functools import partial

from PySide6.QtCore import QRectF, QSize, Qt
from PySide6.QtGui import QColor, QGuiApplication, QPainter, QPaintEvent, QShowEvent
from PySide6.QtWidgets import QDialog, QSizePolicy, QVBoxLayout, QWidget

from ispbench.analysis.dns_advice import DnsAdvice
from ispbench.gui import icons
from ispbench.gui.theme import Tokens
from ispbench.gui.widgets import Card, button, column, grid, label, link, row
from ispbench.i18n import N_, tr

ADDRESSES = {
    "1.1.1.1": ("1.1.1.1", "1.0.0.1", "2606:4700:4700::1111", "2606:4700:4700::1001"),
    "8.8.8.8": ("8.8.8.8", "8.8.4.4", "2001:4860:4860::8888", "2001:4860:4860::8844"),
    "9.9.9.9": ("9.9.9.9", "149.112.112.112", "2620:fe::fe", "2620:fe::9"),
}
"""Main and spare, IPv4 and IPv6. The spare matters: with a single server, its failure is ours."""

ROUTER_STEPS = (
    N_(
        "Abra a página do roteador no navegador. O endereço e a senha costumam estar na etiqueta "
        "dele."
    ),
    N_("Procure por DNS, nas opções de internet (WAN) ou de rede local (DHCP)."),
    N_("Troque os endereços pelos de cima, salve e reinicie o roteador."),
)
SYSTEM_STEPS = {
    "win32": (
        N_("Abra Configurações > Rede e Internet e escolha a sua conexão, Wi-Fi ou Ethernet."),
        N_("Em “Atribuição do servidor DNS”, clique em Editar e escolha Manual."),
        N_("Ligue o IPv4 e digite os dois endereços. Se houver IPv6, faça o mesmo nele."),
    ),
    "linux": (
        N_("Abra as configurações de rede do sistema e os ajustes da conexão em uso."),
        N_("Na parte de IPv4, desligue o DNS automático e digite os dois endereços."),
        N_("Faça o mesmo no IPv6, se ele estiver ligado, e conecte de novo."),
    ),
}


class RaceBars(QWidget):
    """Two times as two bars: the gap is seen before the numbers are read."""

    ROW = 34

    def __init__(self, tokens: Tokens, items: Sequence[tuple[str, float, str, str]]) -> None:
        """``items``: name, number, how it reads, and color."""
        super().__init__()
        self.tokens = tokens
        self.items = tuple(items)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.setAccessibleName(", ".join(f"{name}: {text}" for name, _, text, _ in self.items))

    def sizeHint(self) -> QSize:  # noqa: N802 - Qt
        return QSize(250, self.ROW * len(self.items))

    def minimumSizeHint(self) -> QSize:  # noqa: N802 - Qt
        return QSize(190, self.ROW * len(self.items))

    def paintEvent(self, event: QPaintEvent) -> None:  # noqa: N802 - Qt
        del event
        t = self.tokens
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        font = self.font()
        font.setPixelSize(13)
        longest = max((value for _, value, _, _ in self.items), default=0.0) or 1.0
        for index, (name, value, text, color) in enumerate(self.items):
            top = index * self.ROW
            words = QRectF(0, top, self.width(), 18)
            font.setBold(False)
            painter.setFont(font)
            painter.setPen(QColor(t.text_muted))
            painter.drawText(
                words, Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, name
            )
            font.setBold(True)
            painter.setFont(font)
            painter.setPen(QColor(t.text))
            painter.drawText(
                words, Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter, text
            )
            track = QRectF(0, top + 21, self.width(), 6)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(t.border))
            painter.drawRoundedRect(track, 3, 3)
            track.setWidth(max(6.0, track.width() * value / longest))
            painter.setBrush(QColor(color))
            painter.drawRoundedRect(track, 3, 3)


def notice_card(
    tokens: Tokens,
    advice: DnsAdvice,
    on_compare: Callable[[], object],
    on_hide: Callable[[], object] | None = None,
) -> Card:
    """What is slow, against what, and one thing to do about it."""
    card = Card(margins=(22, 18, 22, 18))
    card.setObjectName("dnsNotice")
    words = column(
        label(advice.title, "h3"),
        label(advice.text, "muted"),
    )
    mine, public = advice.sides
    bars = RaceBars(
        tokens,
        (
            (tr("DNS em uso"), *mine, tokens.warning),
            ("Cloudflare", *public, tokens.ok),
        ),
    )
    bars.setFixedWidth(230)
    line = row(bars, spacing=32)
    line.insertLayout(0, words, 1)
    card.add(line)
    actions: list[QWidget | None] = [
        button(
            tr("Comparar os DNS"),
            icon_name="gauge",
            tokens=tokens,
            on_click=on_compare,
        )
    ]
    if on_hide is not None:
        actions.append(link(tr("Não mostrar mais"), on_hide))
    card.add(row(*actions, None))
    return card


class HowToDialog(QDialog):
    """The addresses to copy and where to paste them: for the whole house, or only here."""

    def __init__(
        self, tokens: Tokens, name: str, address: str, parent: QWidget, platform: str = sys.platform
    ) -> None:
        super().__init__(parent)
        title = tr("Trocar o DNS para o {name}").format(name=name)
        self.setWindowTitle(title)
        self.setMinimumWidth(700)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(26, 24, 26, 18)
        layout.setSpacing(14)
        layout.addWidget(label(title, "h2"))
        layout.addWidget(label(tr("É de graça, leva poucos minutos e dá para desfazer."), "muted"))
        addresses = grid(2, 10)
        kinds = (N_("Principal"), N_("Reserva"), N_("Principal, IPv6"), N_("Reserva, IPv6"))
        for index, value in enumerate(ADDRESSES.get(address, (address,))):
            box = Card(role="quiet", margins=(14, 10, 10, 10))
            copy = button("", icon_name="copy", tokens=tokens)
            copy.setText("")
            copy.setAccessibleName(tr("Copiar {address}").format(address=value))
            copy.setToolTip(tr("Copiar"))
            copy.clicked.connect(partial(self._copy, value))
            words = column(
                label(tr(kinds[index]), "small"),
                label(value, "value-small" if index < 2 else "label", wrap=False, selectable=True),
                spacing=2,
            )
            line = row(None, copy)
            line.insertLayout(0, words)
            box.add(line)
            addresses.addWidget(box, index // 2, index % 2)
        layout.addLayout(addresses)
        self.copied = label("", "small")
        layout.addWidget(self.copied)

        ways = grid(2, 28)
        steps = SYSTEM_STEPS.get(platform, SYSTEM_STEPS["linux"])
        for index, (picture, heading, texts) in enumerate(
            (
                ("router", tr("Para a casa toda, no roteador"), ROUTER_STEPS),
                ("monitor-smartphone", tr("Só neste computador"), steps),
            )
        ):
            head = label("", wrap=False)
            head.setPixmap(icons.pixmap(picture, tokens.text_muted, 18))
            items = [label(f"{n}. {tr(text)}") for n, text in enumerate(texts, start=1)]
            ways.addLayout(
                column(row(head, label(heading, "h3", wrap=False), None, spacing=8), *items, None),
                0,
                index,
            )
        layout.addLayout(ways)

        notes = Card(role="quiet", margins=(16, 12, 16, 12))
        notes.body.setSpacing(4)
        for text in (
            tr("Para desfazer, volte o DNS para automático."),
            tr(
                "Quem responde o DNS vê o nome dos sites que você abre: hoje, quem cuida do DNS "
                "em uso; depois, o {name}."
            ).format(name=name),
            tr(
                "Alguns roteadores de operadora não deixam trocar. Nesse caso, troque em cada "
                "aparelho."
            ),
            tr("Em computador do trabalho, pergunte antes: sites internos podem parar de abrir."),
        ):
            notes.add(label(f"•  {text}", "small"))
        layout.addWidget(notes)
        close = button(tr("Fechar"), "primary", on_click=self.accept)
        layout.addLayout(row(None, close))
        close.setDefault(True)
        close.setFocus()

    def showEvent(self, event: QShowEvent) -> None:  # noqa: N802 - Qt
        # Qt sizes a window as if its long texts did not wrap, and would cut them.
        layout = self.layout()
        if layout is not None:
            width = max(self.width(), self.minimumWidth())
            self.setMinimumHeight(layout.totalHeightForWidth(width))
            self.adjustSize()
        super().showEvent(event)

    def _copy(self, value: str) -> None:
        QGuiApplication.clipboard().setText(value)
        self.copied.setText(tr("{address} copiado.").format(address=value))


__all__ = ["ADDRESSES", "HowToDialog", "RaceBars", "notice_card"]
