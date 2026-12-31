"""What is compared, always in the same place and never in one list: the kind of comparison in the
tabs, what is held equal beside them, and the lines of the charts as switches with their colors."""

from __future__ import annotations

from collections.abc import Sequence
from functools import partial

from PySide6.QtCore import QPoint, QSize, Qt, Signal
from PySide6.QtGui import QResizeEvent
from PySide6.QtWidgets import (
    QButtonGroup,
    QFrame,
    QHBoxLayout,
    QLabel,
    QSizePolicy,
    QToolButton,
    QWidget,
)  # fmt: skip

from ispbench import textfmt
from ispbench.gui import icons
from ispbench.gui.theme import Tokens
from ispbench.gui.widgets import label
from ispbench.i18n import tr


class Tabs(QFrame):
    """``Uma conexão | Operadoras | Cabo e Wi-Fi | Cômodos``, and the other analyses at the end."""

    chosen = Signal(str)
    asked = Signal()
    """The other analyses, and the person's own."""

    def __init__(self, tokens: Tokens, tabs: Sequence[tuple[str, str, str, str]]) -> None:
        """``(key, name, icon, what it answers)`` of each."""
        super().__init__()
        self.setProperty("role", "tabs")
        self.setAccessibleName(tr("O que comparar"))
        self.tokens = tokens
        line = QHBoxLayout(self)
        line.setContentsMargins(0, 0, 0, 0)
        line.setSpacing(4)
        self.buttons: dict[str, QToolButton] = {}
        for key, name, icon_name, about in tabs:
            tab = self._tab(name, icon_name)
            tab.setToolTip(about)
            tab.clicked.connect(partial(self.chosen.emit, key))
            self.buttons[key] = tab
            line.addWidget(tab)
        line.addStretch(1)
        self.more = self._tab(tr("Mais análises"), "layers")
        self.more.setToolTip(tr("Outras perguntas prontas e os seus painéis"))
        self.more.clicked.connect(self.asked.emit)
        line.addWidget(self.more)
        self.key = ""
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)

    def _tab(self, name: str, icon_name: str) -> QToolButton:
        tab = QToolButton()
        tab.setProperty("role", "tab")
        tab.setCheckable(True)
        tab.setText(f" {name}")
        tab.setAccessibleName(name)
        tab.setIcon(icons.icon(icon_name, self.tokens.text_muted, 17, active=self.tokens.text))
        tab.setIconSize(icons.size(17))
        tab.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        tab.setCursor(Qt.CursorShape.PointingHandCursor)
        return tab

    def select(self, key: str, other: str = "") -> None:
        """Mark a tab; or, for what is not one of them, the last one with its name (``other``)."""
        self.key = key if key in self.buttons else ""
        for name, tab in self.buttons.items():
            tab.setChecked(name == self.key)
        text = tr("Mais análises") if self.key else other or tr("Mais análises")
        self.more.setChecked(not self.key)
        self.more.setText(f" {text}")
        self.more.setAccessibleName(
            text if self.key else tr("Painel {name}. Escolher outro").format(name=text)
        )
        self._fit()

    def resizeEvent(self, event: QResizeEvent) -> None:  # noqa: N802 - Qt
        super().resizeEvent(event)
        self._fit()

    def _fit(self) -> None:
        """In a narrow window the words stay and the pictures go."""
        every = [*self.buttons.values(), self.more]
        beside = Qt.ToolButtonStyle.ToolButtonTextBesideIcon
        for tab in every:
            tab.setToolButtonStyle(beside)
        if sum(tab.sizeHint().width() + 4 for tab in every) > self.width():
            for tab in every:
                tab.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextOnly)

    def minimumSizeHint(self) -> QSize:  # noqa: N802 - Qt
        return QSize(420, super().minimumSizeHint().height())


class Segments(QFrame):
    """One of a few, all in sight."""

    chosen = Signal(str)

    def __init__(
        self, tokens: Tokens, name: str, options: Sequence[tuple[str, str, str]], now: str
    ) -> None:
        """``(value, text, icon)`` of each."""
        super().__init__()
        self.setProperty("role", "segments")
        self.setAccessibleName(name)
        line = QHBoxLayout(self)
        line.setContentsMargins(3, 3, 3, 3)
        line.setSpacing(2)
        self.group = QButtonGroup(self)
        self.buttons: dict[str, QToolButton] = {}
        for value, text, icon_name in options:
            choice = QToolButton()
            choice.setProperty("role", "segment")
            choice.setCheckable(True)
            choice.setChecked(value == now)
            choice.setCursor(Qt.CursorShape.PointingHandCursor)
            choice.setText(f" {text}" if icon_name else text)
            choice.setAccessibleName(text)
            if icon_name:
                choice.setIcon(
                    icons.icon(icon_name, tokens.text_muted, 15, active=tokens.accent_text)
                )
                choice.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
            choice.clicked.connect(partial(self.chosen.emit, value))
            self.group.addButton(choice)
            self.buttons[value] = choice
            line.addWidget(choice)
        self.setSizePolicy(QSizePolicy.Policy.Maximum, QSizePolicy.Policy.Fixed)

    def set_short(self, on: bool) -> None:
        """Only the pictures: the name stays in the tip and for who listens to the screen."""
        beside = Qt.ToolButtonStyle.ToolButtonTextBesideIcon
        for each in self.buttons.values():
            each.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonIconOnly if on else beside)

    @property
    def value(self) -> str:
        return next((v for v, b in self.buttons.items() if b.isChecked()), "")


class Choice(QToolButton):
    """What is chosen, with an arrow that says there is more."""

    def __init__(self, tokens: Tokens, text: str, about: str) -> None:
        super().__init__()
        self.setProperty("role", "pick")
        self.setText(f"{text} ")
        self.setAccessibleName(f"{about}: {text}")
        self.setIcon(icons.icon("chevron-down", tokens.text_muted, 15))
        self.setIconSize(icons.size(15))
        self.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        self.setLayoutDirection(Qt.LayoutDirection.RightToLeft)  # the arrow goes after the words
        self.setCursor(Qt.CursorShape.PointingHandCursor)


def named(name: str, field: QWidget) -> QWidget:
    """``Por [Cabo | Wi-Fi]``: the word and the control stay together when the line breaks."""
    holder = QWidget()
    line = QHBoxLayout(holder)
    line.setContentsMargins(0, 0, 6, 0)
    line.setSpacing(8)
    word = label(name, "muted", wrap=False)
    word.setBuddy(field)
    line.addWidget(word)
    line.addWidget(field)
    return holder


class LineSwitch(QFrame):
    """A line of the charts: a click puts it there or takes it away, and its color is the one it
    has in all of them."""

    toggled = Signal()
    asked = Signal()
    """What else can be done with it."""

    def __init__(
        self, tokens: Tokens, name: str, count: int | None, *, on: bool, color: str = "",
        tip: str = "", menu: bool = True,
    ) -> None:  # fmt: skip
        super().__init__()
        self.on = on
        self.setProperty("role", "switch")
        self.setProperty("on", on)
        line = QHBoxLayout(self)
        line.setContentsMargins(12, 0, 2 if on and menu else 10, 0)
        line.setSpacing(0)
        mark = QLabel()
        mark.setFixedSize(12, 12)
        mark.setStyleSheet(
            f"background: {color}; border-radius: 6px;"
            if on
            else f"background: transparent; border: 2px solid {tokens.outline}; border-radius: 6px;"
        )
        line.addWidget(mark)
        self.name = QToolButton()
        self.name.setProperty("role", "chipName")
        self.name.setProperty("faded", not on)
        self.name.setCheckable(True)
        self.name.setChecked(on)
        self.name.setText(name if count is None else f"{name} · {textfmt.number(count, 0)}")
        self.name.setAccessibleName(name if count is None else f"{name}, {textfmt.runs(count)}")
        self.name.setToolTip(tip or (tr("Tirar do gráfico") if on else tr("Pôr no gráfico")))
        self.name.setCursor(Qt.CursorShape.PointingHandCursor)
        self.name.clicked.connect(self.toggled.emit)
        line.addWidget(self.name)
        if on and menu:
            more = QToolButton()
            more.setProperty("role", "chipCross")
            more.setIcon(icons.icon("ellipsis", tokens.text_muted, 14))
            more.setIconSize(icons.size(14))
            more.setAccessibleName(tr("O que fazer com {name}").format(name=name))
            more.setToolTip(tr("Nome, cor e mais"))
            more.setCursor(Qt.CursorShape.PointingHandCursor)
            more.clicked.connect(self.asked.emit)
            line.addWidget(more)
            self.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
            self.customContextMenuRequested.connect(self._right_click)

    def _right_click(self, _: QPoint) -> None:
        self.asked.emit()


__all__ = ["Choice", "LineSwitch", "Segments", "Tabs", "named"]
