"""Configurações: language, theme, the speed test, privacy, backup and import, and "Sobre"."""

from __future__ import annotations

import json
import platform
import shutil
from collections.abc import Sequence
from dataclasses import replace
from functools import partial
from html import escape
from pathlib import Path

from PySide6.QtCore import QPoint, QStandardPaths, Qt, QTimer, Signal
from PySide6.QtGui import QGuiApplication
from PySide6.QtWidgets import (
    QAbstractButton,
    QButtonGroup,
    QCheckBox,
    QComboBox,
    QFileDialog,
    QLabel,
    QLayout,
    QLineEdit,
    QRadioButton,
    QWidget,
)

from ispbench import METHOD_VERSION, __version__, paths, textfmt, updates
from ispbench.analysis.diagnosis import VERSION as DIAGNOSIS_VERSION
from ispbench.campaigns import service
from ispbench.config import Config
from ispbench.doctor import Level, Report, run_checks
from ispbench.environment import computer_name
from ispbench.explore.filters import plain
from ispbench.gui import desktop, dialogs, icons, tray, trouble
from ispbench.gui.context import AppContext
from ispbench.gui.pages.backup import Backups
from ispbench.gui.pages.phone_card import PhoneCard
from ispbench.gui.widgets import (
    CARD_MARGINS,
    Card,
    Combo,
    Flow,
    Page,
    PathLabel,
    button,
    column,
    header,
    hline,
    label,
    link,
    row,
)
from ispbench.i18n import LANGUAGES, N_, tr, trn
from ispbench.runner import live
from ispbench.services import chosen_services
from ispbench.storage import archive
from ispbench.targets import DEFAULT_SERVICES, MOST_SERVICES, parse_service

THEMES = (
    ("system", N_("Igual ao sistema")),
    ("light", N_("Claro")),
    ("dark", N_("Escuro")),
    ("black", N_("Preto, para telas OLED")),
    ("contrast_light", N_("Alto contraste claro")),
    ("contrast_dark", N_("Alto contraste escuro")),
)
SIZE_TEXT = (
    (90, N_("Pequeno: cabe mais na tela")),
    (100, N_("Normal")),
    (115, N_("Grande")),
    (130, N_("Maior")),
    (150, N_("O maior")),
)
PROVIDERS = (
    ("cloudflare", N_("Cloudflare (padrão)"), N_("Servidores no Brasil; não publica o seu IP.")),
    (
        "ndt7",
        N_("NDT7 do M-Lab"),
        N_("Pesquisa aberta: o M-Lab publica cada resultado junto com o seu IP."),
    ),
    (
        "none",
        N_("Sem teste de velocidade"),
        N_("Mede só latência, perda e DNS; gasta poucos dados."),
    ),
)
SECTIONS = (
    ("general", N_("Geral"), N_("idioma tema tamanho letra escuro contraste relógio pasta")),
    ("phone", N_("Avisos no celular"), N_("notificação ntfy queda telefone")),
    ("computer", N_("Este computador"), N_("nome placa rede")),
    ("measurement", N_("Teste de velocidade"), N_("teste velocidade servidor serviços sites")),
    ("campaigns", N_("Medições automáticas"), N_("campanha aviso limite bateria horário")),
    ("plan", N_("Planta e mapa"), N_("mapa mouse grade ímã atalhos")),
    ("privacy", N_("Privacidade"), N_("apagar dados exportar rota")),
    ("backup", N_("Backup"), N_("cópia segurança restaurar pendrive nuvem voltar")),
    ("sharing", N_("Compartilhar e importar"), N_("exportar arquivo outro computador")),
    ("example", N_("Dados de exemplo"), N_("demonstração")),
    ("about", N_("Sobre"), N_("versão licença diagnóstico problema")),
)
"""The parts, in order: a key, the name and more words to find each by."""
MONTHLY_GB = (0.0, 5.0, 10.0, 20.0, 50.0, 100.0, 200.0, 500.0)
NOTIFY_TEXT = (
    ("problems", N_("Só quedas, falhas e o fim da campanha")),
    ("all", N_("Todas as medições")),
    ("none", N_("Nunca")),
)
WHEEL_TEXT = (
    ("auto", N_("Automático")),
    ("zoom", N_("Aproxima e afasta")),
    ("pan", N_("Move o desenho")),
)
SYMBOLS = {Level.OK: "✓", Level.INFO: "·", Level.WARNING: "!", Level.ERROR: "✗"}
LICENSES = (
    ("Instrument Sans", "SIL Open Font License 1.1"),
    (N_("Ícones Lucide"), "ISC"),
    ("Qt / PySide6", "LGPL 3"),
    ("Python", "PSF"),
)


def _all_words(card: QWidget) -> str:
    """Everything a card says, the choices of its lists included."""
    parts: list[str] = [w.text() for w in card.findChildren(QLabel)]
    parts += [w.text() for w in card.findChildren(QAbstractButton)]
    for combo in card.findChildren(QComboBox):
        parts += [combo.accessibleName(), *(combo.itemText(i) for i in range(combo.count()))]
    return " ".join(parts)


def _wrong_service(lines: list[str]) -> str:
    """The first line that is not an address of a site."""
    for line in lines:
        try:
            parse_service(line)
        except ValueError:
            return tr("Não achei o endereço de um site em “{line}”.").format(line=line)
    if len(lines) > MOST_SERVICES:
        return tr("São {n} no máximo.").format(n=MOST_SERVICES)
    return "" if lines else tr("Escreva pelo menos um, ou desligue a medição dos serviços.")


class SettingsPage(Page):
    language_changed = Signal()
    theme_changed = Signal()
    tray_changed = Signal()
    size_changed = Signal()
    """The app has to open again."""
    see_example = Signal()
    look_for_updates = Signal()
    """Now, because the person clicked."""

    def __init__(self, ctx: AppContext) -> None:
        super().__init__()
        self.ctx = ctx
        self.looked_for = ""
        self.backups = Backups(ctx, self)
        self.phone = PhoneCard(self)
        for part in (self.backups, self.phone):
            part.changed.connect(self._part_changed)

    def shut_down(self) -> None:
        self.backups.shut_down()

    def _part_changed(self) -> None:
        if self.isVisible():
            at = self.verticalScrollBar().value()
            self.refresh()
            QTimer.singleShot(0, lambda: self.verticalScrollBar().setValue(at))

    def take_config(self, settings: Config) -> None:
        """The choices of a backup, or the ones there were before it."""
        old = self.ctx.config
        self.ctx.save_config(settings)
        if settings.language != old.language:
            self.language_changed.emit()
        elif settings.theme != old.theme:
            self.theme_changed.emit()
        self.ctx.data_changed.emit()

    def refresh(self) -> None:
        self.clear()
        self.add(header(tr("Configurações")))
        self.search = QLineEdit(self.looked_for)
        self.search.setPlaceholderText(tr("Procurar nas configurações"))
        self.search.setAccessibleName(tr("Procurar nas configurações"))
        self.search.setClearButtonEnabled(True)
        self.search.addAction(icons.icon("search", self.ctx.tokens.text_muted, 16),
                              QLineEdit.ActionPosition.LeadingPosition)  # fmt: skip
        self.search.textChanged.connect(self.look_for)
        self.add(self.search)
        index = QWidget()
        flow = Flow(4)
        index.setLayout(flow)
        self.index = index
        self.add(index)
        build = {
            "general": self._general, "phone": self.phone.card, "computer": self._computer,
            "measurement": self._measurement, "campaigns": self._campaigns, "plan": self._plan,
            "privacy": self._privacy, "backup": self.backups.card, "sharing": self._sharing,
            "example": self._example, "about": self._about,
        }  # fmt: skip
        self.sections: dict[str, Card] = {}
        for key, name, _ in SECTIONS:
            if key == "example" and self.ctx.example:
                continue
            card = self.sections[key] = build[key]()
            flow.addWidget(link(tr(name), partial(self.show_section, key)))
            self.add(card)
        self.nothing = label(tr("Nada com estas palavras."), "muted")
        self.add(self.nothing)
        self.body.addStretch(1)
        self.look_for(self.looked_for)

    def look_for(self, text: str) -> None:
        """Only the parts that have every word typed."""
        self.looked_for = text
        words = plain(text).split()
        for key, name, more in SECTIONS:
            card = self.sections.get(key)
            if card is not None:
                has = f"{tr(name)} {tr(more)} {_all_words(card)}" if words else ""
                everything = plain(has)
                card.setVisible(all(w in everything for w in words))
        self.index.setVisible(not words)
        self.nothing.setVisible(all(c.isHidden() for c in self.sections.values()))

    def show_section(self, key: str) -> None:
        """Scroll to a part, for who asked for it here or in another screen."""
        if self.looked_for:
            self.search.clear()
        card = self.sections.get(key)
        if card is None:
            return

        def go() -> None:
            self.verticalScrollBar().setValue(card.mapTo(self.content, QPoint(0, 0)).y() - 24)

        QTimer.singleShot(0, card, go)

    # --- sections -------------------------------------------------------------------------------

    def _section(self, title: str, subtitle: str = "") -> Card:
        card = Card(margins=(22, 18, 22, 18))
        card.add(label(title, "h3"))
        if subtitle:
            card.add(label(subtitle, "muted"))
        return card

    def _general(self) -> Card:
        ctx = self.ctx
        card = self._section(tr("Geral"))
        language = Combo()
        language.setAccessibleName(tr("Idioma"))
        for code, name in LANGUAGES.items():
            language.addItem(name, code)
        language.setCurrentIndex(max(0, language.findData(ctx.config.language)))

        def set_language(index: int) -> None:
            ctx.save_config(ctx.config.with_(language=str(language.itemData(index))))
            self.language_changed.emit()

        language.currentIndexChanged.connect(set_language)
        theme = Combo()
        theme.setAccessibleName(tr("Tema"))
        for code, name in THEMES:
            theme.addItem(tr(name), code)
        theme.setCurrentIndex(max(0, theme.findData(ctx.config.theme)))

        def set_theme(index: int) -> None:
            ctx.save_config(ctx.config.with_(theme=str(theme.itemData(index))))
            self.theme_changed.emit()

        theme.currentIndexChanged.connect(set_theme)
        size = Combo()
        size.setAccessibleName(tr("Tamanho"))
        for percent, name in SIZE_TEXT:
            size.addItem(tr(name), percent)
        size.setCurrentIndex(max(0, size.findData(ctx.config.size)))
        size.activated.connect(lambda _: self._set_size(size))
        names = [label(tr(x), wrap=False) for x in ("Idioma", "Tema", "Tamanho")]
        width = max(n.sizeHint().width() for n in names) + 12
        for caption, combo in zip(names, (language, theme, size), strict=True):
            caption.setFixedWidth(width)
            caption.setBuddy(combo)
            card.add(row(caption, combo, None))
        near = QCheckBox(tr("Ícone perto do relógio"))
        near.setChecked(ctx.config.tray)
        near.setEnabled(tray.available() or ctx.config.tray)
        near.toggled.connect(self._use_tray)
        card.add(column(near, label(
            tr("Fechar a janela deixa o app ali, com atalhos para testar e pausar. Para sair de "
               "vez, use Sair no ícone.") if near.isEnabled()
            else tr("A sua área de trabalho não mostra esses ícones."), "small",
        ), spacing=2))  # fmt: skip
        folder = paths.data_dir()
        where = column(
            label(tr("Pasta dos dados"), "label"),
            PathLabel(str(folder)),
            spacing=2,
        )
        card.add(
            row(
                where,
                None,
                button(
                    tr("Abrir pasta"),
                    on_click=lambda: desktop.open_path(folder),
                ),
            )
        )
        return card

    def _use_tray(self, on: bool) -> None:
        self.ctx.save_config(self.ctx.config.with_(tray=on))
        self.tray_changed.emit()

    def _set_size(self, combo: Combo) -> None:
        """Qt decides how big things are when it starts, so the app opens again."""
        wanted = int(combo.currentData())
        if wanted == self.ctx.config.size:
            return
        if self.busy() or self.ctx.example or not dialogs.confirm(
            self, tr("Abrir o app de novo?"),
            tr("O novo tamanho vale para tudo, dos textos à planta, e aparece quando o app abrir."),
            tr("Abrir de novo"),
        ):  # fmt: skip
            combo.setCurrentIndex(max(0, combo.findData(self.ctx.config.size)))
            return
        self.ctx.save_config(self.ctx.config.with_(size=wanted))
        self.size_changed.emit()

    def _computer(self) -> Card:
        ctx = self.ctx
        card = self._section(
            tr("Este computador"),
            tr(
                "Cada medição guarda em que computador e com que placa de rede foi feita, para "
                "você filtrar e comparar depois."
            ),
        )
        computer, adapter = ctx.this_computer()
        name = QLineEdit(computer.name or "")
        name.setPlaceholderText(computer_name(replace(computer, name=None)))
        name.setAccessibleName(tr("Nome deste computador"))
        name.setMaxLength(60)
        name.setMinimumWidth(260)
        saved = label("", "small")

        def save() -> None:
            wanted = name.text().strip() or None
            known = ctx.db.computers.get(computer.id)
            if wanted == (known.name if known else None):
                return
            if known is None:
                ctx.db.computers.save(computer)
            ctx.db.computers.rename(computer.id, wanted)
            saved.setText(tr("Salvo."))

        name.editingFinished.connect(save)
        card.add(row(label(tr("Nome"), wrap=False), name, saved, None))
        parts = [computer_name(replace(computer, name=None)), computer.cpu]
        if computer.memory_gb:
            parts.append(tr("{n} GB de memória").format(n=computer.memory_gb))
        parts.append(computer.system)
        card.add(label(" · ".join(p for p in parts if p), "muted"))
        if adapter is not None and adapter.name:
            card.add(label(tr("Placa de rede: {name}").format(name=adapter.name), "muted"))
        card.add(
            label(
                tr("Número de série, endereço MAC e nome do computador na rede não são guardados."),
                "small",
            )
        )
        return card

    def _measurement(self) -> Card:
        ctx = self.ctx
        card = self._section(
            tr("Teste de velocidade"),
            tr(
                "Quem mede o download e o upload. A latência e a perda são medidas pelo próprio "
                "app."
            ),
        )
        group = QButtonGroup(card)
        for index, (code, name, detail) in enumerate(PROVIDERS):
            radio = QRadioButton(tr(name))
            radio.setProperty("provider", code)
            radio.setChecked(ctx.config.provider == code)
            radio.setAccessibleDescription(tr(detail))
            group.addButton(radio, index)
            card.add(radio)
            hint = label(tr(detail), "small")
            hint.setContentsMargins(26, 0, 0, 4)
            card.add(hint)

        def chosen(radio: QRadioButton, checked: bool) -> None:
            if not checked:
                return
            code = str(radio.property("provider"))
            consent = ctx.config.ndt7_consent
            if code == "ndt7" and not consent:
                consent = dialogs.confirm(
                    self,
                    tr("Usar o NDT7 do M-Lab?"),
                    tr(
                        "O M-Lab é um projeto de pesquisa aberto. Ele publica cada resultado, com "
                        "o endereço IP de quem testou, numa base pública. Pelo IP é possível "
                        "saber a sua operadora e a sua cidade aproximada."
                    ),
                    tr("Aceito, usar o NDT7"),
                )
                if not consent:
                    for other in group.buttons():
                        other.blockSignals(True)
                        other.setChecked(other.property("provider") == ctx.config.provider)
                        other.blockSignals(False)
                    return
            ctx.save_config(ctx.config.with_(provider=code, ndt7_consent=consent))

        group.buttonToggled.connect(chosen)
        card.add(hline())
        card.add(label(tr("Serviços"), "label"))
        measured = self._switch(
            tr("Medir quanto os serviços do dia a dia demoram para atender"), "services_on"
        )
        card.add(measured)
        self.services_line = label("", "small")
        self.services_line.setContentsMargins(26, 0, 0, 0)
        card.add(self.services_line)
        edit = button(tr("Escolher os serviços"), on_click=self._choose_services)
        edit.setEnabled(ctx.config.services_on)
        measured.toggled.connect(edit.setEnabled)
        card.add(row(edit, None))
        self._name_services()
        return card

    def _name_services(self) -> None:
        names = ", ".join(s.name for s in chosen_services(self.ctx.config))
        text = tr("{names}. O app só abre a conexão com cada um: não entra em conta nenhuma.")
        self.services_line.setText(text.format(names=names) if names else "")

    def _choose_services(self) -> None:
        ctx = self.ctx
        usual = [f"{s.name}: {s.host}" for s in DEFAULT_SERVICES]
        found = dialogs.edit_lines(
            self,
            tr("Escolher os serviços"),
            tr("Um em cada linha, com o nome e o endereço do site. Até {n}.").format(
                n=MOST_SERVICES
            ),
            list(ctx.config.services) or usual,
            usual,
            _wrong_service,
        )
        if found is None:
            return
        ctx.save_config(ctx.config.with_(services=() if found == usual else tuple(found)))
        self._name_services()

    def _campaigns(self) -> Card:
        ctx = self.ctx
        card = self._section(
            tr("Medições automáticas"),
            tr("Quando uma medição de campanha termina, o app pode avisar na área de trabalho."),
        )
        combo = Combo()
        combo.setAccessibleName(tr("Avisos das campanhas"))
        for value, text in NOTIFY_TEXT:
            combo.addItem(tr(text), value)
        combo.setCurrentIndex(max(0, combo.findData(ctx.config.notify)))
        combo.currentIndexChanged.connect(
            lambda index: ctx.save_config(ctx.config.with_(notify=str(combo.itemData(index))))
        )
        card.add(row(label(tr("Avisar"), wrap=False), combo, None))
        card.add(hline())
        card.add(
            column(
                label(tr("Para não atrapalhar"), "label"),
                label(
                    tr(
                        "O teste de velocidade é o que pesa na internet. Quando uma regra o "
                        "segura, a latência, a perda e o DNS são medidos do mesmo jeito."
                    ),
                    "muted",
                ),
                spacing=2,
            )
        )
        for part in self._rules():
            card.add(part)
        return card

    def _choice(
        self, name: str, options: Sequence[tuple[str, object]], current: object, key: str
    ) -> Combo:
        """A list that writes what was chosen in the configuration, under ``key``."""
        ctx, combo = self.ctx, Combo()
        combo.setAccessibleName(name)
        for text, value in options:
            combo.addItem(text, value)
        index = next((i for i, (_, value) in enumerate(options) if value == current), 0)
        combo.setCurrentIndex(index)
        combo.currentIndexChanged.connect(
            lambda i: ctx.save_config(ctx.config.with_(**{key: options[i][1]}))
        )
        return combo

    def _switch(self, text: str, key: str) -> QCheckBox:
        ctx, box = self.ctx, QCheckBox(text)
        box.setChecked(bool(getattr(ctx.config, key)))
        box.toggled.connect(lambda on: ctx.save_config(ctx.config.with_(**{key: on})))
        return box

    def _rules(self) -> list[QWidget | QLayout]:
        config = self.ctx.config
        clocks = [(f"{n // 2:02d}:{n % 2 * 30:02d}", f"{n // 2:02d}:{n % 2 * 30:02d}")
                  for n in range(48)]  # fmt: skip
        clocks += [(c, c) for c in {config.quiet_from, config.quiet_to} if (c, c) not in clocks]
        clocks.sort()
        quiet = self._choice(
            tr("Horário sem teste de velocidade"),
            [
                (tr("Nenhum"), "none"),
                (tr("Nos dias úteis"), "weekdays"),
                (tr("Todos os dias"), "every"),
            ],
            config.quiet_days,
            "quiet_days",
        )
        start = self._choice(tr("Desde"), clocks, config.quiet_from, "quiet_from")
        end = self._choice(tr("Até"), clocks, config.quiet_to, "quiet_to")
        hours = QWidget()
        words = [label(tr("das"), wrap=False), label(tr("às"), wrap=False)]
        inside = row(words[0], start, words[1], end)
        inside.setContentsMargins(0, 0, 0, 0)
        hours.setLayout(inside)
        hours.setVisible(config.quiet_days != "none")
        quiet.currentIndexChanged.connect(lambda i: hours.setVisible(i > 0))
        limits = sorted({*MONTHLY_GB, config.monthly_limit_gb})
        limit = self._choice(
            tr("Limite de internet por mês"),
            [
                (tr("{n} GB").format(n=textfmt.number(gb, 0)) if gb else tr("Sem limite"), gb)
                for gb in limits
            ],
            config.monthly_limit_gb,
            "monthly_limit_gb",
        )
        battery = self._choice(
            tr("Na bateria"),
            [
                (tr("Medir normalmente"), "normal"),
                (tr("Medir só a latência"), "latency"),
                (tr("Esperar a tomada"), "wait"),
            ],
            config.battery,
            "battery",
        )
        captions = [
            label(tr("Sem teste de velocidade"), wrap=False),
            label(tr("Limite por mês"), wrap=False),
            label(tr("Na bateria"), wrap=False),
        ]
        width = max(c.sizeHint().width() for c in captions) + 12
        for caption, combo in zip(captions, (quiet, limit, battery), strict=True):
            caption.setFixedWidth(width)
            caption.setBuddy(combo)
        used = service.usage_text(service.used_this_month(self.ctx.db))
        busy = self._switch(tr("Esperar quando este computador está usando a internet"),
                            "wait_when_busy")  # fmt: skip
        busy.setToolTip(
            tr(
                "Num download ou numa chamada de vídeo, o teste espera até 5 minutos. Se a rede "
                "não ficar livre, fica para o próximo horário."
            )
        )
        return [
            busy,
            self._switch(
                tr("Testar a velocidade também na internet do celular"),
                "speed_on_metered",
            ),
            self.fold(row(captions[0], quiet, hours, None), inside=CARD_MARGINS),
            row(captions[1], limit, None),
            label(used, "small"),
            row(captions[2], battery, None),
        ]

    def _plan(self) -> Card:
        card = self._section(tr("Planta e mapa"))
        name = label(tr("Roda do mouse e touchpad"), wrap=False)
        wheel = self._choice(tr("Roda do mouse e touchpad"),
                             [(tr(text), key) for key, text in WHEEL_TEXT],
                             self.ctx.config.plan_wheel, "plan_wheel")  # fmt: skip
        name.setBuddy(wheel)
        card.add(row(name, wheel, None))
        note = tr(
            "No automático, a roda do mouse aproxima e dois dedos no touchpad movem. Com Ctrl, "
            "os dois aproximam."
        )
        card.add(label(note, "small"))
        card.add(self._switch(tr("Trocar de ferramenta com uma letra (P: parede)"), "plan_letters"))
        return card

    def _privacy(self) -> Card:
        card = self._section(tr("Privacidade"))
        card.add(
            label(
                tr(
                    "O que fica guardado neste computador: os números de cada medição, a conexão "
                    "(cabo ou Wi-Fi, banda, sinal), os modelos do computador, da placa de rede e "
                    "do roteador, e o que você escreve. O nome da rede Wi-Fi e o endereço do "
                    "roteador ficam à parte e nunca saem nas exportações."
                )
            )
        )
        card.add(
            label(
                tr(
                    "O que nunca é guardado: o seu endereço IP público e a sua localização. "
                    "Nada é enviado para o projeto. Os servidores que respondem aos testes só "
                    "ficam sabendo que um teste aconteceu."
                ),
                "muted",
            )
        )
        card.add(
            row(
                None,
                button(
                    tr("Apagar todos os meus dados…"),
                    "danger",
                    on_click=self._erase,
                    tokens=self.ctx.tokens,
                ),
            )
        )
        return card

    def _sharing(self) -> Card:
        card = self._section(
            tr("Compartilhar e importar"),
            tr(
                "O arquivo .ispbench leva cenários e medições para outra pessoa ou outro "
                "computador, sem o nome da rede Wi-Fi."
            ),
        )
        card.add(
            self.fold(
                row(
                    button(tr("Exportar tudo…"), on_click=self._export),
                    button(tr("Importar .ispbench…"), on_click=self._import),
                    link(tr("Importar da ferramenta antiga…"), self._import_legacy),
                    None,
                ),
                inside=CARD_MARGINS,
            )
        )
        return card

    def _example(self) -> Card:
        card = self._section(
            tr("Dados de exemplo"),
            tr("Duas operadoras inventadas, seis semanas, para ver o que cada tela mostra. Ficam "
               "à parte: as suas medições não mudam."),
        )  # fmt: skip
        card.add(row(button(tr("Ver com dados de exemplo"), on_click=self.see_example.emit), None))
        return card

    def _about(self) -> Card:
        card = self._section(tr("Sobre"))
        versions = [
            tr("Aplicativo {v}").format(v=__version__),
            tr("Banco de dados {v}").format(v=self.ctx.db.schema_version),
            tr("Metodologia {v}").format(v=METHOD_VERSION),
            tr("Diagnóstico {v}").format(v=DIAGNOSIS_VERSION),
        ]
        card.add(label(" · ".join(versions), "muted", selectable=True))
        if updates.brought_by_the_system():
            card.add(label(tr("As versões novas chegam com as atualizações do sistema."), "small"))
        else:
            look = QCheckBox(tr("Avisar quando sair uma versão nova"))
            look.setChecked(self.ctx.config.updates == "yes")
            look.toggled.connect(lambda on: self.ctx.save_config(
                self.ctx.config.with_(updates="yes" if on else "no", updates_at="")))  # fmt: skip
            card.add(look)
            card.add(row(button(tr("Procurar agora"), on_click=self.look_for_updates.emit), None))
        self.checks = label("", rich=True, selectable=True)
        self.checks.setAccessibleName(tr("Resultado da verificação do computador"))
        self.checks.hide()
        card.add(self.checks)
        card.add(
            row(
                button(tr("Verificar este computador"), on_click=self._check),
                button(tr("Copiar diagnóstico"), on_click=self._copy),
                None,
            )
        )
        card.add(label(tr("Licenças de terceiros"), "label"))
        for name, license_name in LICENSES:
            card.add(label(f"{tr(name)}: {license_name}", "small"))
        card.add(
            label(
                "<a href='https://github.com/Canela-san/isp-benchmark-suite'>"
                "github.com/Canela-san/isp-benchmark-suite</a>",
                "small",
                rich=True,
            )
        )
        return card

    # --- actions --------------------------------------------------------------------------------

    def _check(self) -> None:
        t = self.ctx.tokens
        report = run_checks()
        colors = {
            Level.OK: t.ok,
            Level.INFO: t.info,
            Level.WARNING: t.warning,
            Level.ERROR: t.error,
        }
        rows = []
        for check in report.checks:
            hint = (
                f"<br><span style='color:{t.text_muted}'>{escape(check.hint)}</span>"
                if check.hint
                else ""
            )
            rows.append(
                "<tr>"
                f"<td style='color:{colors[check.level]}; font-weight:700; padding-right:10px'>"
                f"{SYMBOLS[check.level]}</td>"
                f"<td style='padding-bottom:8px'><b>{escape(check.title)}</b><br>"
                f"{escape(check.detail)}{hint}</td></tr>"
            )
        self.checks.setText(f"<table cellspacing='0'>{''.join(rows)}</table>")
        self.checks.show()

    def _copy(self) -> None:
        report: Report = run_checks()
        data = report.as_dict()
        data["database"] = self.ctx.db.schema_version
        data["platform"] = platform.platform()
        if errors := trouble.tail():
            data["last_errors"] = errors.splitlines()
        clipboard = QGuiApplication.clipboard()
        if clipboard is not None:
            clipboard.setText(json.dumps(data, ensure_ascii=False, indent=2))
        self.ctx.say(tr("Diagnóstico copiado: cole numa mensagem ou issue para pedir ajuda."))

    def _documents(self) -> str:
        return QStandardPaths.writableLocation(QStandardPaths.StandardLocation.DocumentsLocation)

    def _export(self) -> None:
        from datetime import datetime

        from ispbench.exchange.ispbench_file import ExportOptions, export_file

        default = (
            Path(self._documents() or Path.home())
            / f"ispbench-{datetime.now().astimezone():%Y-%m-%d}.ispbench"
        )
        chosen, _ = QFileDialog.getSaveFileName(
            self, tr("Exportar tudo"), str(default), tr("Arquivo do ISP Bench (*.ispbench)")
        )
        if not chosen:
            return
        target = Path(chosen)
        if target.suffix != ".ispbench":
            target = target.with_suffix(".ispbench")
        try:
            result = export_file(
                self.ctx.db, target, ExportOptions(trim_route_hops=self.ctx.config.trim_route_hops)
            )
        except (OSError, ValueError) as exc:
            dialogs.inform(self, tr("Não deu para exportar"), escape(str(exc)), error=True)
            return
        self.ctx.say(
            tr("{runs} de {scenarios} em {path}").format(
                runs=textfmt.runs(result.runs), path=result.path.name,
                scenarios=trn("{n} cenário", "{n} cenários", result.scenarios).format(
                    n=result.scenarios
                ),
            ),
            tr("Abrir a pasta"), lambda: desktop.open_path(result.path.parent),
        )  # fmt: skip

    def _import(self) -> None:
        if self.busy():
            return
        chosen, _ = QFileDialog.getOpenFileName(
            self, tr("Importar arquivo"), self._documents(), tr("Arquivo do ISP Bench (*.ispbench)")
        )
        if chosen:
            self.bring(Path(chosen))

    def bring(self, path: Path) -> None:
        """Import a file of the app, or say why not. A backup asks what to do with it."""
        from ispbench.exchange.ispbench_file import InvalidExportError, import_file

        if self.busy():
            return
        if archive.is_archive(path):
            self.backups.open(path)
            return
        try:
            result = import_file(self.ctx.db, path)
        except (InvalidExportError, OSError, ValueError) as exc:
            dialogs.inform(
                self,
                tr("Arquivo recusado"),
                tr("Nada foi importado: {reason}").format(reason=escape(str(exc))),
                error=True,
            )
            return
        self.ctx.data_changed.emit()
        self.ctx.say(
            tr(
                "{runs} medições novas ({existing} já existiam), {scenarios} cenários novos."
            ).format(
                runs=result.runs_added,
                existing=result.runs_existing,
                scenarios=len(result.scenarios_added),
            )
        )

    def _import_legacy(self) -> None:
        from ispbench.legacy import import_files

        if self.busy():
            return
        chosen, _ = QFileDialog.getOpenFileNames(
            self,
            tr("Importar da ferramenta antiga"),
            self._documents(),
            tr("Arquivos da ferramenta antiga (*.jsonl)"),
        )
        if not chosen:
            return
        try:
            results = import_files([Path(c) for c in chosen], self.ctx.db)
        except (OSError, ValueError) as exc:
            dialogs.inform(self, tr("Não deu para importar"), escape(str(exc)), error=True)
            return
        self.ctx.data_changed.emit()
        added = sum(r.runs_added for r in results)
        errors = sum(len(r.errors) for r in results)
        text = tr("{n} medições importadas de {files} arquivos.").format(
            n=added, files=len(results)
        )
        if errors:
            text += " " + tr("{n} linhas com erro foram puladas.").format(n=errors)
            dialogs.inform(self, tr("Importado"), text)
        else:
            self.ctx.say(text)

    def busy(self) -> bool:
        """What replaces or erases data waits for a run that is about to write its own."""
        if self.ctx.measuring() or self.ctx.going.look():
            dialogs.inform(
                self,
                tr("Uma medição está em andamento"),
                tr("Espere ela terminar, ou cancele, e tente de novo."),
            )
            return True
        return False

    def _erase(self) -> None:
        if self.busy():
            return
        plans = [p for p in self.ctx.db.plans.list() if not p.empty]
        self.backups.broke = False
        keep = QCheckBox(
            tr("Manter a planta “{title}”").format(title=plans[0].title)
            if len(plans) == 1
            else tr("Manter as {n} plantas da casa").format(n=len(plans))
        )
        keep.setChecked(True)  # hours of drawing: they only go when the person says so
        kept = bool(plans)

        def choose(on: bool) -> None:
            nonlocal kept
            kept = on

        keep.toggled.connect(choose)  # the box itself goes away with the window of the question
        first = QWidget()
        first.setLayout(
            column(
                *([keep] if plans else []),
                link(tr("Fazer um backup antes…"), self.backups.save),
                spacing=8,
            )
        )
        away = self.ctx.config.copies_to
        if not dialogs.confirm_typed(
            self,
            tr("Apagar todos os seus dados?"),
            tr(
                "Saem deste computador todos os cenários, medições, campanhas, quedas e eventos, "
                "e também as cópias de segurança do app. Faça um backup antes se quiser guardar "
                "alguma coisa. Não dá para desfazer."
            )
            + (
                " " + tr("As cópias que estão em {folder} ficam.").format(folder=away)
                if away
                else ""
            ),
            tr("apagar"),
            tr("Apagar tudo"),
            first,
        ):
            return
        if not self.backups.settled():
            self.ctx.say(tr("Nada foi apagado, porque o backup não deu certo."))
            return
        self.ctx.unschedule()
        self.ctx.db.erase_all(keep_plans=kept)
        self.ctx.plan_drafts.clear()
        # Copies made before each database upgrade hold the same measurements.
        shutil.rmtree(self.ctx.db_path.parent / "backups", ignore_errors=True)
        live.forget(self.ctx.db_path.with_name("run.lock"))
        self.ctx.set_active(None)
        self.ctx.data_changed.emit()
        self.ctx.say(
            tr("Tudo foi apagado, menos o desenho da casa. O Mapa o oferece ao próximo cenário.")
            if kept
            else tr("Todos os seus dados foram apagados.")
        )


__all__ = ["QWidget", "Qt", "SettingsPage"]
