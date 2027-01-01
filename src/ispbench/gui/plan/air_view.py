"""Wi-Fi da casa: the channels around, whether another one is worth it and how to change; and, on a
walk, which device of the home the computer is on and how long it stops between one and the next."""

from __future__ import annotations

from collections.abc import Sequence
from functools import partial
from typing import Any

from PySide6.QtCore import QPointF, QRectF, QSize, Qt, QUrl
from PySide6.QtGui import QCloseEvent, QColor, QDesktopServices, QPainter, QPaintEvent, QPen
from PySide6.QtWidgets import QDialog, QLabel, QScrollArea, QSizePolicy, QVBoxLayout, QWidget

from ispbench import textfmt
from ispbench.gui.context import AppContext
from ispbench.gui.measure import MeasureProcess
from ispbench.gui.theme import Tokens
from ispbench.gui.widgets import (
    Card,
    button,
    clear_layout,
    column,
    hline,
    label,
    link,
    row,
    tabular,
    within_screen,
)
from ispbench.i18n import N_, tr, trn

WIDTH = 760
LOUDEST, FAINTEST = -35.0, -95.0
STEPS = (
    N_("Abra a página do roteador no navegador e entre com a senha dele. Ela costuma estar na "
       "etiqueta."),
    N_("Procure por Wi-Fi ou Wireless e escolha a banda de {band} GHz."),
    N_("Em Canal, troque Automático (ou o número atual) por {channel}."),
    N_("Salve. O Wi-Fi cai por alguns segundos e volta sozinho."),
)  # fmt: skip
RANGES = {
    2.4: (1, 13), 5.0: (36, 165), 6.0: (1, 233),
}  # fmt: skip


def band_name(band: float) -> str:
    return f"{textfmt.number(band, 1 if band == 2.4 else 0)} GHz"


class ChannelChart(QWidget):
    """Each network around as an arch over the channels it takes: tall is loud. The place of the
    network of the home is painted, and the one worth going to has a dashed outline."""

    def __init__(self, tokens: Tokens, band: dict[str, Any]) -> None:
        super().__init__()
        self.tokens, self.band = tokens, band
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        parts = [
            tr("Canal {channel}: {networks}, a mais forte com {signal} dBm").format(
                channel=b["channel"], signal=textfmt.number(b["strongest_dbm"], 0),
                networks=trn("{n} rede", "{n} redes", b["networks"]).format(n=b["networks"]),
            ) for b in band["busy"]
        ]  # fmt: skip
        self.setAccessibleName(tr("Canais em {band}").format(band=band_name(band["band"])))
        self.setAccessibleDescription(". ".join(parts))
        self.setToolTip("\n".join(parts))

    def sizeHint(self) -> QSize:  # noqa: N802 - Qt
        return QSize(480, 190)

    minimumSizeHint = sizeHint  # noqa: N815 - Qt

    def _x(self, channel: float) -> float:
        first, last = RANGES[self.band["band"]]
        if self.band["band"] == 5.0:  # nothing between 64 and 100, nor between 144 and 149
            channel = channel - (32 if channel >= 100 else 0) - (1 if channel >= 149 else 0)
            last = 165 - 33
        edge = 2.4 if self.band["band"] == 2.4 else 3.0
        return 6 + (self.width() - 12) * (channel - first + edge) / (last - first + 2 * edge)

    def _y(self, signal: float) -> float:
        share = (max(FAINTEST, min(LOUDEST, signal)) - FAINTEST) / (LOUDEST - FAINTEST)
        return 20 + (self.height() - 48) * (1 - share)

    def paintEvent(self, event: QPaintEvent) -> None:  # noqa: N802 - Qt
        del event
        t, band = self.tokens, self.band
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        floor = self.height() - 28
        spread = 2.0
        font = self.font()
        font.setPixelSize(12)
        painter.setFont(font)
        for option, color, dashed in ((band.get("now"), t.accent, False),
                                      (band.get("best"), t.ok, True)):  # fmt: skip
            if option:
                self._place(painter, option, QColor(color), spread, floor, dashed=dashed)
        for busy in band["busy"]:
            a, b = self._x(busy["channel"] - spread), self._x(busy["channel"] + spread)
            top = self._y(busy["strongest_dbm"])
            ink = QColor(t.text_muted)
            soft = QColor(ink)
            soft.setAlphaF(0.16)
            painter.setBrush(soft)
            painter.setPen(QPen(ink, 1.6))
            box = QRectF(a, top, b - a, 2 * (floor - top))
            painter.setClipRect(QRectF(0, 0, self.width(), floor))
            painter.drawEllipse(box)
            painter.setClipping(False)
            painter.setPen(QColor(t.text))
            painter.drawText(QRectF(a - 20, top - 17, b - a + 40, 16),
                             Qt.AlignmentFlag.AlignCenter, str(busy["networks"]))  # fmt: skip
        painter.setPen(QPen(QColor(t.border), 1.5))
        painter.drawLine(QPointF(8, floor), QPointF(self.width() - 8, floor))
        painter.setPen(QColor(t.text_muted))
        right = -1.0
        for channel in self._marks():
            x = self._x(channel)
            if x - 14 > right:
                painter.drawText(QRectF(x - 20, floor + 5, 40, 18), Qt.AlignmentFlag.AlignCenter,
                                 str(channel))  # fmt: skip
                right = x + 14

    def _marks(self) -> Sequence[int]:
        return {
            2.4: range(1, 14), 5.0: (36, 44, 52, 60, 100, 108, 116, 124, 132, 140, 149, 157, 165),
            6.0: range(1, 234, 16),
        }[self.band["band"]]  # fmt: skip

    def _place(self, painter: QPainter, option: dict[str, Any], color: QColor, spread: float,
               floor: float, *, dashed: bool) -> None:  # fmt: skip
        ends = [int(c) for c in str(option["channels"]).split(" a ")]
        around = spread if self.band["band"] == 2.4 else 2.0
        a, b = self._x(ends[0] - around), self._x(ends[-1] + around)
        soft = QColor(color)
        soft.setAlphaF(0.12 if dashed else 0.3)
        painter.setBrush(soft)
        pen = QPen(color, 2)
        if dashed:
            pen.setDashPattern([4, 3])
        painter.setPen(pen if dashed else Qt.PenStyle.NoPen)
        painter.drawRoundedRect(QRectF(a, 8, b - a, floor - 8), 8, 8)


class AirDialog(QDialog):
    """Asked and answered on the spot. Nothing of it is kept."""

    def __init__(self, ctx: AppContext, parent: QWidget) -> None:
        super().__init__(parent)
        self.ctx = ctx
        self.gateway: str | None = None
        self.setWindowTitle(tr("Wi-Fi da casa"))
        self.scan = MeasureProcess()
        self.scan.progress.connect(self._heard)
        self.scan.ended.connect(self._scanned)
        self.walk = MeasureProcess()
        self.walk.progress.connect(self._walked)
        self.walk.ended.connect(self._stopped)
        self.passages: list[dict[str, Any]] = []
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        area = QScrollArea()
        area.setObjectName("plainScroll")
        area.setWidgetResizable(True)
        area.setFrameShape(QScrollArea.Shape.NoFrame)
        holder = QWidget()
        self.body = QVBoxLayout(holder)
        self.body.setContentsMargins(28, 24, 28, 22)
        self.body.setSpacing(16)
        area.setWidget(holder)
        outer.addWidget(area)
        self.again = button(tr("Procurar de novo"), icon_name="refresh-cw", tokens=ctx.tokens,
                            on_click=self.look)  # fmt: skip
        top = row(column(
            label(tr("Wi-Fi da casa"), "h2"),
            label(tr("As redes em volta dividem o ar com a sua. Num canal mais livre, o Wi-Fi "
                     "espera menos."), "muted"), spacing=4,
        ), self.again)  # fmt: skip
        top.setStretch(0, 1)
        self.body.addLayout(top)
        self.said = label("", "muted")
        self.body.addWidget(self.said)
        self.bands = QVBoxLayout()
        self.bands.setSpacing(14)
        self.body.addLayout(self.bands)
        self.legend = label(
            tr("Cada arco é um canal com redes de outras casas: quanto mais alto, mais forte ela "
               "chega aqui, e o número diz quantas são. Em amarelo, onde a sua está; em verde, "
               "para onde vale ir."), "small",
        )  # fmt: skip
        self.legend.hide()
        self.body.addWidget(self.legend)
        self.body.addWidget(self._walk_card())
        self.body.addWidget(label(
            tr("Os nomes das redes dos vizinhos não aparecem e não são guardados: só quantas são "
               "e com que força chegam."), "small",
        ))  # fmt: skip
        self.body.addStretch(1)
        within_screen(self, WIDTH, 780)
        self.look()

    def _walk_card(self) -> Card:
        card = Card()
        self.walk_button = button(tr("Começar a andar"), "primary", icon_name="footprints",
                                  tokens=self.ctx.tokens, on_click=self._toggle_walk)  # fmt: skip
        words = column(
            label(tr("Mais de um aparelho em casa?"), "h3"),
            label(tr("Com um repetidor ou um mesh, o computador troca de aparelho enquanto você "
                     "anda. Comece aqui, ande pela casa toda e veja quanto a conexão para em cada "
                     "troca."), "muted"), spacing=4,
        )  # fmt: skip
        top = row(words, self.walk_button, spacing=16)
        top.setStretch(0, 1)
        card.add(top)
        self.now = tabular(label("", "strong"))
        self.now.hide()
        card.add(self.now)
        self.changes = QVBoxLayout()
        self.changes.setSpacing(6)
        card.add(self.changes)
        return card

    # --- channels -------------------------------------------------------------------------------

    def _arguments(self, name: str) -> list[str]:
        return ["tool", name, "--json", *(["--simulate"] if self.ctx.simulate else [])]

    def look(self) -> None:
        if self.scan.running:
            return
        self.again.setEnabled(False)
        self._say(tr("Ouvindo todos os canais… leva uns 10 segundos."))
        self.scan.start(self._arguments("channels"))

    def _say(self, text: str) -> None:
        self.said.setText(text)
        self.said.setVisible(bool(text))

    def _heard(self, event: dict[str, Any]) -> None:
        if event.get("event") != "done":
            return
        self.gateway = event.get("gateway")
        self._say("")
        clear_layout(self.bands)
        self.legend.setVisible(bool(event["bands"]))
        for band in event["bands"]:
            self.bands.addWidget(self._band_card(band, here=band["band"] == event["connected"]))

    def _scanned(self, code: int, errors: str) -> None:
        self.again.setEnabled(True)
        if code not in (0, 1) or (code and errors):
            text = errors.splitlines()[-1].removeprefix("Erro: ") if errors else ""
            self._say(textfmt.sentence(text) if text else tr("Não deu para ouvir as redes."))

    def _band_card(self, band: dict[str, Any], *, here: bool) -> Card:
        card = Card()
        name = band_name(band["band"])
        count = trn("{n} rede de outras casas", "{n} redes de outras casas", band["networks"])
        title = row(label(name, "h3", wrap=False),
                    label(tr("em uso agora"), "small", wrap=False) if here else None, None,
                    label(count.format(n=band["networks"]), "muted", wrap=False))  # fmt: skip
        card.add(title)
        card.add(ChannelChart(self.ctx.tokens, band))
        now, best = band.get("now"), band.get("best")
        if now is None:
            card.add(label(tr("Nenhuma rede da sua casa apareceu nesta banda."), "muted"))
            return card
        if best is None:
            card.add(label(tr("A sua rede está no canal {channel}, e ele está bom: trocar não "
                              "mudaria muito.").format(channel=band["channel"])))  # fmt: skip
            return card
        shared = trn("divide o ar com {n} rede", "divide o ar com {n} redes", now["networks"])
        free = (
            tr("está livre") if not best["networks"]
            else trn("tem só {n}, mais fraca", "tem {n}, mais fracas",
                     best["networks"]).format(n=best["networks"])
        )  # fmt: skip
        card.add(label(tr("Vale trocar o canal {channel} pelo {better}: hoje a sua rede {shared}, "
                          "e lá {free}.").format(channel=band["channel"], better=best["channel"],
                                                 shared=shared.format(n=now["networks"]),
                                                 free=free), "strong"))  # fmt: skip
        if best["channel"] in range(52, 145):
            card.add(label(tr("Este canal é dividido com radares: se o roteador ouvir um, ele muda "
                              "sozinho e o Wi-Fi cai por um instante."), "small"))  # fmt: skip
        steps = QWidget()
        lines = QVBoxLayout(steps)
        lines.setContentsMargins(0, 4, 0, 0)
        lines.setSpacing(6)
        for number, step in enumerate(STEPS, start=1):
            text = tr(step).format(band=name.removesuffix(" GHz"), channel=best["channel"])
            lines.addWidget(label(f"{number}. {text}", "muted"))
        if self.gateway:
            page = link(tr("Abrir a página do roteador ({address})").format(address=self.gateway),
                        partial(self._open_router, self.gateway))  # fmt: skip
            lines.addLayout(row(page, None))
        steps.hide()
        how = link(tr("Como trocar"), lambda: steps.setVisible(steps.isHidden()))
        card.add(row(how, None))
        card.add(steps)
        return card

    @staticmethod
    def _open_router(address: str) -> None:
        host = f"[{address}]" if ":" in address else address
        QDesktopServices.openUrl(QUrl(f"http://{host}/"))

    # --- the walk -------------------------------------------------------------------------------

    def _toggle_walk(self) -> None:
        if self.walk.running:
            self.walk.stop()
            return
        self.passages = []
        clear_layout(self.changes)
        self.now.setText(tr("Começando…"))
        self.now.show()
        self.walk_button.setText(" " + tr("Parar"))
        self.walk.start(self._arguments("mesh"))

    def _walked(self, event: dict[str, Any]) -> None:
        if event.get("event") == "row" and event.get("node"):
            signal = event.get("signal")
            text = tr("No aparelho {n}").format(n=event["node"])
            if signal is not None:
                text += f" · {textfmt.number(signal, 0)} dBm"
            if event.get("ms") is None:
                text += " · " + tr("sem resposta agora")
            self.now.setText(text)
            if event.get("stuck") and not self.findChild(QLabel, "stuck"):
                stuck = label(tr("O computador está preso a um aparelho distante, e há outro bem "
                                 "mais forte perto. Desligar e ligar o Wi-Fi dele resolve na hora; "
                                 "baixar a potência do aparelho distante evita que se repita."),
                              "strong")  # fmt: skip
                stuck.setObjectName("stuck")
                self.changes.addWidget(stuck)
        elif event.get("event") == "roam":
            self.passages.append(event)
            text = tr("Do aparelho {a} para o {b}").format(a=event["before"], b=event["after"])
            self.changes.addWidget(hline())
            self.changes.addLayout(row(
                label(text), None,
                tabular(label(tr("parou {time}").format(time=textfmt.ms(event["stopped_ms"])),
                              "strong", wrap=False)),
            ))  # fmt: skip

    def _stopped(self, code: int, errors: str) -> None:
        self.walk_button.setText(" " + tr("Começar a andar"))
        if code > 1 and errors:
            self.now.setText(textfmt.sentence(errors.splitlines()[-1].removeprefix("Erro: ")))
            return
        if self.passages:
            worst = max(p["stopped_ms"] for p in self.passages)
            count = trn("{n} troca", "{n} trocas", len(self.passages)).format(n=len(self.passages))
            fine = worst < 300
            text = tr("{count}. A mais longa parou {time}: uma chamada {how}.").format(
                count=count, time=textfmt.ms(worst),
                how=tr("mal percebe") if fine else tr("trava ou cai"),
            )  # fmt: skip
        else:
            text = tr("O computador ficou no mesmo aparelho o tempo todo.")
        self.now.setText(text)

    def closeEvent(self, event: QCloseEvent) -> None:  # noqa: N802 - Qt
        self.shut_down()
        super().closeEvent(event)

    def done(self, result: int) -> None:
        self.shut_down()
        super().done(result)

    def shut_down(self) -> None:
        for process in (self.scan, self.walk):
            process.stop()


__all__ = ["AirDialog", "ChannelChart", "band_name"]
