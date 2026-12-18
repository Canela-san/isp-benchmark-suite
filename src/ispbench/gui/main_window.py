"""The main window of version 0.1: who the app is, its state, and whether this computer is ready.

The screens of the plan (Início, Medindo, Resultado...) arrive in Phase 4; this window proves the
packaging, the theme and the data folder on every system first.
"""

from __future__ import annotations

from html import escape

from PySide6.QtCore import Qt
from PySide6.QtGui import QIcon
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QMainWindow,
    QPushButton,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from ispbench import APP_NAME, __version__, paths
from ispbench.doctor import Level, Report, run_checks
from ispbench.gui.theme import SPACING_PX, Tokens

_SYMBOLS = {Level.OK: "✓", Level.INFO: "·", Level.WARNING: "!", Level.ERROR: "✗"}


def _label(text: str, role: str | None = None, *, rich: bool = False) -> QLabel:
    label = QLabel(text)
    label.setWordWrap(True)
    label.setTextFormat(Qt.TextFormat.RichText if rich else Qt.TextFormat.PlainText)
    if role:
        label.setProperty("role", role)
    return label


def _card(*widgets: QWidget) -> QFrame:
    frame = QFrame()
    frame.setProperty("role", "card")
    layout = QVBoxLayout(frame)
    layout.setContentsMargins(20, 18, 20, 18)
    layout.setSpacing(10)
    for widget in widgets:
        layout.addWidget(widget)
    return frame


class MainWindow(QMainWindow):
    def __init__(self, tokens: Tokens, icon: QIcon) -> None:
        super().__init__()
        self._tokens = tokens
        self.setWindowTitle(APP_NAME)
        self.setWindowIcon(icon)
        self.setMinimumSize(720, 560)

        root = QWidget()
        root.setObjectName("root")
        layout = QVBoxLayout(root)
        layout.setContentsMargins(32, 28, 32, 24)
        layout.setSpacing(SPACING_PX)

        header = QHBoxLayout()
        header.setSpacing(16)
        logo = QLabel()
        logo.setPixmap(icon.pixmap(56, 56))
        logo.setAccessibleName(f"Ícone do {APP_NAME}")
        header.addWidget(logo, 0, Qt.AlignmentFlag.AlignTop)
        titles = QVBoxLayout()
        titles.setSpacing(2)
        titles.addWidget(_label(APP_NAME, "title"))
        titles.addWidget(
            _label(
                "Mede a qualidade da sua internet ao longo do tempo e compara conexões.", "subtitle"
            )
        )
        header.addLayout(titles, 1)
        layout.addLayout(header)

        layout.addWidget(
            _card(
                _label("Versão em desenvolvimento", "section"),
                _label(
                    "Esta é a base do novo ISP Bench: o aplicativo já instala, abre e guarda "
                    "os seus dados com segurança. O teste de internet chega na próxima etapa. "
                    "Enquanto isso, veja abaixo se este computador está pronto para medir."
                ),
            )
        )

        self._checks = QLabel()
        self._checks.setWordWrap(True)
        self._checks.setTextFormat(Qt.TextFormat.RichText)
        self._checks.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self._checks.setAccessibleName("Resultado da verificação do computador")
        refresh = QPushButton("Verificar de novo")
        refresh.setCursor(Qt.CursorShape.PointingHandCursor)
        refresh.clicked.connect(self.refresh)
        actions = QHBoxLayout()
        actions.addStretch(1)
        actions.addWidget(refresh)
        actions_widget = QWidget()
        actions_widget.setLayout(actions)
        layout.addWidget(_card(_label("Este computador", "section"), self._checks, actions_widget))
        layout.addStretch(1)

        footer = _label(
            f"Versão {escape(__version__)} · Seus dados ficam em {escape(str(paths.data_dir()))}",
            "muted",
        )
        footer.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        layout.addWidget(footer)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setWidget(root)
        self.setCentralWidget(scroll)
        self.refresh()

    def refresh(self) -> None:
        self._checks.setText(self._render(run_checks()))

    def _render(self, report: Report) -> str:
        colors = {
            Level.OK: self._tokens.ok,
            Level.INFO: self._tokens.info,
            Level.WARNING: self._tokens.warning,
            Level.ERROR: self._tokens.error,
        }
        rows = []
        for check in report.checks:
            hint = (
                f"<br><span style='color:{self._tokens.text_muted}'>{escape(check.hint)}</span>"
                if check.hint
                else ""
            )
            rows.append(
                "<tr>"
                f"<td style='color:{colors[check.level]}; font-weight:700; padding-right:10px'>"
                f"{_SYMBOLS[check.level]}</td>"
                f"<td style='padding-bottom:8px'><b>{escape(check.title)}</b><br>"
                f"{escape(check.detail)}{hint}</td>"
                "</tr>"
            )
        return f"<table cellspacing='0'>{''.join(rows)}</table>"
