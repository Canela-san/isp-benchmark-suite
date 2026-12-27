"""The first-run assistant (docs/plano/06-aplicativo.md, 6.3): what the app does, privacy, the
connection it detects, the plan, the first scenario and the first test."""

from __future__ import annotations

import sys

from PySide6.QtCore import Signal
from PySide6.QtGui import QResizeEvent
from PySide6.QtWidgets import (
    QCheckBox,
    QFormLayout,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from ispbench.detect import Provider
from ispbench.domain import AccessTech, Medium, Scenario, new_id
from ispbench.domain.clock import utc_now
from ispbench.domain.floorplan import MAX_NAME
from ispbench.gui import charts, icons
from ispbench.gui.context import AppContext
from ispbench.gui.theme import SCENARIO_COLORS
from ispbench.gui.widgets import Combo, SpeedBox, button, label, row
from ispbench.i18n import LANGUAGES, N_, tr
from ispbench.labels import ACCESS_LABELS
from ispbench.netinfo import NetContext
from ispbench.services import clean_room, connection_sentence, suggest_title

STEPS = (N_("Boas-vindas"), N_("Privacidade"), N_("Sua conexão"), N_("Seu plano"),
         N_("Primeiro cenário"), N_("Primeiro teste"))  # fmt: skip


class _Side(QFrame):
    def __init__(self, ctx: AppContext) -> None:
        super().__init__()
        self.setObjectName("appSidebar")
        self.field = charts.DotField(ctx.tokens, self)
        self.field.lower()

    def resizeEvent(self, event: QResizeEvent) -> None:  # noqa: N802 - Qt
        super().resizeEvent(event)
        self.field.setGeometry(0, self.height() - 260, self.width(), 260)


class Wizard(QWidget):
    finished = Signal(bool)
    """True when the person wants the first test now."""
    language_changed = Signal()

    def __init__(self, ctx: AppContext, *, start_at: int = 0) -> None:
        super().__init__()
        self.ctx = ctx
        self.context: NetContext | None = None
        self._title_edited = False
        outer = QHBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)

        side = _Side(ctx)
        side.setFixedWidth(280)
        side_layout = QVBoxLayout(side)
        side_layout.setContentsMargins(28, 32, 28, 28)
        side_layout.setSpacing(6)
        logo = QLabel()
        logo.setPixmap(icons.app_icon().pixmap(40, 40))
        brand = label("ispbench", wrap=False)
        brand.setStyleSheet("font-size: 22px; font-weight: 600; letter-spacing: -0.8px;")
        side_layout.addLayout(row(logo, brand, None, spacing=10))
        side_layout.addSpacing(28)
        self.step_labels: list[QLabel] = []
        for name in STEPS:
            item = label(tr(name), wrap=False)
            self.step_labels.append(item)
            side_layout.addWidget(item)
        side_layout.addStretch(1)
        outer.addWidget(side)

        main = QWidget()
        main.setObjectName("page")
        main_layout = QVBoxLayout(main)
        main_layout.setContentsMargins(64, 40, 56, 36)
        main_layout.setSpacing(16)
        self.counter = label("", "label")
        main_layout.addStretch(1)
        main_layout.addWidget(self.counter)
        self.stack = QStackedWidget()
        main_layout.addWidget(self.stack, 4)
        self.back = button(tr("Voltar"), "ghost", on_click=self._back)
        self.skip = button(tr("Pular"), "ghost", on_click=self._next)
        self.next = button(tr("Continuar"), "primary", on_click=self._next)
        main_layout.addLayout(row(self.back, None, self.skip, self.next))
        outer.addWidget(main, 1)

        self._waiting = False
        self._router: str | None = None
        ctx.connected.looked.connect(self._read_once)
        ctx.connected.provider_found.connect(self._provider_found)
        for build in (
            self._welcome,
            self._privacy,
            self._connection,
            self._plan,
            self._scenario,
            self._first_test,
        ):
            page = QWidget()
            layout = QVBoxLayout(page)
            layout.setContentsMargins(0, 0, 0, 0)
            layout.setSpacing(14)
            build(layout)
            layout.addStretch(1)
            page.setMaximumWidth(700)
            self.stack.addWidget(page)
        self._go(start_at)

    # --- steps ----------------------------------------------------------------------------------

    def _welcome(self, layout: QVBoxLayout) -> None:
        layout.addWidget(label(tr("Vamos conhecer a sua internet"), "h1"))
        for text in (
            tr("O ISP Bench mede a sua conexão ao longo do tempo, não só num momento."),
            tr(
                "Ele diz para que ela serve (vídeo, chamadas, jogos) e onde está o problema "
                "quando fica lenta."
            ),
            tr("E compara: operadoras, planos, cabo e Wi-Fi, um cômodo e outro."),
        ):
            layout.addWidget(label(text, "lead"))
        layout.addSpacing(10)
        language = Combo()
        language.setAccessibleName(tr("Idioma"))
        for code, name in LANGUAGES.items():
            language.addItem(name, code)
        language.setCurrentIndex(max(0, language.findData(self.ctx.config.language)))

        def changed(index: int) -> None:
            self.ctx.save_config(self.ctx.config.with_(language=str(language.itemData(index))))
            self.language_changed.emit()

        language.currentIndexChanged.connect(changed)
        layout.addLayout(row(label(tr("Idioma"), "label"), language, None))

    def _privacy(self, layout: QVBoxLayout) -> None:
        layout.addWidget(label(tr("Seus dados ficam com você"), "h2"))
        layout.addWidget(
            label(
                tr(
                    "Tudo fica guardado neste computador: os números das medições, o tipo de "
                    "conexão e o que você escrever. Nada vai para o projeto."
                ),
                "lead",
            )
        )
        layout.addWidget(
            label(
                tr(
                    "Nunca guardamos o seu IP público nem a sua localização. O nome da rede Wi-Fi "
                    "fica à parte e não sai nas exportações."
                )
            )
        )
        layout.addWidget(
            label(
                tr(
                    "O teste de velocidade usa servidores da Cloudflare, que ficam sabendo que um "
                    "teste aconteceu, como em qualquer site. Eles também dizem ao app qual é a sua "
                    "operadora."
                ),
                "muted",
            )
        )
        self.mlab = QCheckBox(tr("Usar o NDT7 do M-Lab no teste de velocidade"))
        self.mlab.setChecked(self.ctx.config.provider == "ndt7")
        layout.addWidget(self.mlab)
        layout.addWidget(
            label(
                tr(
                    "Opcional. O M-Lab é um projeto de pesquisa aberto que publica cada resultado "
                    "com o IP de quem testou. Deixe desmarcado se não quiser isso."
                ),
                "small",
            )
        )

    def _connection(self, layout: QVBoxLayout) -> None:
        layout.addWidget(label(tr("Sua conexão agora"), "h2"))
        self.connection = label(tr("Lendo a conexão deste computador…"), "lead")
        layout.addWidget(self.connection)
        self.connection_hint = label("", "muted")
        layout.addWidget(self.connection_hint)
        if sys.platform == "win32":
            layout.addWidget(
                label(
                    tr(
                        "No Windows 11, ler o sinal e a banda do Wi-Fi exige a permissão de "
                        "Localização. O app não usa a sua localização: o Windows só junta as duas "
                        "coisas. Se quiser, ative em Configurações > Privacidade > Localização."
                    ),
                    "callout",
                )
            )
        layout.addLayout(row(button(tr("Detectar de novo"), on_click=self._detect), None))

    def _plan(self, layout: QVBoxLayout) -> None:
        layout.addWidget(label(tr("Seu plano"), "h2"))
        layout.addWidget(
            label(
                tr(
                    "Com a velocidade contratada, o app mostra quanto do plano chega de verdade. "
                    "Está na fatura, no contrato ou no app da operadora. Pode pular."
                ),
                "lead",
            )
        )
        form = QFormLayout()
        form.setHorizontalSpacing(16)
        form.setVerticalSpacing(10)
        self.isp = QLineEdit()
        self.isp.setPlaceholderText(tr("Ex.: Claro, Vivo, a operadora do bairro"))
        self.isp.setAccessibleName(tr("Operadora"))
        self.isp.textChanged.connect(self._suggest)
        form.addRow(tr("Operadora"), self.isp)
        self.isp_note = label("", "small")
        self.isp_note.hide()
        form.addRow("", self.isp_note)
        self.down = SpeedBox(tr("Download do plano"))
        self.up = SpeedBox(tr("Upload do plano"))
        self.down.valueChanged.connect(self._suggest)
        form.addRow(tr("Download"), self.down)
        form.addRow(tr("Upload"), self.up)
        self.tech = Combo()
        self.tech.setAccessibleName(tr("Tecnologia"))
        self.tech.addItem(tr("Não sei"), None)
        for tech, text in ACCESS_LABELS.items():
            self.tech.addItem(tr(text), str(tech))
        form.addRow(tr("Tecnologia"), self.tech)
        layout.addLayout(form)

    def _scenario(self, layout: QVBoxLayout) -> None:
        layout.addWidget(label(tr("Seu primeiro cenário"), "h2"))
        layout.addWidget(
            label(
                tr(
                    "O cenário é a sua operadora nesta casa. Cabo, Wi-Fi e todos os cômodos ficam "
                    "nele, cada um com os seus números. Só outra casa ou outra operadora pede "
                    "outro."
                ),
                "lead",
            )
        )
        form = QFormLayout()
        form.setHorizontalSpacing(16)
        form.setVerticalSpacing(10)
        self.location = QLineEdit()
        self.location.setPlaceholderText(tr("Ex.: Casa, Trabalho, Casa da praia"))
        self.location.setAccessibleName(tr("Casa ou lugar"))
        self.location.textChanged.connect(self._suggest)
        form.addRow(tr("Lugar"), self.location)
        self.room = QLineEdit()
        self.room.setMaxLength(MAX_NAME)
        self.room.setPlaceholderText(tr("Ex.: Sala. Dá para trocar a cada teste"))
        self.room.setAccessibleName(tr("Em que cômodo o computador está"))
        form.addRow(tr("Cômodo de agora"), self.room)
        self.title = QLineEdit()
        self.title.setAccessibleName(tr("Título do cenário"))
        self.title.textEdited.connect(
            lambda text: setattr(self, "_title_edited", bool(text.strip()))
        )
        form.addRow(tr("Título"), self.title)
        self.description = QLineEdit()
        self.description.setPlaceholderText(
            tr("Opcional: roteador, computador, o que quiser lembrar")
        )
        self.description.setAccessibleName(tr("Descrição"))
        form.addRow(tr("Descrição"), self.description)
        layout.addLayout(form)

    def _first_test(self, layout: QVBoxLayout) -> None:
        layout.addWidget(label(tr("Pronto para o primeiro teste"), "h1"))
        layout.addWidget(
            label(
                tr(
                    "Leva cerca de um minuto. Durante o teste, evite usar a internet em outros "
                    "aparelhos."
                ),
                "lead",
            )
        )
        layout.addWidget(
            label(
                tr(
                    "Para saber como a sua internet se comporta de verdade, meça algumas vezes por "
                    "dia durante uma semana, em horários diferentes. A noite costuma ser o pior "
                    "horário."
                ),
                "muted",
            )
        )
        start = button(tr("Fazer o primeiro teste"))
        start.setObjectName("cta")
        start.clicked.connect(lambda: self._finish(True))
        later = button(tr("Agora não"), "ghost", on_click=lambda: self._finish(False))
        layout.addSpacing(8)
        layout.addLayout(row(start, later, None, spacing=14))

    # --- flow -----------------------------------------------------------------------------------

    def _go(self, index: int) -> None:
        t = self.ctx.tokens
        self.stack.setCurrentIndex(index)
        for position, item in enumerate(self.step_labels):
            done = position < index
            now = position == index
            color = t.accent if now else (t.sidebar_text if done else t.sidebar_muted)
            symbol = "●" if now else ("✓" if done else "○")
            item.setText(f"{symbol}   {tr(STEPS[position])}")
            item.setStyleSheet(
                f"color: {color}; font-weight: {700 if now else 500}; padding: 6px 0;"
            )
        self.counter.setText(tr("Passo {n} de {total}").format(n=index + 1, total=len(STEPS)))
        self.back.setVisible(index > 0)
        last = index == self.stack.count() - 1
        self.next.setVisible(not last)
        self.skip.setVisible(index == 3)
        if index == 2 and self.context is None:
            self._detect()
        if index == 4:
            self._suggest()
        current = self.stack.currentWidget()
        if current is not None:
            current.setFocus()
        self.setAccessibleDescription(
            tr("Passo {n} de {total}: {name}").format(
                n=index + 1, total=len(STEPS), name=tr(STEPS[index])
            )
        )

    def _next(self) -> None:
        index = self.stack.currentIndex()
        if index == 1:
            provider = "ndt7" if self.mlab.isChecked() else "cloudflare"
            self.ctx.save_config(
                self.ctx.config.with_(provider=provider, ndt7_consent=self.mlab.isChecked())
            )
        self._go(min(self.stack.count() - 1, index + 1))

    def _back(self) -> None:
        self._go(max(0, self.stack.currentIndex() - 1))

    def _detect(self) -> None:
        self.connection.setText(tr("Lendo a conexão deste computador…"))
        self.connection_hint.setText("")
        self._waiting = True
        self.ctx.connected.look()

    def _read_once(self) -> None:
        """The answer of the button, even when it is the same as before."""
        if self._waiting:
            self._waiting = False
            self._detected()

    def _detected(self) -> None:
        now = self.ctx.connected.now
        if now is None:
            return
        self.context = now[0] if now else None
        if not now:
            self.connection.setText(tr("Não encontrei uma conexão de rede ativa."))
            return
        self.connection.setText("\n".join(connection_sentence(c) for c in now))
        hints = []
        if any(c.vpn for c in now):
            hints.append(tr("Há uma VPN ativa: as medições vão incluir a VPN."))
        hints += [c.wifi.problem for c in now if c.wifi is not None and c.wifi.problem]
        if len(now) > 1:
            hints.append(
                tr(
                    "Com as duas ligadas, cada teste mede por uma e depois pela outra, e mostra a "
                    "diferença."
                )
            )
        elif now[0].iface_kind is Medium.WIFI:
            hints.append(
                tr(
                    "Dica: ligue também o cabo. O app mede pelos dois e mostra quanto o Wi-Fi tira "
                    "da velocidade."
                )
            )
        self.connection_hint.setText(" ".join(hints))
        self.ctx.connected.ask_provider(ask_internet=self.ctx.may_ask_isp)

    def _provider_found(self, found: object) -> None:
        if not isinstance(found, Provider):
            return
        self._router = found.router
        if found.isp and not self.isp.text().strip():
            self.isp.setText(found.isp)
            self.isp_note.setText(tr("Descobri pela sua conexão. Corrija se não for."))
            self.isp_note.show()

    def _suggest(self, *_: object) -> None:
        if self._title_edited or not hasattr(self, "title"):
            return
        self.title.setText(
            suggest_title(
                isp=self.isp.text(),
                plan_down_mbps=self.down.value() or None,
                medium=Medium.ANY,
                location=self.location.text(),
            )
        )

    def _finish(self, test_now: bool) -> None:
        ctx = self.ctx
        self._suggest()
        tech = self.tech.currentData()
        now = utc_now()
        scenario = Scenario(
            id=new_id(),
            title=self.title.text().strip() or tr("Minha internet"),
            description=self.description.text().strip(),
            isp_name=self.isp.text().strip() or None,
            access_tech=AccessTech(tech) if tech else None,
            plan_down_mbps=self.down.value() or None,
            plan_up_mbps=self.up.value() or None,
            medium=Medium.ANY,
            router_label=self._router,
            location_label=self.location.text().strip() or None,
            color=SCENARIO_COLORS[0],
            created_at=now,
            updated_at=now,
        )
        ctx.db.scenarios.add(scenario)
        room = clean_room(self.room.text())
        if room is not None:
            ctx.go_to_room(scenario, room)
        ctx.save_config(ctx.config.with_(onboarded=True, active_scenario=scenario.id))
        ctx.data_changed.emit()
        self.finished.emit(test_now)

    @property
    def step(self) -> int:
        return self.stack.currentIndex()


__all__ = ["Wizard"]
