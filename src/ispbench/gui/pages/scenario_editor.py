"""The scenario editor: what is being measured. The app detects what it can (cable or Wi-Fi, the
standard, the band) and only asks what it cannot know (plan, home). The room is not here: it is
of each measurement."""

from __future__ import annotations

from dataclasses import replace
from typing import Any

from PySide6.QtCore import Qt
from PySide6.QtGui import QColor, QIcon, QPixmap
from PySide6.QtWidgets import (
    QButtonGroup,
    QDialog,
    QFormLayout,
    QHBoxLayout,
    QLineEdit,
    QRadioButton,
    QScrollArea,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from ispbench.detect import Provider
from ispbench.domain import AccessTech, Medium, Scenario, WifiStandard, new_id
from ispbench.domain.clock import utc_now
from ispbench.gui.connected import Connected
from ispbench.gui.theme import SCENARIO_COLORS, Tokens
from ispbench.gui.widgets import (
    Combo,
    HelpButton,
    SpeedBox,
    button,
    label,
    line_while_more,
    row,
    show_if,
    within_screen,
)
from ispbench.i18n import N_, tr
from ispbench.labels import ACCESS_LABELS, STANDARD_LABELS
from ispbench.services import connection_sentence, listed, suggest_title

COLOR_NAMES = (N_("azul"), N_("laranja"), N_("verde"), N_("rosa"), N_("azul-claro"), N_("vermelho"))
MEDIUM_CHOICES = (
    (Medium.ANY, N_("Todas")),
    (Medium.ETHERNET, N_("Só cabo")),
    (Medium.WIFI, N_("Só Wi-Fi")),
    (Medium.CELLULAR, N_("Só celular")),
)
MEDIUM_HELP = (
    N_(
        "O app descobre sozinho por onde está medindo. Cabo e cada Wi-Fi ficam neste cenário, com "
        "os seus próprios números, para comparar."
    ),
    N_("Medições por outra conexão ficam marcadas como fora do cenário."),
)
BANDS = ((None, N_("Não sei")), (2.4, "2,4 GHz"), (5.0, "5 GHz"), (6.0, "6 GHz"))


def _swatch(color: str) -> QIcon:
    pixmap = QPixmap(18, 18)
    pixmap.fill(QColor(color))
    return QIcon(pixmap)


class ScenarioEditor(QDialog):
    def __init__(
        self,
        tokens: Tokens,
        parent: QWidget,
        scenario: Scenario | None = None,
        *,
        color_index: int = 0,
        connected: Connected | None = None,
        ask_internet: bool = False,
        copied: bool = False,
    ) -> None:
        """``connected``: to fill in what the computer can tell by itself; ``ask_internet``, also
        the ISP, which only the other side sees."""
        super().__init__(parent)
        self.tokens = tokens
        self.original = scenario
        self.copied = copied
        self.result_scenario: Scenario | None = None
        self._title_edited = scenario is not None
        self.setWindowTitle(tr("Editar cenário") if scenario else tr("Novo cenário"))
        within_screen(self, 640, 720)

        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        body = QWidget()
        body.setObjectName("page")
        scroll.setWidget(body)
        outer.addWidget(scroll, 1)
        outer.addWidget(line_while_more(scroll))
        layout = QVBoxLayout(body)
        layout.setContentsMargins(24, 22, 24, 12)
        layout.setSpacing(14)
        layout.addWidget(label(self.windowTitle(), "h2"))
        layout.addWidget(
            label(
                tr(
                    "Um cenário é uma operadora numa casa. Cabo, Wi-Fi e todos os cômodos cabem "
                    "no mesmo: o cômodo você diz ao medir. Crie outro só para outra operadora ou "
                    "outra casa."
                ),
                "muted",
            )
        )

        self.detect = button(
            tr("Preencher sozinho"), icon_name="router", tokens=tokens, on_click=self._detect
        )
        self.detect.setToolTip(tr("Descobre a operadora, o roteador e a conexão em uso agora."))
        self.detected = label("", "small")
        show_if(self.detect, connected is not None)
        found = row(self.detect, spacing=12)
        found.addWidget(self.detected, 1)
        layout.addLayout(found)

        form = QFormLayout()
        form.setHorizontalSpacing(16)
        form.setVerticalSpacing(10)
        form.setLabelAlignment(Qt.AlignmentFlag.AlignLeft)

        self.title = QLineEdit()
        self.title.setAccessibleName(tr("Título do cenário"))
        self.title.textEdited.connect(self._title_touched)
        form.addRow(tr("Título *"), self.title)
        self.description = QLineEdit()
        self.description.setPlaceholderText(tr("Ex.: roteador novo da operadora, notebook na mesa"))
        self.description.setAccessibleName(tr("Descrição"))
        form.addRow(tr("Descrição"), self.description)
        self.isp = QLineEdit()
        self.isp.setPlaceholderText(tr("Ex.: Claro, Vivo, a operadora do bairro"))
        self.isp.setAccessibleName(tr("Operadora"))
        self.isp.textChanged.connect(self._suggest)
        form.addRow(tr("Operadora"), self.isp)

        self.down = SpeedBox(tr("Download do plano, em Mbps"))
        self.up = SpeedBox(tr("Upload do plano, em Mbps"))
        self.down.valueChanged.connect(self._suggest)
        plan = QHBoxLayout()
        plan.setSpacing(8)
        plan.addWidget(label(tr("Download"), "small", wrap=False))
        plan.addWidget(self.down)
        plan.addWidget(label(tr("Upload"), "small", wrap=False))
        plan.addWidget(self.up)
        where = HelpButton("mbps", tokens)
        where.setToolTip(
            tr("Está na fatura, no contrato ou no app da operadora. Deixe 0 se não souber.")
        )
        plan.addWidget(where)
        plan.addStretch(1)
        form.addRow(tr("Plano"), plan)

        self.tech = Combo()
        self.tech.setAccessibleName(tr("Tecnologia da operadora"))
        self.tech.addItem(tr("Não sei"), None)
        for tech, text in ACCESS_LABELS.items():
            self.tech.addItem(tr(text), str(tech))
        form.addRow(tr("Tecnologia"), self.tech)

        self.medium_group = QButtonGroup(self)
        media = QHBoxLayout()
        media.setSpacing(14)
        for index, (medium, text) in enumerate(MEDIUM_CHOICES):
            radio = QRadioButton(tr(text))
            radio.setProperty("medium", str(medium))
            self.medium_group.addButton(radio, index)
            media.addWidget(radio)
        media.addStretch(1)
        self.medium_group.buttonToggled.connect(self._medium_changed)
        form.addRow(tr("Conexão"), media)
        self.medium_help = label("", "small")
        form.addRow("", self.medium_help)
        self.form = form

        self.standard = Combo()
        self.standard.setAccessibleName(tr("Padrão do Wi-Fi"))
        self.standard.addItem(tr("Não sei"), None)
        for standard, text in STANDARD_LABELS.items():
            self.standard.addItem(text, str(standard))
        self.standard.currentIndexChanged.connect(self._suggest)
        self.band = Combo()
        self.band.setAccessibleName(tr("Banda do Wi-Fi"))
        for value, text in BANDS:
            self.band.addItem(tr(text), value)
        self.band.currentIndexChanged.connect(self._suggest)
        wifi = QHBoxLayout()
        wifi.setSpacing(8)
        wifi.setContentsMargins(0, 0, 0, 0)
        wifi.addWidget(self.standard)
        wifi.addWidget(self.band)
        wifi.addStretch(1)
        self.wifi_row = QWidget()
        self.wifi_row.setLayout(wifi)
        form.addRow(tr("Wi-Fi"), self.wifi_row)

        self.router = QLineEdit()
        self.router.setPlaceholderText(tr("Ex.: TP-Link Archer AX55"))
        self.router.setAccessibleName(tr("Roteador"))
        form.addRow(tr("Roteador"), self.router)
        self.location = QLineEdit()
        self.location.setPlaceholderText(tr("Ex.: Casa, Trabalho, Casa da praia"))
        self.location.setAccessibleName(tr("Casa ou lugar"))
        self.location.textChanged.connect(self._suggest)
        form.addRow(tr("Lugar"), self.location)
        self.device = QLineEdit()
        self.device.setPlaceholderText(tr("Ex.: Notebook do trabalho"))
        self.device.setAccessibleName(tr("Computador"))
        form.addRow(tr("Computador"), self.device)

        self.color_group = QButtonGroup(self)
        colors = QHBoxLayout()
        colors.setSpacing(6)
        for index, color in enumerate(SCENARIO_COLORS):
            swatch = QToolButton()
            swatch.setCheckable(True)
            swatch.setIcon(_swatch(color))
            swatch.setToolTip(tr(COLOR_NAMES[index]))
            swatch.setAccessibleName(tr("Cor {name}").format(name=tr(COLOR_NAMES[index])))
            swatch.setProperty("color", color)
            swatch.setStyleSheet(
                "QToolButton { border: 2px solid transparent; border-radius: 6px; padding: 3px; }"
                f"QToolButton:checked {{ border-color: {tokens.text}; }}"
                f"QToolButton:focus {{ border-color: {tokens.info}; }}"
            )
            self.color_group.addButton(swatch, index)
            colors.addWidget(swatch)
        colors.addStretch(1)
        form.addRow(tr("Cor"), colors)
        layout.addLayout(form)
        layout.addStretch(1)

        save = button(tr("Salvar"), "primary", on_click=self._accept)
        save.setDefault(True)
        cancel = button(tr("Cancelar"), on_click=self.reject)
        footer = QHBoxLayout()
        footer.setContentsMargins(24, 10, 24, 18)
        self.error = label("", "error")
        footer.addWidget(self.error, 1)
        footer.addWidget(cancel)
        footer.addWidget(save)
        outer.addLayout(footer)

        self.connected = connected
        self.ask_internet = ask_internet
        if connected is not None:
            connected.looked.connect(self._connection_read)
            connected.provider_found.connect(self._apply_provider)
        self._load(scenario, color_index)

    # --- fields ---------------------------------------------------------------------------------

    def _load(self, scenario: Scenario | None, color_index: int) -> None:
        s = scenario
        medium = s.medium if s and s.only_one_medium else Medium.ANY
        for radio in self.medium_group.buttons():
            radio.setChecked(radio.property("medium") == str(medium))
        if s is not None:
            self.title.setText(s.title)
            self.description.setText(s.description)
            self.isp.setText(s.isp_name or "")
            self.down.setValue(s.plan_down_mbps or 0)
            self.up.setValue(s.plan_up_mbps or 0)
            self.tech.setCurrentIndex(
                max(0, self.tech.findData(str(s.access_tech) if s.access_tech else None))
            )
            self.standard.setCurrentIndex(
                max(0, self.standard.findData(str(s.wifi_standard) if s.wifi_standard else None))
            )
            self.band.setCurrentIndex(max(0, self.band.findData(s.wifi_band_ghz)))
            self.router.setText(s.router_label or "")
            self.location.setText(s.location_label or "")
            self.device.setText(s.device_label or "")
        color = (s.color if s and s.color else None) or SCENARIO_COLORS[color_index % 6]
        for swatch in self.color_group.buttons():
            swatch.setChecked(swatch.property("color") == color)
        if not any(b.isChecked() for b in self.color_group.buttons()):
            self.color_group.buttons()[0].setChecked(True)
        self._medium_changed()
        self._suggest()

    def _medium(self) -> Medium:
        checked = self.medium_group.checkedButton()
        return Medium(checked.property("medium")) if checked else Medium.ANY

    def _medium_changed(self, *_: object) -> None:
        wifi = self._medium() is Medium.WIFI
        self.wifi_row.setEnabled(wifi)
        self.form.setRowVisible(self.wifi_row, wifi)
        self.medium_help.setText(tr(MEDIUM_HELP[0 if self._medium() is Medium.ANY else 1]))
        self._suggest()

    def _title_touched(self, text: str) -> None:
        self._title_edited = bool(text.strip())

    def _suggest(self, *_: object) -> None:
        if self._title_edited:
            return
        standard = self.standard.currentData()
        self.title.setText(
            suggest_title(
                isp=self.isp.text(),
                plan_down_mbps=self.down.value() or None,
                medium=self._medium(),
                standard=WifiStandard(standard) if standard else None,
                band_ghz=self.band.currentData(),
                location=self.location.text(),
            )
        )

    def _detect(self) -> None:
        if self.connected is None:
            return
        self.detect.setEnabled(False)
        self.detected.setText(tr("Lendo a conexão deste computador…"))
        self.connected.look()
        self.connected.ask_provider(ask_internet=self.ask_internet)

    def _connection_read(self) -> None:
        if self.detect.isEnabled() or self.connected is None:
            return  # nobody asked: the app looks at the connection now and then
        self._tell_connections()

    def _tell_connections(self) -> list[str]:
        now = (self.connected.now if self.connected is not None else None) or []
        sentences = [connection_sentence(c) for c in now]
        self.detected.setText(" ".join(sentences))
        return sentences

    def _apply_provider(self, found: object) -> None:
        """Only what is empty is filled in: what the person wrote stays."""
        if self.detect.isEnabled() or not isinstance(found, Provider):
            return
        self.detect.setEnabled(True)
        filled = []
        for field, value in ((self.isp, found.isp), (self.router, found.router)):
            if value and not field.text().strip():
                field.setText(value)
                filled.append(value)
        now = (self.connected.now if self.connected is not None else None) or []
        wifi = next((c.wifi for c in now if c.wifi is not None), None)
        if wifi is not None and self._medium() is Medium.WIFI:
            if wifi.standard is not None:
                self.standard.setCurrentIndex(max(0, self.standard.findData(str(wifi.standard))))
            if wifi.band_ghz is not None:
                self.band.setCurrentIndex(max(0, self.band.findData(wifi.band_ghz)))
        sentences = self._tell_connections()
        if filled:
            sentences.append(tr("Preenchi: {what}.").format(what=listed(filled)))
        elif not (found.isp or found.router):
            sentences.append(tr("A operadora e o roteador não se identificaram."))
        self.detected.setText(" ".join(sentences))
        self._suggest()

    def _accept(self) -> None:
        title = self.title.text().strip()
        if not title:
            self.error.setText(tr("Dê um título ao cenário."))
            self.title.setFocus()
            return
        now = utc_now()
        medium = self._medium()
        standard = self.standard.currentData() if medium is Medium.WIFI else None
        band = self.band.currentData() if medium is Medium.WIFI else None
        tech = self.tech.currentData()
        checked = self.color_group.checkedButton()
        values: dict[str, Any] = {
            "title": title,
            "description": self.description.text().strip(),
            "isp_name": self.isp.text().strip() or None,
            "access_tech": AccessTech(tech) if tech else None,
            "plan_down_mbps": self.down.value() or None,
            "plan_up_mbps": self.up.value() or None,
            "medium": medium,
            "wifi_standard": WifiStandard(standard) if standard else None,
            "wifi_band_ghz": band,
            "router_label": self.router.text().strip() or None,
            "location_label": self.location.text().strip() or None,
            "device_label": self.device.text().strip() or None,
            "color": checked.property("color") if checked else None,
            "updated_at": now,
        }
        if self.original is None:
            self.result_scenario = Scenario(id=new_id(), created_at=now, **values)
        elif self.copied and values["location_label"] != self.original.location_label:
            # Another home, another floor plan.
            self.result_scenario = replace(self.original, **values, plan_id=None)
        else:
            self.result_scenario = replace(self.original, **values)
        self.accept()


def duplicate(scenario: Scenario) -> Scenario:
    """ "O mesmo, mas em 5 GHz": a copy to edit, with a new id and no runs."""
    now = utc_now()
    return replace(
        scenario,
        id=new_id(),
        title=tr("{title} (cópia)").format(title=scenario.title),
        archived=False,
        created_at=now,
        updated_at=now,
    )


__all__ = ["ScenarioEditor", "duplicate"]
