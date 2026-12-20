"""The scenario editor: what is being measured. The app detects what it can (cable or Wi-Fi, the
standard, the band) and only asks what it cannot know (plan, room)."""

from __future__ import annotations

import threading
from dataclasses import replace
from typing import Any

from PySide6.QtCore import QObject, Qt, Signal
from PySide6.QtGui import QColor, QIcon, QPixmap
from PySide6.QtWidgets import (
    QButtonGroup,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QDoubleSpinBox,
    QFormLayout,
    QHBoxLayout,
    QLineEdit,
    QRadioButton,
    QScrollArea,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from ispbench.domain import AccessTech, Medium, Scenario, WifiStandard, new_id
from ispbench.domain.clock import utc_now
from ispbench.gui.theme import SCENARIO_COLORS, Tokens
from ispbench.gui.widgets import HelpButton, button, label
from ispbench.i18n import N_, tr
from ispbench.labels import ACCESS_LABELS, STANDARD_LABELS
from ispbench.netinfo import NetContext
from ispbench.services import connection_sentence, suggest_title

COLOR_NAMES = (N_("azul"), N_("laranja"), N_("verde"), N_("rosa"), N_("azul-claro"), N_("vermelho"))
MEDIUM_CHOICES = (
    (Medium.ETHERNET, N_("Cabo de rede")),
    (Medium.WIFI, N_("Wi-Fi")),
    (Medium.CELLULAR, N_("Celular")),
    (Medium.OTHER, N_("Outro")),
)
BANDS = ((None, N_("Não sei")), (2.4, "2,4 GHz"), (5.0, "5 GHz"), (6.0, "6 GHz"))


class _Detector(QObject):
    found = Signal(object)

    def run(self) -> None:
        from ispbench import netinfo

        def work() -> None:
            try:
                context: NetContext | None = netinfo.collect()
            except Exception:  # what the system refuses to tell must not break the editor
                context = None
            self.found.emit(context)

        threading.Thread(target=work, daemon=True).start()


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
    ) -> None:
        super().__init__(parent)
        self.tokens = tokens
        self.original = scenario
        self.result_scenario: Scenario | None = None
        self._title_edited = scenario is not None
        self.setWindowTitle(tr("Editar cenário") if scenario else tr("Novo cenário"))
        self.resize(620, 720)

        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        body = QWidget()
        body.setObjectName("page")
        scroll.setWidget(body)
        outer.addWidget(scroll, 1)
        layout = QVBoxLayout(body)
        layout.setContentsMargins(24, 22, 24, 12)
        layout.setSpacing(14)
        layout.addWidget(label(self.windowTitle(), "h2"))
        layout.addWidget(
            label(
                tr(
                    "Um cenário diz o que você está medindo. Para comparar, crie um para cada "
                    "situação: o mesmo plano por cabo e por Wi-Fi, ou duas operadoras."
                ),
                "muted",
            )
        )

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

        self.down = self._speed_box(tr("Download do plano, em Mbps"))
        self.up = self._speed_box(tr("Upload do plano, em Mbps"))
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

        self.tech = QComboBox()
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

        self.standard = QComboBox()
        self.standard.setAccessibleName(tr("Padrão do Wi-Fi"))
        self.standard.addItem(tr("Não sei"), None)
        for standard, text in STANDARD_LABELS.items():
            self.standard.addItem(text, str(standard))
        self.standard.currentIndexChanged.connect(self._suggest)
        self.band = QComboBox()
        self.band.setAccessibleName(tr("Banda do Wi-Fi"))
        for value, text in BANDS:
            self.band.addItem(tr(text), value)
        self.band.currentIndexChanged.connect(self._suggest)
        self.detect = button(tr("Detectar agora"), on_click=self._detect)
        wifi = QHBoxLayout()
        wifi.setSpacing(8)
        wifi.addWidget(self.standard)
        wifi.addWidget(self.band)
        wifi.addWidget(self.detect)
        wifi.addStretch(1)
        self.wifi_row = QWidget()
        self.wifi_row.setLayout(wifi)
        form.addRow(tr("Wi-Fi"), self.wifi_row)
        self.detected = label("", "small")
        form.addRow("", self.detected)

        self.router = QLineEdit()
        self.router.setPlaceholderText(tr("Ex.: TP-Link Archer AX55"))
        self.router.setAccessibleName(tr("Roteador"))
        form.addRow(tr("Roteador"), self.router)
        self.location = QLineEdit()
        self.location.setPlaceholderText(tr("Ex.: Escritório, mesa"))
        self.location.setAccessibleName(tr("Local"))
        self.location.textChanged.connect(self._suggest)
        form.addRow(tr("Local"), self.location)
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

        buttons = QDialogButtonBox()
        save = buttons.addButton(tr("Salvar"), QDialogButtonBox.ButtonRole.AcceptRole)
        save.setProperty("kind", "primary")
        buttons.addButton(tr("Cancelar"), QDialogButtonBox.ButtonRole.RejectRole)
        buttons.accepted.connect(self._accept)
        buttons.rejected.connect(self.reject)
        footer = QHBoxLayout()
        footer.setContentsMargins(24, 10, 24, 18)
        self.error = label("", "error")
        footer.addWidget(self.error, 1)
        footer.addWidget(buttons)
        outer.addLayout(footer)

        self._detector = _Detector()
        self._detector.found.connect(self._apply_detection)
        self._load(scenario, color_index)

    # --- fields ---------------------------------------------------------------------------------

    def _speed_box(self, name: str) -> QDoubleSpinBox:
        box = QDoubleSpinBox()
        box.setRange(0, 100_000)
        box.setDecimals(0)
        box.setSingleStep(50)
        box.setSuffix(" Mbps")
        box.setSpecialValueText(tr("não sei"))
        box.setAccessibleName(name)
        box.setMinimumWidth(120)
        return box

    def _load(self, scenario: Scenario | None, color_index: int) -> None:
        s = scenario
        medium = s.medium if s else Medium.WIFI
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
        return Medium(checked.property("medium")) if checked else Medium.OTHER

    def _medium_changed(self, *_: object) -> None:
        self.wifi_row.setEnabled(self._medium() is Medium.WIFI)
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
        self.detect.setEnabled(False)
        self.detected.setText(tr("Lendo a conexão deste computador…"))
        self._detector.run()

    def _apply_detection(self, context: object) -> None:
        self.detect.setEnabled(True)
        if not isinstance(context, NetContext):
            self.detected.setText(tr("Não consegui ler a conexão. Preencha à mão."))
            return
        self.detected.setText(connection_sentence(context))
        if context.iface_kind is not None:
            for radio in self.medium_group.buttons():
                radio.setChecked(radio.property("medium") == str(context.iface_kind))
        wifi = context.wifi
        if wifi is not None:
            if wifi.standard is not None:
                self.standard.setCurrentIndex(max(0, self.standard.findData(str(wifi.standard))))
            if wifi.band_ghz is not None:
                self.band.setCurrentIndex(max(0, self.band.findData(wifi.band_ghz)))
            elif wifi.problem:
                self.detected.setText(self.detected.text() + " " + wifi.problem)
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
