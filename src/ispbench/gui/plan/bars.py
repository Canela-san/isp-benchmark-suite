"""What is around the drawing: the home and its floors above, the tools at the left, and below it
where the pointer is, what helps the hand, and how close the drawing is."""

from __future__ import annotations

from collections.abc import Callable, Sequence
from functools import partial

from PySide6.QtCore import QPoint, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QResizeEvent
from PySide6.QtWidgets import (
    QButtonGroup,
    QFrame,
    QHBoxLayout,
    QMenu,
    QSizePolicy,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from ispbench.domain import FloorPlan
from ispbench.domain.floorplan import Floor
from ispbench.domain.plan_measures import STEPS
from ispbench.gui import icons
from ispbench.gui.lines_bar import Segments
from ispbench.gui.plan import names
from ispbench.gui.plan.draft import AUTO, Keys
from ispbench.gui.plan.drawing import length_text
from ispbench.gui.plan.map_panel import round_icon
from ispbench.gui.theme import Tokens
from ispbench.gui.widgets import Combo, button, dots, label, tabular
from ispbench.i18n import tr, trn

MOST_TABS = 5
LETTERS = {
    "select": "V", "hand": "H", "wall": "P", "room": "C", "door": "D", "window": "J",
    "ruler": "M", "device": "R", "text": "T", "thing": "F",
    "floor": "B",
}  # fmt: skip


class ElidedTitle(QToolButton):
    """The name of the home, that opens what can be done with it; "…" where it does not fit."""

    def __init__(self) -> None:
        super().__init__()
        self.setProperty("role", "homeName")
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Fixed)
        self._name = ""

    def show_name(self, name: str) -> None:
        self._name = name
        self.setToolTip(name)
        self.setAccessibleName(tr("Casa {name}. Mudar o nome").format(name=name))
        self.updateGeometry()
        self._elide()

    def sizeHint(self) -> QSize:  # noqa: N802 - Qt
        wide = self.fontMetrics().horizontalAdvance(self._name) + 24
        return QSize(min(wide, 300), super().sizeHint().height())

    def minimumSizeHint(self) -> QSize:  # noqa: N802 - Qt
        return QSize(min(64, self.sizeHint().width()), super().minimumSizeHint().height())

    def resizeEvent(self, event: QResizeEvent) -> None:  # noqa: N802 - Qt
        super().resizeEvent(event)
        self._elide()

    def _elide(self) -> None:
        room = max(20, self.width() - 20)
        self.setText(self.fontMetrics().elidedText(self._name, Qt.TextElideMode.ElideRight, room))


class TopBar(QFrame):
    renamed = Signal()
    floor_wanted = Signal(str)
    floor_added = Signal()
    floor_menu = Signal(str, QPoint)
    mode_wanted = Signal(str)
    """``plan``, ``map`` or ``sim``."""
    show_wanted = Signal()
    backdrop_wanted = Signal()
    model_wanted = Signal()
    """The home in three dimensions."""
    undo = Signal()
    redo = Signal()

    def __init__(self, tokens: Tokens, menu: QMenu) -> None:
        super().__init__()
        self.tokens = tokens
        self.setObjectName("planBar")
        self.name = ElidedTitle()
        self.name.clicked.connect(self.renamed.emit)
        self.tabs = QFrame()
        self.tabs.setAccessibleName(tr("Andares"))
        self._tabs = QHBoxLayout(self.tabs)
        self._tabs.setContentsMargins(0, 0, 0, 0)
        self._tabs.setSpacing(2)
        self.group = QButtonGroup(self)
        self.mode = Segments(
            tokens, tr("Planta, mapa ou simulação"),
            [("plan", tr("Planta"), "pen-line"), ("map", tr("Mapa"), "map"),
             ("sim", tr("Simular"), "radio-tower")], "map",
        )  # fmt: skip
        self.mode.chosen.connect(self.mode_wanted.emit)
        self.mode.buttons["plan"].setToolTip(tr("Desenhar as paredes, as portas e os móveis"))
        self.mode.buttons["map"].setToolTip(tr("O que foi medido em cada lugar da casa"))
        self.mode.buttons["sim"].setToolTip(
            tr("Como o Wi-Fi se espalha pela casa, e como ficaria com o roteador em outro lugar")
        )
        self.backdrop = self._button("image", tr("Planta de fundo"), self.backdrop_wanted.emit)
        self.show_button = self._button("eye", tr("Mostrar"), self.show_wanted.emit)
        self.undo_button = round_icon(tokens, "undo-2", tr("Desfazer (Ctrl+Z)"), self.undo.emit)
        self.redo_button = round_icon(tokens, "redo-2", tr("Refazer (Ctrl+Shift+Z)"),
                                      self.redo.emit)  # fmt: skip
        self.model = round_icon(tokens, "box", tr("Ver a casa em 3D"), self.model_wanted.emit)
        self.more = dots(menu, tr("Mais ações para o mapa"), tokens)
        self.done = button(tr("Pronto"), "primary", icon_name="check", tokens=tokens,
                           on_click=partial(self.mode_wanted.emit, "map"))  # fmt: skip
        # The size of what was just made is only right after it gets the style of the app.
        self._settled = QTimer(self, singleShot=True, interval=0)
        self._settled.timeout.connect(self._fit)
        line = QHBoxLayout(self)
        line.setContentsMargins(12, 10, 12, 10)
        line.setSpacing(6)
        line.addWidget(self.name)
        line.addWidget(self.tabs)
        line.addStretch(1)
        line.addWidget(self.mode)
        line.addStretch(1)
        for each in (self.backdrop, self.show_button, self.model, self.undo_button,
                     self.redo_button, self.more, self.done):  # fmt: skip
            line.addWidget(each)

    def _button(self, icon_name: str, text: str, then: Callable[[], object]) -> QToolButton:
        t = self.tokens
        each = QToolButton()
        each.setProperty("role", "tool")
        each.setIcon(icons.icon(icon_name, t.text, 17, active=t.accent_text))
        each.setIconSize(icons.size(17))
        each.setText(f" {text}")
        each.setAccessibleName(text)
        each.setToolTip(text)
        each.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        each.setCursor(Qt.CursorShape.PointingHandCursor)
        each.clicked.connect(lambda: then())
        return each

    def show_plan(self, plan: FloorPlan, floor_id: str, mode: str) -> None:
        editing = mode == "plan"
        self.name.show_name(plan.title)
        while (item := self._tabs.takeAt(0)) is not None:
            if (widget := item.widget()) is not None:
                self.group.removeButton(widget)  # type: ignore[arg-type]
                widget.hide()
                widget.deleteLater()
        several = len(plan.floors) > 1
        if several:
            for index, floor in enumerate(plan.floors):
                self._tabs.addWidget(self._tab(floor, index, on=floor.id == floor_id))
        if editing:
            add = round_icon(self.tokens, "plus", tr("Mais um andar"), self.floor_added.emit)
            add.setEnabled(not plan.empty)
            self._tabs.addWidget(add)
        self.tabs.setVisible(several or editing)
        self.mode.buttons[mode].setChecked(True)
        for each in (self.backdrop, self.undo_button, self.redo_button, self.done):
            each.setVisible(editing)
        self._fit()
        self._settled.start()

    def _tab(self, floor: Floor, index: int, *, on: bool) -> QToolButton:
        tab = QToolButton()
        tab.setProperty("role", "floorTab")
        tab.setCheckable(True)
        tab.setChecked(on)
        tab.setText(names.floor_name(floor, index))
        tab.setAccessibleName(tr("Andar {name}").format(name=tab.text()))
        tab.setToolTip(tr("Botão direito: nome, ordem e apagar"))
        tab.setCursor(Qt.CursorShape.PointingHandCursor)
        tab.clicked.connect(partial(self.floor_wanted.emit, floor.id))
        tab.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        tab.customContextMenuRequested.connect(
            lambda at: self.floor_menu.emit(floor.id, tab.mapToGlobal(at))
        )
        self.group.addButton(tab)
        return tab

    def resizeEvent(self, event: QResizeEvent) -> None:  # noqa: N802 - Qt
        super().resizeEvent(event)
        self._fit()

    def _fit(self) -> None:
        """Without room, the words of the buttons go, one at a time; the pictures stay."""
        beside = Qt.ToolButtonStyle.ToolButtonTextBesideIcon
        alone = Qt.ToolButtonStyle.ToolButtonIconOnly
        self.mode.set_short(False)
        for whole in (self.mode, self.tabs):
            whole.setMinimumWidth(whole.sizeHint().width())
        words = (self.backdrop, self.show_button)
        for each in words:
            each.setToolButtonStyle(beside)
        self.done.setText(f" {tr('Pronto')}")
        for each in words:
            if self._needs() <= self.width():
                return
            each.setToolButtonStyle(alone)
        if self._needs() > self.width():
            self.done.setText("")
        if self._needs() > self.width():
            self.mode.set_short(True)
            self.mode.setMinimumWidth(self.mode.sizeHint().width())

    def _needs(self) -> int:
        line = self.layout()
        if line is None:
            return 0
        shown = [w for i in range(line.count()) if (item := line.itemAt(i)) is not None
                 and (w := item.widget()) is not None and not w.isHidden()]  # fmt: skip
        margins = line.contentsMargins()
        return sum(w.sizeHint().width() + 8 for w in shown) + margins.left() + margins.right() + 16


class ToolStrip(QFrame):
    wanted = Signal(str)

    def __init__(self, tokens: Tokens) -> None:
        super().__init__()
        self.setObjectName("toolStrip")
        self.setAccessibleName(tr("Ferramentas"))
        body = QVBoxLayout(self)
        body.setContentsMargins(7, 8, 7, 8)
        body.setSpacing(4)
        self.group = QButtonGroup(self)
        self.buttons: dict[str, QToolButton] = {}
        for index, (key, icon_name, name, _) in enumerate(names.TOOLS):
            if index in (2, 6):  # looking, building, and the rest
                body.addSpacing(6)
            tip = f"{tr(name)} ({LETTERS[key]})"
            each = round_icon(tokens, icon_name, tip, partial(self.wanted.emit, key),
                              checkable=True)  # fmt: skip
            each.setProperty("role", "tool")
            each.setAccessibleName(tr(name))
            each.setIconSize(icons.size(19))
            each.setFixedSize(42, 40)
            self.group.addButton(each)
            self.buttons[key] = each
            body.addWidget(each)
        body.addStretch(1)

    def select(self, key: str) -> None:
        self.buttons[key].setChecked(True)


class StatusBar(QFrame):
    step_wanted = Signal(int)
    magnet_wanted = Signal(bool)
    square_wanted = Signal(bool)
    zoom_wanted = Signal(float)
    fit_wanted = Signal()
    words_wanted = Signal()

    def __init__(self, tokens: Tokens) -> None:
        super().__init__()
        self.tokens = tokens
        self.setObjectName("planStatus")
        line = QHBoxLayout(self)
        line.setContentsMargins(16, 6, 12, 6)
        line.setSpacing(8)
        self.place = tabular(label("", "small", wrap=False))
        self.place.setMinimumWidth(150)
        self.step = Combo()
        self.step.setAccessibleName(tr("Passo da grade"))
        self.step.setToolTip(
            tr("De quanto em quanto o ponteiro anda. O que você digita vale sempre como digitou.")
        )
        self.step.addItem(tr("Passo automático"), AUTO)
        for size in STEPS:
            text = f"{size} mm" if size < 10 else f"{size // 10} cm"
            self.step.addItem(tr("Passo {size}").format(size=text), size)
        self.step.activated.connect(lambda _: self.step_wanted.emit(self.step.currentData()))
        self.magnet = self._toggle("magnet", tr("Ímã"),
                                   tr("Gruda em cantos, paredes e alinhamentos. Alt solta por um "
                                      "instante."), self.magnet_wanted)  # fmt: skip
        self.square = self._toggle("square-dashed", tr("Ângulo reto"),
                                   tr("Paredes retas e a cada 15°. Desligado, qualquer ângulo."),
                                   self.square_wanted)  # fmt: skip
        self.drawing_parts: Sequence[QWidget] = (self.place, self.step, self.magnet, self.square)
        for each in self.drawing_parts:
            line.addWidget(each)
        self.said = QToolButton()
        self.said.setProperty("role", "link")
        self.said.setCursor(Qt.CursorShape.PointingHandCursor)
        self.said.clicked.connect(self.words_wanted.emit)
        self._hidden = 0
        line.addWidget(self.said)
        line.addStretch(1)
        self.zoom = tabular(label("", "small", wrap=False))
        self.zoom.setToolTip(tr("O tamanho do desenho na tela contra o da casa"))
        line.addWidget(round_icon(tokens, "minus", tr("Afastar (-)"),
                                  partial(self.zoom_wanted.emit, 0.8)))  # fmt: skip
        line.addWidget(self.zoom)
        line.addWidget(round_icon(tokens, "plus", tr("Aproximar (+)"),
                                  partial(self.zoom_wanted.emit, 1.25)))  # fmt: skip
        line.addWidget(round_icon(tokens, "maximize", tr("Ver tudo (0)"), self.fit_wanted.emit))

    def _toggle(self, icon_name: str, name: str, about: str, told: object) -> QToolButton:
        t = self.tokens
        each = QToolButton()
        each.setProperty("role", "toggle")
        each.setCheckable(True)
        each.setChecked(True)
        each.setIcon(icons.icon(icon_name, t.text_muted, 15, active=t.text))
        each.setIconSize(icons.size(15))
        each.setText(f" {name}")
        each.setAccessibleName(name)
        each.setToolTip(about)
        each.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        each.setCursor(Qt.CursorShape.PointingHandCursor)
        each.toggled.connect(told.emit)  # type: ignore[attr-defined]
        return each

    def show_keys(self, keys: Keys, *, editing: bool) -> None:
        for each in self.drawing_parts:
            each.setVisible(editing)
        self.step.setCurrentIndex(max(0, self.step.findData(keys.step)))
        for each, on in ((self.magnet, keys.magnet), (self.square, keys.square)):
            each.blockSignals(True)
            each.setChecked(on)
            each.blockSignals(False)
        self._make_room()

    def resizeEvent(self, event: QResizeEvent) -> None:  # noqa: N802 - Qt
        super().resizeEvent(event)
        self._make_room()

    def _make_room(self) -> None:
        """In a narrow window, or with wide letters, the two switches keep only their pictures, and
        then what is said gets shorter."""
        styles = Qt.ToolButtonStyle
        for shorter in range(3):
            style = styles.ToolButtonIconOnly if shorter else styles.ToolButtonTextBesideIcon
            for each in (self.magnet, self.square):
                each.setToolButtonStyle(style)
            many = trn("{n} texto sem lugar: aproxime", "{n} textos sem lugar: aproxime",
                       self._hidden)  # fmt: skip
            self.said.setText((many if shorter < 2 else tr("{n} sem lugar")).format(n=self._hidden))
            if self.minimumSizeHint().width() <= self.width():
                return

    def show_place(self, at: tuple[float, float] | None) -> None:
        if at is None:
            self.place.setText("")
        else:
            self.place.setText(f"x {length_text(at[0])}   y {length_text(at[1])}")

    def show_ratio(self, ratio: int) -> None:
        self.zoom.setText(f"1:{ratio}")

    def show_hidden(self, count: int) -> None:
        self._hidden = count
        self.said.setVisible(count > 0)
        self.said.setToolTip(tr("Aproxime para ver todos os textos"))
        self._make_room()


class NoticeBar(QFrame):
    """Something to say about what was just drawn, with what can be done about it."""

    def __init__(self, tokens: Tokens) -> None:
        super().__init__()
        self.setObjectName("planNotice")
        self.setAccessibleName(tr("Aviso"))
        line = QHBoxLayout(self)
        line.setContentsMargins(18, 8, 10, 8)
        line.setSpacing(12)
        self.text = label("", wrap=True)
        self.act = button("", "primary")
        self.act.clicked.connect(self._do)
        self.leave = button(tr("Deixar assim"), "ghost", on_click=self.hide)
        line.addWidget(self.text, 1)
        line.addWidget(self.act)
        line.addWidget(self.leave)
        self._then: Callable[[], object] | None = None
        self.hide()
        del tokens

    def offer(self, text: str, action: str, then: Callable[[], object]) -> None:
        self.text.setText(text)
        self.act.setText(action)
        self.act.setAccessibleName(action)
        self._then = then
        self.show()

    def _do(self) -> None:
        then, self._then = self._then, None
        self.hide()
        if then is not None:
            then()


__all__ = ["LETTERS", "NoticeBar", "StatusBar", "ToolStrip", "TopBar"]
