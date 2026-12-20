"""The first-run assistant (docs/plano/06-aplicativo.md, 6.3): what the app does, privacy, the
connection it detects, the plan, the first scenario and the first test."""

from __future__ import annotations

import sys
import threading

from PySide6.QtCore import QObject, Signal
from PySide6.QtGui import QResizeEvent
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDoubleSpinBox,
    QFormLayout,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from ispbench.domain import AccessTech, Medium, Scenario, new_id
from ispbench.domain.clock import utc_now
from ispbench.gui import charts, icons
from ispbench.gui.context import AppContext
from ispbench.gui.theme import SCENARIO_COLORS
from ispbench.gui.widgets import button, label, row
from ispbench.i18n import LANGUAGES, N_, tr
from ispbench.labels import ACCESS_LABELS
from ispbench.netinfo import NetContext
from ispbench.services import connection_sentence, suggest_title

STEPS = (N_("Boas-vindas"), N_("Privacidade"), N_("Sua conexão"), N_("Seu plano"),
         N_("Primeiro cenário"), N_("Primeiro teste"))  # fmt: skip


class _Detector(QObject):
    found = Signal(object)

    def run(self) -> None:
        from ispbench import netinfo

        def work() -> None:
            try:
                context: NetContext | None = netinfo.collect()
            except Exception:  # the assistant goes on without it
                context = None
            self.found.emit(context)

        threading.Thread(target=work, daemon=True).start()


class _Side(QFrame):
    def __init__(self, ctx: AppContext) -> None:
        super().__init__()
        self.setObjectName("sidebar")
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

        self._detector = _Detector()
        self._detector.found.connect(self._detected)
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
        language = QComboBox()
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
                    "teste aconteceu, como em qualquer site."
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
        self.down = QDoubleSpinBox()
        self.up = QDoubleSpinBox()
        for box, name in ((self.down, tr("Download do plano")), (self.up, tr("Upload do plano"))):
            box.setRange(0, 100_000)
            box.setDecimals(0)
            box.setSingleStep(50)
            box.setSuffix(" Mbps")
            box.setSpecialValueText(tr("não sei"))
            box.setAccessibleName(name)
            box.setMinimumWidth(140)
        self.down.valueChanged.connect(self._suggest)
        form.addRow(tr("Download"), self.down)
        form.addRow(tr("Upload"), self.up)
        self.tech = QComboBox()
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
                    "O cenário diz o que está sendo medido. Depois você cria outros para comparar, "
                    "como o mesmo plano por cabo ou em outro cômodo."
                ),
                "lead",
            )
        )
        form = QFormLayout()
        form.setHorizontalSpacing(16)
        form.setVerticalSpacing(10)
        self.location = QLineEdit()
        self.location.setPlaceholderText(tr("Ex.: Sala, Escritório"))
        self.location.setAccessibleName(tr("Cômodo ou local"))
        self.location.textChanged.connect(self._suggest)
        form.addRow(tr("Cômodo"), self.location)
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
        self._detector.run()

    def _detected(self, context: object) -> None:
        if not isinstance(context, NetContext):
            self.connection.setText(tr("Não consegui ler a conexão; tudo bem, dá para seguir."))
            return
        self.context = context
        self.connection.setText(connection_sentence(context))
        hints = []
        if context.vpn:
            hints.append(tr("Há uma VPN ativa: as medições vão incluir a VPN."))
        if context.wifi is not None and context.wifi.problem:
            hints.append(context.wifi.problem)
        if context.iface_kind is Medium.WIFI:
            hints.append(
                tr("Dica: um cenário por cabo ao lado mostra quanto o Wi-Fi tira da velocidade.")
            )
        self.connection_hint.setText(" ".join(hints))
        self._suggest()

    def _medium(self) -> Medium:
        if self.context is not None and self.context.iface_kind is not None:
            return self.context.iface_kind
        return Medium.OTHER

    def _suggest(self, *_: object) -> None:
        if self._title_edited or not hasattr(self, "title"):
            return
        wifi = self.context.wifi if self.context else None
        self.title.setText(
            suggest_title(
                isp=self.isp.text(),
                plan_down_mbps=self.down.value() or None,
                medium=self._medium(),
                standard=wifi.standard if wifi else None,
                band_ghz=wifi.band_ghz if wifi else None,
                location=self.location.text(),
            )
        )

    def _finish(self, test_now: bool) -> None:
        ctx = self.ctx
        self._suggest()
        wifi = self.context.wifi if self.context else None
        medium = self._medium()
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
            medium=medium,
            wifi_standard=wifi.standard if wifi and medium is Medium.WIFI else None,
            wifi_band_ghz=wifi.band_ghz if wifi and medium is Medium.WIFI else None,
            location_label=self.location.text().strip() or None,
            color=SCENARIO_COLORS[0],
            created_at=now,
            updated_at=now,
        )
        ctx.db.scenarios.add(scenario)
        ctx.save_config(ctx.config.with_(onboarded=True, active_scenario=scenario.id))
        ctx.data_changed.emit()
        self.finished.emit(test_now)

    @property
    def step(self) -> int:
        return self.stack.currentIndex()


__all__ = ["Wizard"]
