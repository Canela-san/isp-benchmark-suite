"""The small windows of the plan: what appears on the drawing, and the picture under it."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import replace
from functools import partial

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import QCheckBox, QSlider, QWidget

from ispbench.domain.backdrop import Placing
from ispbench.gui.choosers import Popup
from ispbench.gui.lines_bar import Segments
from ispbench.gui.plan import showing as shows
from ispbench.gui.plan.showing import Showing
from ispbench.gui.theme import Tokens
from ispbench.gui.widgets import button, grid, hline, label, link, row
from ispbench.i18n import tr


class ShowPopup(Popup):
    """Three levels ready, and each thing by itself."""

    changed = Signal(object)

    def __init__(self, parent: QWidget, tokens: Tokens, showing: Showing, *, plan: bool) -> None:
        super().__init__(parent, tr("Mostrar na tela"))
        self.showing, self.plan = showing, plan
        self.body.setContentsMargins(18, 16, 18, 14)
        self.body.setSpacing(12)
        self.levels = Segments(tokens, tr("O quanto mostrar"),
                               [(key, tr(name), "") for key, name in shows.LEVELS],
                               shows.level_of(showing, plan=plan))  # fmt: skip
        self.levels.chosen.connect(self._level)
        self.body.addWidget(self.levels)
        self.boxes: dict[str, QCheckBox] = {}
        for key, name in shows.ON_PLAN if plan else shows.ON_MAP:
            box = QCheckBox(tr(name))
            box.setChecked(key in showing)
            box.toggled.connect(partial(self._one, key))
            self.boxes[key] = box
            self.body.addWidget(box)
        self.body.addWidget(hline())
        size = Segments(tokens, tr("Tamanho do texto"),
                        [(f"{value:g}", tr(name), "") for value, name in shows.SIZES],
                        f"{showing.size:g}")  # fmt: skip
        size.chosen.connect(lambda value: self._set(replace(self.showing, size=float(value))))
        self.body.addLayout(row(label(tr("Texto"), "small", wrap=False), size, None))
        self.body.addWidget(label(tr("Tecla L: esconde e mostra os textos"), "small", wrap=False))

    def _set(self, showing: Showing) -> None:
        self.showing = showing
        self.changed.emit(showing)

    def _level(self, name: str) -> None:
        self._set(shows.level(name, plan=self.plan, size=self.showing.size))
        for key, box in self.boxes.items():
            box.blockSignals(True)
            box.setChecked(key in self.showing)
            box.blockSignals(False)

    def _one(self, key: str, on: bool) -> None:
        self._set(self.showing.with_(key, on))
        now = shows.level_of(self.showing, plan=self.plan)
        self.levels.group.setExclusive(False)
        for name, each in self.levels.buttons.items():
            each.setChecked(name == now)
        self.levels.group.setExclusive(True)


class BackdropPopup(Popup):
    """The plan of the building, or a photo of it, to draw over."""

    changed = Signal(object)
    """A ``Placing``."""

    def __init__(
        self, parent: QWidget, tokens: Tokens, placing: Placing | None, *,
        open_file: Callable[[], object], paste: Callable[[], object] | None,
        tool: Callable[[str], object], drop: Callable[[], object],
    ) -> None:  # fmt: skip
        super().__init__(parent, tr("Planta de fundo"))
        self.placing = placing
        self.body.setContentsMargins(18, 16, 18, 14)
        self.body.setSpacing(12)
        t = tokens

        def then(act: Callable[[], object]) -> Callable[[], None]:
            def run() -> None:
                self.close()
                act()

            return run

        opening = button(tr("Abrir imagem…"), icon_name="folder-open", tokens=t,
                         on_click=then(open_file))  # fmt: skip
        pasting = button(tr("Colar"), icon_name="copy", tokens=t, on_click=then(paste or open_file))
        pasting.setEnabled(paste is not None)
        if placing is None:
            about = label(
                tr("A planta do imóvel, uma captura de tela ou uma foto, para desenhar por cima. "
                   "Também dá para arrastar o arquivo até aqui."), "muted",
            )  # fmt: skip
            about.setFixedWidth(300)
            self.body.addWidget(about)
            self.body.addLayout(row(opening, pasting, None))
            private = label(tr("Ela fica só neste computador."), "small")
            self.body.addWidget(private)
            return
        self.body.addWidget(label(tr("O quanto ela aparece"), "small"))
        fade = QSlider(Qt.Orientation.Horizontal)
        fade.setRange(5, 100)
        fade.setValue(placing.fade)
        fade.setAccessibleName(tr("O quanto ela aparece"))
        fade.setMinimumWidth(280)
        fade.valueChanged.connect(lambda value: self._set(fade=value))
        self.body.addWidget(fade)
        shown = QCheckBox(tr("Mostrar"))
        shown.setChecked(placing.shown)
        shown.toggled.connect(lambda on: self._set(shown=on))
        locked = QCheckBox(tr("Travar no lugar"))
        locked.setChecked(placing.locked)
        locked.toggled.connect(lambda on: self._lock(on, tool))
        self.body.addLayout(row(shown, locked, None, spacing=18))
        self.body.addWidget(hline())
        acts = grid(2, 8)
        for index, (text, icon_name, act) in enumerate((
            (tr("Acertar a escala"), "ruler", lambda: tool("scale")),
            (tr("Endireitar a foto"), "vector-square", lambda: tool("corners")),
            (tr("Girar 90°"), "rotate-cw", None),
            (tr("Girar 1°"), "rotate-cw", None),
        )):  # fmt: skip
            each = button(text, icon_name=icon_name, tokens=t)
            if act is not None:
                each.clicked.connect(then(act))
            else:
                by = 90.0 if "90" in text else 1.0
                each.clicked.connect(partial(self._turn, by))
            acts.addWidget(each, index // 2, index % 2)
        self.body.addLayout(acts)
        self.body.addWidget(hline())
        self.body.addLayout(
            row(link(tr("Trocar a imagem"), then(open_file)), None,
                link(tr("Tirar"), then(drop)))
        )  # fmt: skip

    def _set(self, **values: object) -> None:
        if self.placing is not None:
            self.placing = replace(self.placing, **values)  # type: ignore[arg-type]
            self.changed.emit(self.placing)

    def _turn(self, by: float) -> None:
        if self.placing is not None:
            self._set(angle=(self.placing.angle + by) % 360)

    def _lock(self, on: bool, tool: Callable[[str], object]) -> None:
        self._set(locked=on)
        tool("select" if on else "picture")


__all__ = ["BackdropPopup", "ShowPopup"]
