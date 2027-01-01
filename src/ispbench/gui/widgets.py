"""Small building blocks shared by every screen."""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from functools import partial
from typing import Any

from PySide6.QtCore import (
    QEvent,
    QLocale,
    QObject,
    QPoint,
    QPointF,
    QRect,
    QSize,
    Qt,
    QTimer,
    Signal,
)
from PySide6.QtGui import (
    QAccessible,
    QAccessibleAnnouncementEvent,
    QColor,
    QFocusEvent,
    QFont,
    QPainter,
    QPaintEvent,
    QPalette,
    QPen,
    QResizeEvent,
    QShowEvent,
    QTextCharFormat,
    QWheelEvent,
)
from PySide6.QtWidgets import (
    QAbstractButton,
    QAbstractSpinBox,
    QBoxLayout,
    QButtonGroup,
    QCalendarWidget,
    QComboBox,
    QDateTimeEdit,
    QDialog,
    QDoubleSpinBox,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QLayout,
    QLayoutItem,
    QMenu,
    QProgressBar,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QStyle,
    QStyledItemDelegate,
    QStyleOptionComboBox,
    QStylePainter,
    QToolButton,
    QToolTip,
    QVBoxLayout,
    QWidget,
)
from shiboken6 import isValid

from ispbench import textfmt
from ispbench.analysis.verdicts import Level
from ispbench.gui import icons
from ispbench.gui.theme import LEVEL_SYMBOLS, Tokens, level_color
from ispbench.i18n import N_, language, tr

CONTENT_WIDTH = 1080
CARD_MARGINS = 46
"""What the two sides of a card take from the room of what is inside."""

HELP: dict[str, tuple[str, str]] = {
    "download": (
        N_("Download"),
        N_("Quanto a sua conexão recebe por segundo: é o que pesa para assistir e baixar."),
    ),
    "upload": (
        N_("Upload"),
        N_("Quanto a sua conexão envia por segundo: pesa em chamadas de vídeo e backups."),
    ),
    "latency": (
        N_("Latência (ping)"),
        N_("Tempo que um sinal leva para ir e voltar. Quanto menor, melhor."),
    ),
    "jitter": (
        N_("Jitter"),
        N_("O quanto esse tempo varia. Atrapalha chamadas de vídeo e jogos."),
    ),
    "stability": (
        N_("Estabilidade"),
        N_(
            "De 0 a 100, o quanto dá para contar com a conexão: junta perda, jitter, picos de "
            "latência, microcortes, constância do download e a porta do cabo. Metade da nota é a "
            "média deles e metade é o pior."
        ),
    ),
    "loss": (
        N_("Perda de pacotes"),
        N_("Dados que se perdem no caminho e precisam ser reenviados."),
    ),
    "bufferbloat": (
        N_("Bufferbloat"),
        N_(
            "Quanto a internet demora mais para responder quando alguém está baixando ou "
            "enviando algo. A nota vai de A (quase nada) a F (trava tudo)."
        ),
    ),
    "micro": (
        N_("Microcortes"),
        N_(
            "Momentos de um décimo de segundo ou mais em que nada chega. Uma página nem nota; uma "
            "chamada perde uma sílaba e um jogo dá um salto."
        ),
    ),
    "availability": (
        N_("Operadora no ar"),
        N_(
            "Quanto do tempo vigiado a operadora entregou internet. 99,9% em um mês são 43 "
            "minutos fora. Quedas do Wi-Fi ou do roteador não contam contra ela."
        ),
    ),
    "mbps": (
        N_("Mbps e MB/s"),
        N_(
            "O plano é em megabits (Mbps). Programas de download mostram megabytes (MB/s). "
            "1 MB/s = 8 Mbps."
        ),
    ),
    "gateway": (
        N_("Até o roteador"),
        N_("Tempo até o seu roteador. Se já é alto aqui, o problema está dentro de casa."),
    ),
    "isp_edge": (
        N_("Até a operadora"),
        N_("Tempo até o primeiro equipamento da operadora, logo depois do seu modem."),
    ),
    "dns": (
        N_("DNS"),
        N_(
            "O serviço que traduz o nome dos sites em endereços. Lento, as páginas demoram a "
            "começar."
        ),
    ),
}


class Combo(QComboBox):
    """The app's only combo box. It fixes what Qt's does badly with a style sheet:

    - the open list uses the list's colors. Qt paints it with the closed box's text color, which
      on the ink sidebar is white: white text on a white list;
    - there is an arrow, so it looks like something that opens;
    - a long text ends in "…", and the list opens wide enough to read every item;
    - scrolling the page with the mouse over it scrolls the page, not the value.

    ``on_dark``: it sits on the ink sidebar or on a hero card."""

    def __init__(self, *, on_dark: bool = False) -> None:
        super().__init__()
        self.setProperty("onDark", on_dark)
        self.setItemDelegate(QStyledItemDelegate(self))
        self.setCursor(Qt.CursorShape.PointingHandCursor)

    def sizeHint(self) -> QSize:  # noqa: N802 - Qt
        return super().sizeHint() + QSize(16, 0)  # Qt leaves no room for the arrow

    def minimumSizeHint(self) -> QSize:  # noqa: N802 - Qt
        """What does not fit ends in "…": a long item must not push the screen out."""
        size = super().minimumSizeHint()
        return QSize(min(size.width(), 200), size.height())

    def showPopup(self) -> None:  # noqa: N802 - Qt
        metrics = self.fontMetrics()
        texts = (metrics.horizontalAdvance(self.itemText(i)) for i in range(self.count()))
        self.view().setMinimumWidth(min(520, max([self.width(), *(w + 44 for w in texts)])))
        super().showPopup()

    def wheelEvent(self, event: QWheelEvent) -> None:  # noqa: N802 - Qt
        event.ignore()

    def paintEvent(self, event: QPaintEvent) -> None:  # noqa: N802 - Qt
        del event
        painter = QStylePainter(self)
        option = QStyleOptionComboBox()
        self.initStyleOption(option)
        painter.drawComplexControl(QStyle.ComplexControl.CC_ComboBox, option)
        field = self.style().subControlRect(
            QStyle.ComplexControl.CC_ComboBox,
            option,
            QStyle.SubControl.SC_ComboBoxEditField,
            self,
        )
        option.currentText = painter.fontMetrics().elidedText(
            option.currentText, Qt.TextElideMode.ElideRight, field.width() - 4
        )
        painter.drawControl(QStyle.ControlElement.CE_ComboBoxLabel, option)
        painter.end()
        _draw_chevron(self, option.palette.color(QPalette.ColorRole.ButtonText))


def _draw_chevron(widget: QWidget, color: QColor) -> None:
    """The arrow of something that opens, at its right end."""
    painter = QPainter(widget)
    pen = QPen(color, 1.6)
    pen.setCapStyle(Qt.PenCapStyle.RoundCap)
    pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    painter.setPen(pen)
    x, y = widget.width() - 17.0, widget.height() / 2
    painter.drawPolyline([QPointF(x - 4, y - 2), QPointF(x, y + 2), QPointF(x + 4, y - 2)])
    painter.end()


class DateBox(QDateTimeEdit):
    """A date and a time, to type or to pick in a calendar in the app's colors and language."""

    def __init__(self, tokens: Tokens) -> None:
        super().__init__()
        code = language()
        self.setLocale(QLocale(code))
        self.setDisplayFormat("dd/MM/yyyy  HH:mm" if code == "pt_BR" else "MMM d, yyyy  HH:mm")
        self.setCalendarPopup(True)
        self.setMinimumWidth(220)
        calendar = QCalendarWidget(self)
        calendar.setLocale(QLocale(code))
        calendar.setHorizontalHeaderFormat(
            QCalendarWidget.HorizontalHeaderFormat.SingleLetterDayNames
        )
        calendar.setVerticalHeaderFormat(QCalendarWidget.VerticalHeaderFormat.NoVerticalHeader)
        plain, muted = QTextCharFormat(), QTextCharFormat()
        plain.setForeground(QColor(tokens.text))
        muted.setForeground(QColor(tokens.text_muted))
        for day in Qt.DayOfWeek:  # Qt paints the weekend red, which here means a problem
            calendar.setWeekdayTextFormat(day, plain)
        calendar.setHeaderTextFormat(muted)
        for name, icon_name in (("prev", "chevron-left"), ("next", "chevron-right")):
            arrow = calendar.findChild(QToolButton, f"qt_calendar_{name}month")
            if arrow is not None:
                arrow.setIcon(icons.icon(icon_name, tokens.text, 18))
        self.setCalendarWidget(calendar)

    def wheelEvent(self, event: QWheelEvent) -> None:  # noqa: N802 - Qt
        event.ignore()

    def paintEvent(self, event: QPaintEvent) -> None:  # noqa: N802 - Qt
        super().paintEvent(event)
        _draw_chevron(self, self.palette().color(QPalette.ColorRole.Text))


class NameCombo(Combo):
    """For scenario names: keeps its width whatever the names, and the tooltip has the whole one."""

    def __init__(self, *, on_dark: bool = False) -> None:
        super().__init__(on_dark=on_dark)
        self.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.setMinimumContentsLength(12)
        self.currentIndexChanged.connect(lambda _: self.setToolTip(self.currentText()))


class SpeedBox(QDoubleSpinBox):
    """A plan speed in Mbps; 0 reads "não sei". A click selects the text, so typing replaces it
    (inside "não sei" Qt would refuse every digit)."""

    def __init__(self, name: str) -> None:
        super().__init__()
        self.setRange(0, 100_000)
        self.setDecimals(0)
        self.setSingleStep(50)
        self.setSuffix(" Mbps")
        self.setSpecialValueText(tr("não sei"))
        self.setButtonSymbols(QAbstractSpinBox.ButtonSymbols.NoButtons)
        self.setAccessibleName(name)
        self.setMinimumWidth(130)

    def focusInEvent(self, event: QFocusEvent) -> None:  # noqa: N802 - Qt
        super().focusInEvent(event)
        QTimer.singleShot(0, self, self.selectAll)

    def wheelEvent(self, event: QWheelEvent) -> None:  # noqa: N802 - Qt
        event.ignore()


def label(
    text: str = "",
    role: str | None = None,
    *,
    wrap: bool = True,
    rich: bool = False,
    selectable: bool = False,
) -> QLabel:
    widget = QLabel(text)
    widget.setWordWrap(wrap)
    widget.setTextFormat(Qt.TextFormat.RichText if rich else Qt.TextFormat.PlainText)
    if rich:
        widget.setOpenExternalLinks(True)
    if role:
        widget.setProperty("role", role)
    if selectable:
        widget.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
    return widget


class PathLabel(QLabel):
    """A folder's address. Where it does not fit, the middle of it gives way to "…"."""

    def __init__(self, path: str) -> None:
        super().__init__(path)
        self._path = path
        self.setProperty("role", "muted")
        self.setTextFormat(Qt.TextFormat.PlainText)
        self.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.setAccessibleName(path)
        self.setToolTip(path)

    def sizeHint(self) -> QSize:  # noqa: N802 - Qt
        width = self.fontMetrics().horizontalAdvance(self._path) + 4
        return QSize(width, super().sizeHint().height())

    def minimumSizeHint(self) -> QSize:  # noqa: N802 - Qt
        return QSize(min(120, self.sizeHint().width()), super().minimumSizeHint().height())

    def resizeEvent(self, event: QResizeEvent) -> None:  # noqa: N802 - Qt
        super().resizeEvent(event)
        middle = Qt.TextElideMode.ElideMiddle
        self.setText(self.fontMetrics().elidedText(self._path, middle, self.width()))


def tabular(widget: QLabel) -> QLabel:
    """Digits of equal width, so live numbers do not jump around (6.6)."""
    font = widget.font()
    font.setFeature(QFont.Tag("tnum"), 1)
    widget.setFont(font)
    return widget


def show_if(widget: QWidget, on: bool) -> None:
    """``setVisible`` for a widget that may not have its place yet. Shown right away, it would be a
    window of its own for a moment; not hidden, it comes up with the rest of the screen."""
    if on and widget.parentWidget() is None:
        widget.setAttribute(Qt.WidgetAttribute.WA_WState_ExplicitShowHide, False)
    else:
        widget.setVisible(on)


def set_role(widget: QWidget, role: str) -> None:
    widget.setProperty("role", role)
    style = widget.style()
    style.unpolish(widget)
    style.polish(widget)


def button(
    text: str,
    kind: str | None = None,
    *,
    on_click: Callable[[], object] | None = None,
    icon_name: str | None = None,
    tokens: Tokens | None = None,
) -> QPushButton:
    widget = QPushButton(text)
    widget.setAccessibleName(text)
    widget.setCursor(Qt.CursorShape.PointingHandCursor)
    if kind:
        widget.setProperty("kind", kind)
    if icon_name and tokens is not None:
        color = tokens.accent_text if kind == "primary" else tokens.text
        if kind == "danger":
            color = tokens.error
        widget.setIcon(icons.icon(icon_name, color, 16))
        if text:
            widget.setText(f" {text}")  # Qt glues the icon to the text
    if on_click is not None:
        widget.clicked.connect(lambda: on_click())
    return widget


class TitleButton(QPushButton):
    """The title of a screen that opens a list of others."""

    def __init__(self, on_click: Callable[[], object]) -> None:
        super().__init__()
        self.setProperty("kind", "title")
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.clicked.connect(lambda: on_click())

    def paintEvent(self, event: QPaintEvent) -> None:  # noqa: N802 - Qt
        super().paintEvent(event)
        _draw_chevron(self, self.palette().color(QPalette.ColorRole.PlaceholderText))


def more(menu: QMenu, name: str, tokens: Tokens) -> QToolButton:
    """The "Mais" button at the end of a card's actions, with ``menu``."""
    widget = QToolButton()
    widget.setText(tr("Mais"))
    widget.setAccessibleName(name)
    widget.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
    widget.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextOnly)
    widget.setCursor(Qt.CursorShape.PointingHandCursor)
    widget.setStyleSheet(
        f"QToolButton {{ border: 1px solid {tokens.border}; border-radius: 10px;"
        f" padding: 7px 14px; font-weight: 600; background: {tokens.surface}; }}"
        f"QToolButton:focus {{ border: 2px solid {tokens.text}; }}"
        "QToolButton::menu-indicator { image: none; }"
    )
    menu.setParent(widget, menu.windowFlags())
    widget.setMenu(menu)
    return widget


def dots(menu: QMenu, name: str, tokens: Tokens, *, on_dark: bool = False) -> QToolButton:
    """Three dots with what is rarely wanted, for a place where "Mais" would call for attention."""
    widget = QToolButton()
    color = tokens.sidebar_muted if on_dark else tokens.text_muted
    widget.setIcon(icons.icon("ellipsis", color, 18))
    widget.setIconSize(icons.size(18))
    widget.setAccessibleName(name)
    widget.setToolTip(name)
    widget.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
    widget.setCursor(Qt.CursorShape.PointingHandCursor)
    widget.setProperty("role", "dots")
    menu.setParent(widget, menu.windowFlags())
    widget.setMenu(menu)
    return widget


def announce(widget: QWidget, text: str) -> None:
    """Said by the screen reader, wherever the focus is: what sighted people notice by itself."""
    if text and QAccessible.isActive():
        QAccessible.updateAccessibility(QAccessibleAnnouncementEvent(widget, text))


class Link(QToolButton):
    """As wide as its words: Qt adds a space at each side, and they would not line up with the
    text above and below."""

    def sizeHint(self) -> QSize:  # noqa: N802 - Qt
        size = super().sizeHint()
        if self.text() and self.icon().isNull() and self.menu() is None:
            size.setWidth(size.width() - 2 * self.fontMetrics().horizontalAdvance(" "))
        return size

    def minimumSizeHint(self) -> QSize:  # noqa: N802 - Qt
        return self.sizeHint()


def link(text: str, on_click: Callable[[], object]) -> QToolButton:
    widget = Link()
    widget.setText(text)
    widget.setProperty("role", "link")
    widget.setCursor(Qt.CursorShape.PointingHandCursor)
    widget.clicked.connect(lambda: on_click())
    return widget


class HeroFrame(QFrame):
    """The ink card at the top of a screen, with the banner's dots on its right edge (never
    behind numbers someone has to read)."""

    def __init__(self, tokens: Tokens, *, strip: int = 190) -> None:
        super().__init__()
        from ispbench.gui.charts import DotField

        self.setProperty("role", "hero")
        self.strip = strip
        self.field = DotField(tokens, self)
        self.field.lower()

    def resizeEvent(self, event: QResizeEvent) -> None:  # noqa: N802 - Qt
        super().resizeEvent(event)
        width = min(self.strip, self.width() // 4)
        self.field.setGeometry(self.width() - width, 0, width, self.height())


class MediumPicker(QFrame):
    """``Tudo | Só cabo | Só Wi-Fi``, with how many runs each has: the same on every screen with
    numbers, always in sight, because it changes what they say."""

    chosen = Signal(str)
    """``ethernet``, ``wifi`` or nothing."""

    def __init__(self, tokens: Tokens) -> None:
        super().__init__()
        self.setProperty("role", "segments")
        self.setAccessibleName(tr("Medições por cabo, por Wi-Fi ou todas"))
        line = QHBoxLayout(self)
        line.setContentsMargins(3, 3, 3, 3)
        line.setSpacing(2)
        self.group = QButtonGroup(self)
        self.buttons: dict[str, QToolButton] = {}
        for value, name, icon_name in (
            ("", N_("Tudo"), None),
            ("ethernet", N_("Só cabo"), "ethernet-port"),
            ("wifi", N_("Só Wi-Fi"), "wifi"),
        ):
            choice = QToolButton()
            choice.setProperty("role", "segment")
            choice.setCheckable(True)
            choice.setCursor(Qt.CursorShape.PointingHandCursor)
            if icon_name:
                choice.setIcon(
                    icons.icon(icon_name, tokens.text_muted, 15, active=tokens.accent_text)
                )
                choice.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
            choice.setProperty("name", name)
            choice.clicked.connect(partial(self.chosen.emit, value))
            self.group.addButton(choice)
            self.buttons[value] = choice
            line.addWidget(choice)
        self.setSizePolicy(QSizePolicy.Policy.Maximum, QSizePolicy.Policy.Fixed)
        self.show_counts({})

    @property
    def value(self) -> str:
        return next((v for v, b in self.buttons.items() if b.isChecked()), "")

    def select(self, value: str) -> None:
        """Mark one without telling anybody."""
        self.buttons.get(value, self.buttons[""]).setChecked(True)

    def show_counts(self, counts: Mapping[Any, int]) -> None:
        for value, choice in self.buttons.items():
            name = tr(str(choice.property("name")))
            count = counts.get(value or None)
            text = name if count is None else f"{name} · {textfmt.number(count, 0)}"
            choice.setText(f" {text}" if value else text)  # Qt glues the icon to the text
            choice.setAccessibleName(text)


class ChoiceTile(QPushButton):
    """A button with a name, a number and its details: one of a few, the chosen one marked."""

    def __init__(
        self,
        title: str,
        value: str,
        detail: str,
        *,
        share: float | None = None,
        facts: Sequence[tuple[str, str]] = (),
    ) -> None:
        super().__init__()
        self.setCheckable(True)
        self.setProperty("role", "choice")
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        body = QVBoxLayout(self)
        body.setContentsMargins(18, 14, 18, 14)
        body.setSpacing(2)
        body.addWidget(label(title, "label"))
        body.addWidget(tabular(label(value, "value" if facts else "value-small", wrap=False)))
        if share is not None:
            bar = QProgressBar()
            bar.setRange(0, 1000)
            bar.setValue(round(1000 * share))
            bar.setTextVisible(False)
            body.addSpacing(6)
            body.addWidget(bar)
            body.addSpacing(4)
        body.addWidget(label(detail, "small"))
        if facts:
            body.addSpacing(8)
            columns = grid(2, 14)
            columns.setVerticalSpacing(8)
            for index, (name, text) in enumerate(facts):
                pair = column(
                    label(name, "small"), tabular(label(text, "value-small", wrap=False)), spacing=0
                )
                columns.addLayout(pair, index // 2, index % 2)
            body.addLayout(columns)
        body.addStretch(1)
        for child in self.findChildren(QWidget):
            child.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
            child.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        spoken = [title, value, detail, *(f"{name}: {text}" for name, text in facts)]
        self.setAccessibleName(". ".join(part for part in spoken if part))
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Minimum)

    def sizeHint(self) -> QSize:  # noqa: N802 - Qt
        return self.minimumSizeHint()

    def minimumSizeHint(self) -> QSize:  # noqa: N802 - Qt
        inner = self.layout()
        return super().minimumSizeHint() if inner is None else inner.minimumSize()


class Card(QFrame):
    def __init__(
        self, role: str = "card", *, margins: tuple[int, int, int, int] = (20, 18, 20, 18)
    ) -> None:
        super().__init__()
        self.setProperty("role", role)
        self.body = QVBoxLayout(self)
        self.body.setContentsMargins(*margins)
        self.body.setSpacing(10)

    def add(self, item: QWidget | QLayout, stretch: int = 0) -> None:
        if isinstance(item, QLayout):
            self.body.addLayout(item, stretch)
        else:
            self.body.addWidget(item, stretch)


def hline() -> QFrame:
    line = QFrame()
    line.setProperty("role", "line")
    line.setFixedHeight(1)
    return line


def row(*items: QWidget | QLayout | int | None, spacing: int = 10) -> QHBoxLayout:
    """A horizontal row; an ``int`` is a stretch, ``None`` a flexible gap."""
    layout = QHBoxLayout()
    layout.setContentsMargins(0, 0, 0, 0)
    layout.setSpacing(spacing)
    for item in items:
        if item is None:
            layout.addStretch(1)
        elif isinstance(item, int):
            layout.addStretch(item)
        elif isinstance(item, QLayout):
            layout.addLayout(item)
        else:
            layout.addWidget(item)
    return layout


def titled(heading: QLabel, beside: QWidget) -> QHBoxLayout:
    """The heading has all the room the other leaves, and only breaks when it needs to."""
    line = row(heading, beside)
    line.setStretch(0, 1)
    return line


def column(*items: QWidget | QLayout | None, spacing: int = 6) -> QVBoxLayout:
    layout = QVBoxLayout()
    layout.setContentsMargins(0, 0, 0, 0)
    layout.setSpacing(spacing)
    for item in items:
        if item is None:
            layout.addStretch(1)
        elif isinstance(item, QLayout):
            layout.addLayout(item)
        else:
            layout.addWidget(item)
    return layout


class HelpButton(QToolButton):
    """The "o que é isso?" next to each technical term (6.1, rule 3)."""

    SIDE = 21

    def __init__(self, key: str, tokens: Tokens) -> None:
        super().__init__()
        title, text = HELP[key]
        self._text = f"<b>{tr(title)}</b><br>{tr(text)}"
        self.setProperty("role", "help")
        self.setIcon(icons.icon("circle-question-mark", tokens.text_muted, 16))
        self.setIconSize(icons.size(16))
        self.setCursor(Qt.CursorShape.WhatsThisCursor)
        self.setToolTip(self._text)
        self.setAccessibleName(tr("O que é {term}?").format(term=tr(title)))
        self.setAccessibleDescription(tr(text))
        self.clicked.connect(self._show)

    def _show(self) -> None:
        QToolTip.showText(self.mapToGlobal(QPoint(0, self.height())), self._text, self)


class MetricTile(Card):
    """A number with its name, a line of context and its "o que é isso?"."""

    def __init__(
        self,
        name: str,
        value: str,
        detail: str = "",
        *,
        tokens: Tokens,
        help_key: str | None = None,
    ) -> None:
        super().__init__(margins=(16, 14, 16, 14))
        self.body.setSpacing(4)
        head = QHBoxLayout()
        head.setSpacing(4)
        named = label(name, "label", wrap=False)
        named.setMinimumHeight(HelpButton.SIDE)  # with or without it, the numbers line up
        head.addWidget(named)
        if help_key:
            head.addWidget(HelpButton(help_key, tokens))
        head.addStretch(1)
        self.add(head)
        self.value = tabular(label(value, "value", wrap=False))
        self.add(self.value)
        self.detail = label(detail, "small")
        self.add(self.detail)
        if not detail:
            self.detail.hide()
        self.body.addStretch(1)  # numbers side by side stay on the same line
        self._said = f"{name}: {value}. {detail}".strip()
        self.setAccessibleName(self._said)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)

    def set_usual(self, strip: QWidget, text: str) -> None:
        """Where the number is among the usual ones, and which they are."""
        self.body.addSpacing(2)
        self.add(strip)
        self.usual = label(text, "small")
        self.add(self.usual)
        self.setAccessibleName(f"{self._said} {strip.accessibleName()}")


class LeaderTile(QPushButton):
    """Who is ahead in a number, by how much, and whether that is for sure. A click shows where it
    comes from."""

    def __init__(
        self, title: str, value: str, name: str, color: str, detail: str, *, sure: bool = True
    ) -> None:
        super().__init__()
        self.setProperty("role", "leader")
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        body = QVBoxLayout(self)
        body.setContentsMargins(16, 12, 14, 12)
        body.setSpacing(3)
        body.addWidget(label(title, "label", wrap=False))
        self.value = tabular(label(value, "number", wrap=False))
        body.addWidget(self.value)
        if name:
            mark = QLabel()
            mark.setFixedSize(10, 10)
            fill = color if sure else "transparent"
            mark.setStyleSheet(
                f"background: {fill}; border: 2px solid {color}; border-radius: 5px;"
            )
            who = label(name, "strong", wrap=False)
            who.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
            who.setToolTip(name)
            line = row(mark, who, spacing=7)
            line.setStretch(1, 1)
            body.addLayout(line)
        if detail:
            body.addWidget(label(detail, "small"))
        body.addStretch(1)
        self.setAccessibleName(". ".join(part for part in (title, value, name, detail) if part))
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
        for child in self.findChildren(QLabel):
            child.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)

    def sizeHint(self) -> QSize:  # noqa: N802 - Qt
        layout = self.layout()
        return layout.sizeHint() if layout is not None else super().sizeHint()

    def minimumSizeHint(self) -> QSize:  # noqa: N802 - Qt
        layout = self.layout()
        return layout.minimumSize() if layout is not None else super().minimumSizeHint()


def level_badge(level: Level | None, tokens: Tokens) -> QLabel:
    """``● Ótimo`` in the level's color: shape, word and color together."""
    color = level_color(tokens, level)
    if level is None:
        text = tr("Sem dados")
        symbol = "-"
    else:
        text = level.label
        symbol = LEVEL_SYMBOLS[level]
    widget = label(
        f"<span style='color:{color}; font-size:15px'>{symbol}</span>&nbsp;"
        f"<span style='color:{color}; font-weight:700'>{text}</span>",
        rich=True,
        wrap=False,
    )
    widget.setAccessibleName(text)
    return widget


class Page(QScrollArea):
    """A screen: content of readable width, centered, scrolling when the window is small."""

    def __init__(self, width: int = CONTENT_WIDTH) -> None:
        super().__init__()
        self.most = width
        self.setObjectName("pageScroll")
        self.setWidgetResizable(True)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        holder = QWidget()
        holder.setObjectName("page")
        outer = QHBoxLayout(holder)
        outer.setContentsMargins(36, 32, 36, 36)
        outer.addStretch(0)
        self.content = QWidget()
        self.content.setMaximumWidth(width)
        self.content.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
        outer.addWidget(self.content, 1)
        outer.addStretch(0)
        self.body = QVBoxLayout(self.content)
        self.body.setContentsMargins(0, 0, 0, 0)
        self.body.setSpacing(20)
        self.setWidget(holder)
        self._fits: list[tuple[QObject, Callable[[int], None]]] = []
        self._settled = QTimer(self, singleShot=True, interval=0)
        self._settled.timeout.connect(self._arrange_again)

    def add(self, item: QWidget | QLayout, stretch: int = 0) -> None:
        if isinstance(item, QLayout):
            self.body.addLayout(item, stretch)
        else:
            self.body.addWidget(item, stretch)

    def clear(self) -> None:
        self._fits.clear()
        clear_layout(self.body)

    def fit(self, part: QObject, arrange: Callable[[int], None]) -> None:
        """``arrange`` is told the room there is, now and whenever it changes, to put the parts of
        the screen side by side or one below the other. Nothing here scrolls sideways: what does
        not fit is cut. ``part`` is what it arranges: when it goes, so does this."""
        self._fits.append((part, arrange))
        arrange(self._room())
        self._settled.start()  # a part only knows its real width once it is on the screen

    def flow(self, cards: Sequence[QWidget], *, most: int, spacing: int = 12) -> QGridLayout:
        """The cards in as many columns as their words leave room for."""
        layout = grid(most, spacing)

        def arrange(room: int) -> None:
            widest = max((least_width(card) for card in cards), default=0)
            columns = max(1, min(most, (room + spacing) // max(1, widest + spacing)))
            alone = len(cards) % columns == 1
            even = len(cards) % columns != 0 and len(cards) % max(1, columns - 1) == 0
            if columns > 2 and (alone or even):
                columns -= 1  # one alone on the last line looks like a mistake; 3 + 3 beats 4 + 2
            for index, card in enumerate(cards):
                layout.addWidget(card, index // columns, index % columns)
            for index in range(most):
                layout.setColumnStretch(index, 1 if index < columns else 0)

        self.fit(layout, arrange)
        return layout

    def fold(self, line: QBoxLayout, *, inside: int = 0) -> QBoxLayout:
        """``line`` side by side, or one below the other when its words need more room.
        ``inside``: what the margins of the card that holds it take."""
        across = line.direction()

        def arrange(room: int) -> None:
            widths = [least_width(line.itemAt(i)) for i in range(line.count())]
            needed = sum(w + line.spacing() for w in widths if w)
            fits = needed <= room - inside + line.spacing()
            line.setDirection(across if fits else QBoxLayout.Direction.TopToBottom)
            for index in range(line.count()):
                item = line.itemAt(index)
                if item is not None and isinstance(item.widget(), QAbstractButton):
                    # Below one another they keep their size, instead of filling the line.
                    item.setAlignment(Qt.AlignmentFlag(0) if fits else Qt.AlignmentFlag.AlignLeft)

        self.fit(line, arrange)
        return line

    def _room(self) -> int:
        margins = self.widget().layout().contentsMargins()  # type: ignore[union-attr]
        room = self.viewport().width() - margins.left() - margins.right()
        return min(self.most, room)

    def _arrange_again(self) -> None:
        # A piece of a screen may be drawn again by itself, and take its layout along. Until Qt
        # throws it away it is still there, but out of the screen: putting the old cards back in it
        # would leave it with cards that are gone, and the app would fall when it goes too.
        self._fits = [
            (part, arrange) for part, arrange in self._fits
            if isValid(part) and not (isinstance(part, QLayout) and part.parent() is None)
        ]  # fmt: skip
        for _, arrange in self._fits:
            arrange(self._room())

    def resizeEvent(self, event: QResizeEvent) -> None:  # noqa: N802 - Qt
        self._arrange_again()
        super().resizeEvent(event)


SCREEN_EDGE = 72
"""What the panel of the desktop and the title of a window take from the screen."""


def within_screen(window: QWidget, width: int, height: int) -> None:
    """The size a window asks for, or what the screen has. A bigger one is cut by the system, and
    a shorter one squeezes what is inside."""
    screen = window.screen().availableGeometry()
    window.resize(min(width, screen.width() - 24), min(height, screen.height() - SCREEN_EDGE))


def line_while_more(area: QScrollArea) -> QFrame:
    """Between what scrolls and the buttons under it, while there is something below to see."""
    line, bar = hline(), area.verticalScrollBar()
    line.hide()

    def say(*_: object) -> None:
        if isValid(line):
            line.setVisible(bar.value() < bar.maximum())

    bar.valueChanged.connect(say)
    bar.rangeChanged.connect(say)
    return line


class Sheet(QDialog):
    """A window to fill in or to answer. The words are never squeezed or cut: it is as tall as they
    ask for, and where the screen is not, they scroll and the buttons stay in sight.

    What it shows goes in ``body``; the buttons, in ``foot``."""

    def __init__(
        self, parent: QWidget | None, title: str, *, width: int = 520, level: str = "h2",
        heading: str | None = None, spacing: int = 14,
    ) -> None:  # fmt: skip
        """``heading``: what is written on top when it is not the title; empty for nothing."""
        super().__init__(parent)
        self.setWindowTitle(title)
        self._wide = width
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)
        self.area = QScrollArea()
        self.area.setObjectName("plainScroll")
        self.area.setWidgetResizable(True)
        self.area.setFrameShape(QFrame.Shape.NoFrame)
        self.area.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.area.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.holder = QWidget()
        self.body = QVBoxLayout(self.holder)
        self.body.setContentsMargins(24, 22, 24, 8)
        self.body.setSpacing(spacing)
        self.area.setWidget(self.holder)
        outer.addWidget(self.area, 1)
        outer.addWidget(line_while_more(self.area))
        self.foot = QHBoxLayout()
        self.foot.setContentsMargins(24, 10, 24, 18)
        self.foot.setSpacing(10)
        outer.addLayout(self.foot)
        text = title if heading is None else heading
        if text:
            self.body.addWidget(label(text, level))
        self.holder.installEventFilter(self)
        self._fitting = False

    def buttons(self, *items: QWidget | None) -> None:
        for item in items:
            if item is None:
                self.foot.addStretch(1)
            else:
                self.foot.addWidget(item)

    def fit(self) -> None:
        """As tall as the words need now: the notes that come and go change it."""
        if self._fitting:
            return
        self._fitting = True
        try:
            self.ensurePolished()
            screen = self.screen().availableGeometry()
            most = screen.height() - SCREEN_EDGE
            foot = self.foot.minimumSize().height()
            width = max(self._wide, self.foot.minimumSize().width(), self.minimumWidth())
            width = min(max(width, self.width() if self.isVisible() else 0), screen.width() - 24)
            self.body.activate()
            needed = self.body.totalHeightForWidth(width)
            if needed + foot > most:  # the bar on the side takes its part
                needed = self.body.totalHeightForWidth(width - self._bar())
            self.holder.setMinimumHeight(needed)
            self.setMinimumSize(min(width, self._wide), min(needed + foot, most, 320))
            wanted = min(needed + foot, most)
            if not self.isVisible() or wanted > self.height():
                self.resize(width, wanted)
        finally:
            self._fitting = False

    def _bar(self) -> int:
        return self.area.verticalScrollBar().sizeHint().width()

    def eventFilter(self, watched: QObject, event: QEvent) -> bool:  # noqa: N802 - Qt
        if watched is self.holder and event.type() is QEvent.Type.LayoutRequest:
            self.fit()
        return super().eventFilter(watched, event)

    def resizeEvent(self, event: QResizeEvent) -> None:  # noqa: N802 - Qt
        super().resizeEvent(event)
        if not self._fitting and self.isVisible():
            # Narrower, the words take more lines; wider, fewer.
            self.holder.setMinimumHeight(
                self.body.totalHeightForWidth(self.area.viewport().width())
            )

    def showEvent(self, event: QShowEvent) -> None:  # noqa: N802 - Qt
        self.fit()
        super().showEvent(event)


def header(title: str, subtitle: str = "", *actions: QWidget) -> QHBoxLayout:
    titles = QVBoxLayout()
    titles.setSpacing(4)
    heading = label(title, "h2")
    heading.setAccessibleName(title)
    titles.addWidget(heading)
    if subtitle:
        titles.addWidget(label(subtitle, "muted"))
    layout = QHBoxLayout()
    layout.setSpacing(10)
    layout.addLayout(titles, 1)
    for action in actions:
        layout.addWidget(action, 0, Qt.AlignmentFlag.AlignBottom)
    return layout


def nothing_yet(icon_name: str, text: str, tokens: Tokens) -> QWidget:
    """In the middle of a list that is still empty."""
    holder = QWidget()
    picture = QLabel()
    picture.setPixmap(icons.pixmap(icon_name, tokens.text_muted, 32, stroke=1.5))
    picture.setAlignment(Qt.AlignmentFlag.AlignHCenter)
    words = label(text, "muted")
    words.setAlignment(Qt.AlignmentFlag.AlignHCenter)
    lines = column(None, picture, words, None, spacing=12)
    lines.setContentsMargins(40, 0, 40, 16)
    holder.setLayout(lines)
    return holder


def empty_state(
    icon_name: str,
    title: str,
    text: str,
    tokens: Tokens,
    action: QPushButton | None = None,
) -> Card:
    card = Card(margins=(32, 36, 32, 36))
    card.body.setSpacing(10)
    picture = QLabel()
    picture.setPixmap(icons.pixmap(icon_name, tokens.text_muted, 36, stroke=1.5))
    picture.setAlignment(Qt.AlignmentFlag.AlignHCenter)
    card.add(picture)
    heading = label(title, "h3")
    heading.setAlignment(Qt.AlignmentFlag.AlignHCenter)
    card.add(heading)
    body = label(text, "muted")
    body.setAlignment(Qt.AlignmentFlag.AlignHCenter)
    card.add(body)
    if action is not None:
        holder = QHBoxLayout()
        holder.addStretch(1)
        holder.addWidget(action)
        holder.addStretch(1)
        card.add(holder)
    return card


class Flow(QLayout):
    """One beside the other, going on to the next line where they do not fit, like words."""

    def __init__(self, spacing: int = 8) -> None:
        super().__init__()
        self._items: list[QLayoutItem] = []
        self.setSpacing(spacing)
        self.setContentsMargins(0, 0, 0, 0)

    def addItem(self, item: QLayoutItem) -> None:  # noqa: N802 - Qt
        self._items.append(item)

    def count(self) -> int:
        return len(self._items)

    def itemAt(self, index: int) -> QLayoutItem | None:  # noqa: N802
        return self._items[index] if 0 <= index < len(self._items) else None

    def takeAt(self, index: int) -> QLayoutItem | None:  # noqa: N802
        return self._items.pop(index) if 0 <= index < len(self._items) else None

    def show_only(self, widgets: Sequence[QWidget]) -> None:
        """These, in this order. The ones that stay are not touched, so the one being used keeps
        the focus and a list open under it stays open; the others go away."""
        for item in list(self._items):
            gone = item.widget()
            if gone is not None and gone not in widgets:
                self.removeWidget(gone)
                gone.hide()
                gone.deleteLater()
        for widget in widgets:
            if self.indexOf(widget) < 0:
                self.addWidget(widget)
        places = {id(widget): place for place, widget in enumerate(widgets)}
        self._items.sort(key=lambda i: places.get(id(i.widget()), 0))
        self.invalidate()

    def expandingDirections(self) -> Qt.Orientation:  # noqa: N802 - Qt
        return Qt.Orientation(0)

    def hasHeightForWidth(self) -> bool:  # noqa: N802 - Qt
        return True

    def heightForWidth(self, width: int) -> int:  # noqa: N802 - Qt
        return self._place(QRect(0, 0, width, 0), move=False)

    def setGeometry(self, rect: QRect) -> None:  # noqa: N802 - Qt
        super().setGeometry(rect)
        self._place(rect, move=True)

    def sizeHint(self) -> QSize:  # noqa: N802 - Qt
        return self.minimumSize()

    def minimumSize(self) -> QSize:  # noqa: N802 - Qt
        """The widest of them: the others go to other lines."""
        sizes = [i.minimumSize() for i in self._items if not i.isEmpty()]
        return QSize(max((s.width() for s in sizes), default=0),
                     max((s.height() for s in sizes), default=0))  # fmt: skip

    def _place(self, rect: QRect, *, move: bool) -> int:
        lines: list[list[tuple[QLayoutItem, QSize]]] = [[]]
        used = 0
        for item in self._items:
            if item.isEmpty():
                continue
            size = item.sizeHint()
            size.setWidth(min(size.width(), max(rect.width(), item.minimumSize().width())))
            if lines[-1] and used + size.width() > rect.width():
                lines.append([])
                used = 0
            lines[-1].append((item, size))
            used += size.width() + self.spacing()
        y = rect.y()
        for line in lines:
            high = max((s.height() for _, s in line), default=0)
            x = rect.x()
            for item, size in line:
                if move:
                    top = y + (high - size.height()) // 2
                    item.setGeometry(QRect(QPoint(x, top), size))
                x += size.width() + self.spacing()
            y += high + (self.spacing() if high else 0)
        return max(0, y - rect.y() - self.spacing())


def grid(columns: int, spacing: int = 12) -> QGridLayout:
    layout = QGridLayout()
    layout.setContentsMargins(0, 0, 0, 0)
    layout.setHorizontalSpacing(spacing)
    layout.setVerticalSpacing(spacing)
    for index in range(columns):
        layout.setColumnStretch(index, 1)
    return layout


def least_width(item: QWidget | QLayoutItem | None) -> int:
    """The width ``item`` needs now. Qt keeps the last answer of the layouts inside it until the
    next time it draws, which is late for deciding what goes beside what."""
    if item is None or (isinstance(item, QLayoutItem) and item.isEmpty()):
        return 0
    layout = item.layout()
    if layout is None and isinstance(item, QLayoutItem) and (widget := item.widget()) is not None:
        layout = widget.layout()
    if layout is not None:
        for index in range(layout.count()):
            least_width(layout.itemAt(index))
        layout.invalidate()
    size = item.minimumSizeHint() if isinstance(item, QWidget) else item.minimumSize()
    return size.width()


def clear_layout(layout: QLayout) -> None:
    while layout.count():
        item = layout.takeAt(0)
        if item is None:
            break
        widget = item.widget()
        if widget is not None:
            # Hidden on purpose: Qt may still have it in line to be shown, and it would come up as
            # a window of its own.
            widget.hide()
            widget.setParent(None)
            widget.deleteLater()
        else:
            inner = item.layout()
            if inner is not None:
                clear_layout(inner)
                # Or it would outlive its cards, and a page would go on arranging them (Page.fit).
                inner.deleteLater()


__all__ = [
    "HELP",
    "Card",
    "Combo",
    "HelpButton",
    "HeroFrame",
    "MetricTile",
    "NameCombo",
    "Page",
    "PathLabel",
    "SpeedBox",
    "button",
    "clear_layout",
    "column",
    "empty_state",
    "grid",
    "header",
    "hline",
    "label",
    "least_width",
    "level_badge",
    "link",
    "more",
    "row",
    "set_role",
    "tabular",
    "titled",
]
