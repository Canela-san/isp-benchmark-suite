"""Beside the drawing: what is chosen and everything that can be said about it. With nothing
chosen, the tool in use and the home as a whole."""

from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import replace
from functools import lru_cache, partial

from PySide6.QtCore import QRectF, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QIcon, QPainter, QPen, QPixmap
from PySide6.QtWidgets import (
    QCheckBox,
    QFrame,
    QLineEdit,
    QScrollArea,
    QSizePolicy,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from ispbench import textfmt
from ispbench.domain import plan_edit as edit
from ispbench.domain import plan_shapes as shapes
from ispbench.domain.floorplan import (
    DOORS,
    MAX_NAME,
    MAX_TEXT,
    OVER,
    WIDTHS,
    WINDOWS,
    Device,
    Dimension,
    Note,
    Opening,
    Room,
    Thing,
    Wall,
)
from ispbench.domain.furniture import FINISHES, IN_THE_WAY, KINDS, SIZES, TONES, kind_of
from ispbench.domain.plan_measures import read_angle, read_length
from ispbench.gui import icons
from ispbench.gui.lines_bar import Segments
from ispbench.gui.plan import drawing, finishes, furniture, names
from ispbench.gui.plan.draft import Draft
from ispbench.gui.plan.drawing import area_text, length_text
from ispbench.gui.plan.view import around
from ispbench.gui.theme import Tokens
from ispbench.gui.widgets import Combo, button, clear_layout, column, grid, hline, label, link, row
from ispbench.i18n import tr, trn

WIDTH = 304


class LengthField(QLineEdit):
    """A length, written the way people write it. What cannot be read is not taken: the field says
    so and waits."""

    given = Signal(int)

    def __init__(self, name: str, size: float | None, *, unit: str = "m") -> None:
        super().__init__()
        self.unit, self.now = unit, size
        self.setAccessibleName(name)
        self.setText(self._shown())
        self.setPlaceholderText(tr("vários"))
        self.editingFinished.connect(self._done)
        self.textEdited.connect(self._read)

    def _shown(self) -> str:
        if self.now is None:
            return ""
        if self.unit == "cm":
            millimeters = edit.shown(self.now)
            return textfmt.number(millimeters / 10, 1 if millimeters % 10 else 0) + " cm"
        return length_text(self.now)

    def _read(self) -> int | None:
        value = read_length(self.text(), self.unit)
        wrong = value is None and bool(self.text().strip())
        self.setProperty("wrong", wrong)
        self.style().unpolish(self)
        self.style().polish(self)
        self.setToolTip(
            tr("Escreva como 3,543 ou 354,3 cm") if wrong or value is None
            else tr("Vai valer {size}").format(size=length_text(value))
        )  # fmt: skip
        return value

    def _done(self) -> None:
        if self.text() == self._shown():
            return
        value = self._read()
        if value is not None:
            self.now = value
            self.setText(self._shown())
            self.given.emit(value)


class PlanPanel(QScrollArea):
    asked_table = Signal()
    asked_backdrop = Signal()
    tool_wanted = Signal(str)

    def __init__(self, tokens: Tokens) -> None:
        super().__init__()
        self.tokens = tokens
        self.draft: Draft | None = None
        self.tool = "select"
        self.setObjectName("planPanel")
        self.setFixedWidth(WIDTH)
        self.setWidgetResizable(True)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setFrameShape(QFrame.Shape.NoFrame)
        self.setAccessibleName(tr("Propriedades"))
        self._holder = QWidget()
        self._holder.setObjectName("planPanelBody")
        self.body = QVBoxLayout(self._holder)
        self.body.setContentsMargins(18, 18, 16, 20)
        self.body.setSpacing(12)
        self.setWidget(self._holder)
        # A field that has just been read is still working when the plan changes under it.
        self._soon = QTimer(self, singleShot=True, interval=0)
        self._soon.timeout.connect(self.fill)

    def set_draft(self, draft: Draft | None) -> None:
        if self.draft is draft:
            return
        if self.draft is not None:
            self.draft.changed.disconnect(self._soon.start)
            self.draft.chosen_changed.disconnect(self._soon.start)
        self.draft = draft
        if draft is not None:
            draft.changed.connect(self._soon.start)
            draft.chosen_changed.connect(self._soon.start)
        self.fill()

    def set_tool(self, key: str) -> None:
        self.tool = key
        self._soon.start()

    # --- the pieces -----------------------------------------------------------------------------

    def fill(self) -> None:
        focused = self.focusWidget()
        name = focused.accessibleName() if focused is not None and focused.hasFocus() else ""
        clear_layout(self.body)
        draft = self.draft
        if draft is None:
            return
        self._sections(draft)
        self.body.addStretch(1)
        if name:
            again = next((w for w in self._holder.findChildren(QWidget)
                          if w.accessibleName() == name), None)  # fmt: skip
            if again is not None:
                again.setFocus()

    def _sections(self, draft: Draft) -> None:
        single = draft.single
        if draft.walls and len(draft.walls) == len(draft.chosen):
            self._walls(draft, draft.walls)
        elif isinstance(single, Opening):
            self._opening(draft, single)
        elif isinstance(single, Room):
            self._room(draft, single)
        elif isinstance(single, Device):
            self._device(draft, single)
        elif isinstance(single, Thing):
            self._thing(draft, single)
        elif isinstance(single, Note):
            self._note(draft, single)
        elif isinstance(single, Dimension):
            self._title(tr("Cota"), length_text(edit.shown(_far(single))))
            self._actions(draft, turn=False)
        elif draft.chosen:
            self._several(draft)
        else:
            self._home(draft)

    def _title(self, text: str, below: str = "") -> None:
        self.body.addWidget(label(text, "h3"))
        if below:
            self.body.addWidget(label(below, "muted"))

    def _field(self, name: str, field: QWidget, below: str = "") -> None:
        caption = label(name, "small")
        caption.setBuddy(field)
        parts: list[QWidget] = [caption, field]
        if below:
            parts.append(label(below, "small"))
        self.body.addLayout(column(*parts, spacing=4))

    def _pair(self, *fields: tuple[str, QWidget]) -> None:
        line = []
        for name, field in fields:
            caption = label(name, "small")
            caption.setBuddy(field)
            line.append(column(caption, field, spacing=4))
        both = row(*line, spacing=10)
        for index in range(len(line)):
            both.setStretch(index, 1)
        self.body.addLayout(both)

    def _combo(
        self, name: str, options: Sequence[tuple[str, str]], now: str | None,
        then: Callable[[str], object],
    ) -> Combo:  # fmt: skip
        combo = Combo()
        combo.setAccessibleName(name)
        for value, text in options:
            combo.addItem(tr(text), value)
        if now is None:
            combo.setPlaceholderText(tr("vários"))
        combo.setCurrentIndex(-1 if now is None else combo.findData(now))
        combo.activated.connect(lambda _: then(str(combo.currentData())))
        return combo

    def _words(self, name: str, text: str, most: int, then: Callable[[str], object]) -> QLineEdit:
        field = QLineEdit(text)
        field.setAccessibleName(name)
        field.setMaxLength(most)
        field.editingFinished.connect(
            lambda: then(field.text().strip()) if field.text().strip() != text else None
        )
        return field

    def _icon(self, icon_name: str, name: str, then: Callable[[], object], *,
              danger: bool = False) -> QToolButton:  # fmt: skip
        t = self.tokens
        each = QToolButton()
        each.setProperty("role", "square")
        each.setIcon(icons.icon(icon_name, t.error if danger else t.text, 17))
        each.setIconSize(icons.size(17))
        each.setToolTip(name)
        each.setAccessibleName(name)
        each.setCursor(Qt.CursorShape.PointingHandCursor)
        each.clicked.connect(lambda: then())
        return each

    def _actions(self, draft: Draft, *extra: QWidget, turn: bool = True) -> None:
        self.body.addWidget(hline())
        line = [
            self._icon("copy", tr("Duplicar (Ctrl+D)"), draft.duplicate),
            self._icon("trash-2", tr("Apagar (Delete)"), draft.erase, danger=True),
        ]
        if turn:
            line[1:1] = [
                self._icon("rotate-cw", tr("Girar 90° (G)"), partial(draft.turn, 90)),
                self._icon("flip-horizontal-2", tr("Espelhar para os lados"),
                           partial(draft.mirror, "x")),
                self._icon("flip-vertical-2", tr("Espelhar de cima para baixo"),
                           partial(draft.mirror, "y")),
            ]  # fmt: skip
        self.body.addLayout(row(*line, *extra, None, spacing=8))

    # --- walls ----------------------------------------------------------------------------------

    def _walls(self, draft: Draft, walls: list[Wall]) -> None:
        floor, plan = draft.floor, draft.plan
        one = walls[0] if len(walls) == 1 else None
        if one is not None:
            self._title(tr("Parede"), names.wall_between(floor, one))
        else:
            total = sum(floor.length(w) for w in walls)
            self._title(
                tr("{n} paredes").format(n=len(walls)),
                tr("{size} ao todo").format(size=length_text(edit.shown(total))),
            )
        length = draft.length
        if length is not None:
            field = LengthField(tr("Comprimento"), length)
            field.setProperty("strong", True)
            field.given.connect(
                lambda size: draft.set_length(size, end=draft.keys.end, push=draft.keys.push)
            )
            self._field(tr("Comprimento"), field,
                        tr(names.MEASURE_HELP[plan.measure]))  # fmt: skip
        thick = {w.thick for w in walls}
        thickness = LengthField(tr("Espessura"), thick.pop() if len(thick) == 1 else None,
                                unit="cm")  # fmt: skip
        thickness.given.connect(lambda size: draft.change(thick=size))
        if one is not None:
            angle = QLineEdit(f"{edit.angle_of(floor, one):g}°".replace(".", ","))
            angle.setAccessibleName(tr("Ângulo"))
            angle.editingFinished.connect(partial(self._turn_wall, draft, one, angle))
            self._pair((tr("Espessura"), thickness), (tr("Ângulo"), angle))
        else:
            self._field(tr("Espessura"), thickness)
        said = {w.material for w in walls}
        now = said.pop() if len(said) == 1 else None
        options = [(key, name) for key, name, _ in names.MATERIALS]
        about = next((help_ for key, _, help_ in names.MATERIALS if key == (now or plan.material)),
                     "")  # fmt: skip
        if not now and plan.material:
            usual = next(name for key, name, _ in names.MATERIALS if key == plan.material)
            options[0] = ("", tr("Como o resto: {material}").format(material=tr(usual)))
        self._field(
            tr("Material"),
            self._combo(tr("Material"), options, now, lambda value: draft.change(material=value)),
            tr(about) if about and now is not None else "",
        )
        if one is not None:
            self._on_wall(draft, one)
        if length is not None:
            self._which_end(draft, walls)
        extra = []
        if one is not None:
            extra.append(button(tr("Dividir"), on_click=draft.split))
        elif length is not None:
            extra.append(button(tr("Juntar"), on_click=draft.join))
        self._actions(draft, *extra, turn=False)
        if length is not None:
            self.body.addWidget(link(tr("Acertar toda a casa…"), partial(self._rescale, draft)))

    @staticmethod
    def _turn_wall(draft: Draft, wall: Wall, field: QLineEdit) -> None:
        value = read_angle(field.text())
        if value is not None and abs(value - edit.angle_of(draft.floor, wall)) > 0.05:
            done = edit.with_angle(draft.floor, wall.id, value, end=draft.keys.end)
            draft.do(done, {wall.id})

    def _rescale(self, draft: Draft) -> None:
        from ispbench.gui import dialogs

        now = draft.length
        if now is None:
            return
        answer = dialogs.ask_text(
            self, tr("Acertar a casa inteira"),
            tr("Quanto esta parede mede de verdade? O resto da casa, com os pontos medidos, muda "
               "na mesma proporção."),
            length_text(now), tr("Acertar"),
        )  # fmt: skip
        size = None if answer is None else read_length(answer)
        if size is not None:
            draft.rescale(size)

    def _on_wall(self, draft: Draft, wall: Wall) -> None:
        """Its doors and windows, and two more at a click."""
        found = [o for o in draft.floor.openings if o.wall == wall.id]
        if found:
            self.body.addWidget(label(tr("Nesta parede"), "strong"))
        for opening in sorted(found, key=lambda o: o.at):
            text = f"{names.opening_name(opening)}, {length_text(opening.width)}"
            where = tr("a {size} do canto").format(size=length_text(opening.at))
            self.body.addLayout(row(
                link(text, partial(draft.choose, {opening.id})), None,
                label(where, "small", wrap=False),
            ))  # fmt: skip

        def add(kind: str) -> None:
            size = draft.floor.length(wall)
            floor = edit.with_opening(draft.floor, wall.id, kind, size / 2)
            draft.do(floor, {floor.openings[-1].id} if floor is not draft.floor else None)

        t = self.tokens
        self.body.addLayout(row(
            button(tr("Porta"), icon_name="plus", tokens=t, on_click=partial(add, "door")),
            button(tr("Janela"), icon_name="plus", tokens=t, on_click=partial(add, "window")),
            None, spacing=8,
        ))  # fmt: skip

    def _which_end(self, draft: Draft, walls: list[Wall]) -> None:
        """Which side goes when the length changes, said by where it is on the screen."""
        floor, keys = draft.floor, draft.keys
        a, b = floor.ends(walls[0])
        level = abs(b[0] - a[0]) >= abs(b[1] - a[1])
        first, last = ("a", "b") if (b[0] >= a[0] if level else b[1] >= a[1]) else ("b", "a")
        texts = (tr("esquerda"), tr("direita")) if level else (tr("de cima"), tr("de baixo"))
        self.body.addWidget(label(tr("Ao mudar a medida, anda a ponta"), "small"))
        ends = Segments(
            self.tokens, tr("Que ponta anda"),
            [(first, texts[0], ""), (last, texts[1], "")], keys.end,
        )  # fmt: skip
        ends.chosen.connect(partial(setattr, keys, "end"))
        self.body.addWidget(ends)
        push = QCheckBox(tr("Empurrar o resto junto"))
        push.setChecked(keys.push)
        push.setToolTip(tr("Desligado, o cômodo do lado cresce ou encolhe para compensar."))
        push.toggled.connect(partial(setattr, keys, "push"))
        self.body.addWidget(push)

    # --- one thing ------------------------------------------------------------------------------

    def _opening(self, draft: Draft, opening: Opening) -> None:
        wall = draft.floor.wall(opening.wall)
        if wall is None:
            return
        self._title(names.opening_name(opening), names.wall_between(draft.floor, wall))
        family = WINDOWS if opening.is_window else DOORS
        self._field(
            tr("Tipo"),
            self._combo(
                tr("Tipo"), [(k, names.OPENINGS[k]) for k in family], opening.kind,
                lambda value: draft.change(kind=value),
            ),
        )  # fmt: skip
        width = LengthField(tr("Largura"), opening.width)
        width.given.connect(partial(self._widen, draft, opening))
        self._field(tr("Largura"), width)
        size = draft.floor.length(wall)
        start = LengthField(tr("De um canto"), opening.at)
        start.given.connect(lambda value: draft.change(at=value))
        rest = LengthField(tr("Do outro"), size - opening.at - opening.width)
        rest.given.connect(lambda value: draft.change(at=round(size - opening.width - value)))
        self._pair((tr("De um canto"), start), (tr("Do outro"), rest))
        sheets = names.GLASS if opening.is_window else names.LEAVES
        if opening.kind != "gap":
            name = tr("Vidro") if opening.is_window else tr("Folha")
            self._field(name, self._combo(name, sheets, opening.material,
                                          lambda value: draft.change(material=value)))  # fmt: skip
        self.body.addWidget(hline())
        line: list[QWidget] = []
        if not opening.is_window:
            line = [
                self._icon("flip-horizontal-2", tr("Trocar o lado da dobradiça"),
                           lambda: draft.change(far_hinge=not opening.far_hinge)),
                self._icon("flip-vertical-2", tr("Abrir para o outro lado"),
                           lambda: draft.change(other_side=not opening.other_side)),
            ]  # fmt: skip
        line.append(self._icon("trash-2", tr("Apagar (Delete)"), draft.erase, danger=True))
        self.body.addLayout(row(*line, None, spacing=8))

    @staticmethod
    def _widen(draft: Draft, opening: Opening, width: int) -> None:
        """From the middle, as it was put there; and the next one is like this one."""
        draft.change(width=width, at=max(0, round(opening.middle - width / 2)))
        if opening.is_window:
            draft.options.window_width = width
        else:
            draft.options.door_width = width

    def _room(self, draft: Draft, room: Room) -> None:
        floor = draft.floor
        face = shapes.face_of(floor, room)
        area = area_text(face.area) if face is not None else tr("As paredes não fecham aqui")
        self._title(tr("Cômodo"), area)
        name = self._words(
            tr("Nome"),
            room.name,
            MAX_NAME,
            lambda text: draft.do(edit.with_room(floor, room.inside, text)),
        )
        self._field(tr("Nome"), name)
        if face is not None:
            number = shapes.shape(floor).faces.index(face)
            sides = [s for s in shapes.sides(floor) if s.face == number]
            self.body.addWidget(label(tr("Paredes, por dentro"), "strong"))
            for side in sides[:12]:
                self.body.addLayout(row(
                    link(length_text(side.length), partial(draft.choose, side.walls, side)), None,
                    label(_where(side, face.middle), "small", wrap=False),
                ))  # fmt: skip
            around_it = sum(s.length for s in sides)
            text = tr("{size} de rodapé").format(size=length_text(edit.shown(around_it)))
            self.body.addWidget(label(text, "small"))
        self.body.addWidget(label(tr("Piso"), "strong"))
        self._finishes(room.finish, lambda finish: draft.change(finish=finish))
        self._actions(draft)

    def _device(self, draft: Draft, device: Device) -> None:
        self._title(tr(names.DEVICES[device.kind]))
        options = list(names.DEVICES.items())
        self._field(tr("O que é"), self._combo(tr("O que é"), options, device.kind,
                                               lambda value: draft.change(kind=value)))  # fmt: skip
        self._field(tr("Nome"), self._words(tr("Nome"), device.name, MAX_NAME,
                                            lambda text: draft.change(name=text)))  # fmt: skip
        self._actions(draft, turn=False)

    def _thing(self, draft: Draft, thing: Thing) -> None:
        about = tr("Fica no caminho do sinal.") if thing.kind in IN_THE_WAY else ""
        self._title(tr(names.THINGS[thing.kind]), about)
        fields = []
        for index, name in enumerate((tr("Largura"), tr("Profundidade"))):
            field = LengthField(name, thing.size[index])
            field.given.connect(partial(self._resize, draft, thing, index))
            fields.append((name, field))
        self._pair(*fields)
        angle = QLineEdit(f"{thing.angle}°")
        angle.setAccessibleName(tr("Ângulo"))
        angle.editingFinished.connect(
            lambda: draft.change(angle=round(value) % 360)
            if (value := read_angle(angle.text())) is not None
            and round(value) % 360 != thing.angle else None
        )  # fmt: skip
        self._field(tr("Ângulo"), angle)
        self.body.addWidget(label(tr("Cor"), "small"))
        self._tones(thing.kind, thing.color, lambda tone: draft.change(color=tone))
        self._actions(draft)

    @staticmethod
    def _resize(draft: Draft, thing: Thing, index: int, value: int) -> None:
        size = (value, thing.size[1]) if index == 0 else (thing.size[0], value)
        draft.change(size=size)

    def _note(self, draft: Draft, note: Note) -> None:
        self._title(tr("Anotação"))
        self._field(tr("Texto"), self._words(tr("Texto"), note.text, MAX_TEXT,
                                             lambda text: draft.change(text=text) if text
                                             else draft.erase()))  # fmt: skip
        self._actions(draft, turn=False)

    def _several(self, draft: Draft) -> None:
        count = len(draft.chosen)
        self._title(trn("{n} coisa", "{n} coisas", count).format(n=count))
        placed = [p for p in draft.floor.placed if p.id in draft.chosen]
        if len(placed) > 1:
            self.body.addWidget(label(tr("Alinhar"), "small"))
            marks = (
                ("left", "align-start-vertical", tr("À esquerda")),
                ("center", "align-center-vertical", tr("Pelo meio, de lado")),
                ("right", "align-end-vertical", tr("À direita")),
                ("top", "align-start-horizontal", tr("Em cima")),
                ("middle", "align-center-horizontal", tr("Pelo meio, de altura")),
                ("bottom", "align-end-horizontal", tr("Embaixo")),
            )
            line = [
                self._icon(mark, text, partial(draft.align, side)) for side, mark, text in marks
            ]
            self.body.addLayout(row(*line, None, spacing=4))
        if len(placed) > 2:
            self.body.addWidget(label(tr("Mesmo espaço entre um e outro"), "small"))
            self.body.addLayout(row(
                button(tr("De lado"), on_click=partial(draft.spread, "x")),
                button(tr("De altura"), on_click=partial(draft.spread, "y")), None,
            ))  # fmt: skip
        self._actions(draft)

    # --- nothing chosen -------------------------------------------------------------------------

    def _home(self, draft: Draft) -> None:
        _, _, name, hint = next(each for each in names.TOOLS if each[0] == self.tool)
        self._title(tr(name))
        self.body.addWidget(label(tr(hint), "muted"))
        self._of_tool(draft)
        self._wrong(draft)
        self.body.addWidget(hline())
        self._title(tr("A casa"))
        floors = draft.plan.floors
        areas = [shapes.total_area(f) for f in floors]
        rooms = len(draft.plan.room_names())
        if any(areas):
            total = tr("{area} por dentro").format(area=area_text(sum(areas)))
            count = trn("{n} cômodo", "{n} cômodos", rooms).format(n=rooms)
            self.body.addWidget(label(f"{total}, {count}", "muted"))
        plan = draft.plan
        how = self._combo(tr("Como você mede"), names.MEASURES, plan.measure,
                          lambda key: draft.do_plan(replace(draft.plan, measure=key)))  # fmt: skip
        self._field(tr("Como você mede"), how, tr(names.MEASURE_HELP[plan.measure]))
        thick = LengthField(tr("Espessura das próximas paredes"), plan.thick, unit="cm")
        thick.given.connect(lambda size: draft.do_plan(replace(draft.plan, thick=size)))
        self._field(tr("Espessura das próximas paredes"), thick)
        self._field(
            tr("Material da maioria das paredes"),
            self._combo(
                tr("Material da maioria das paredes"),
                [(k, n) for k, n, _ in names.MATERIALS if k not in OVER],
                plan.material,
                lambda value: draft.do_plan(replace(draft.plan, material=value)),
            ),
        )  # fmt: skip
        if len(floors) > 1 and draft.floor.id != floors[0].id:
            slab = self._combo(
                tr("Laje embaixo deste andar"), names.SLABS, draft.floor.slab,
                lambda value: draft.do(replace(draft.floor, slab=value)),
            )  # fmt: skip
            self._field(tr("Laje embaixo deste andar"), slab)
        self.body.addWidget(link(tr("Paredes numa tabela"), self.asked_table.emit))

    def _of_tool(self, draft: Draft) -> None:
        options = draft.options

        def put(field: str, value: object) -> None:
            setattr(options, field, value)
            self._soon.start()

        if self.tool == "door":
            kinds = [(k, names.OPENINGS[k]) for k in DOORS]

            def kind(value: str) -> None:
                options.door, options.door_width = value, WIDTHS[value]
                self._soon.start()

            self._field(tr("Tipo"), self._combo(tr("Tipo"), kinds, options.door, kind))
            width = LengthField(tr("Largura"), options.door_width)
            width.given.connect(partial(put, "door_width"))
            self._field(tr("Largura"), width)
        elif self.tool == "window":

            def pane(value: str) -> None:
                options.window, options.window_width = value, WIDTHS[value]
                self._soon.start()

            kinds = [(k, names.OPENINGS[k]) for k in WINDOWS]
            self._field(tr("Tipo"), self._combo(tr("Tipo"), kinds, options.window, pane))
            width = LengthField(tr("Largura"), options.window_width)
            width.given.connect(partial(put, "window_width"))
            self._field(tr("Largura"), width)
        elif self.tool == "device":
            for key, name in names.DEVICES.items():
                self.body.addWidget(
                    self._tile(
                        drawing.DEVICE_ICONS[key],
                        tr(name),
                        options.device == key,
                        partial(put, "device", key),
                    )
                )
        elif self.tool == "text":
            kinds = [("", tr("Nome do cômodo")), ("note", tr("Anotação"))]
            what = self._combo(tr("O que escrever"), kinds, "note" if options.note else "",
                               lambda key: put("note", bool(key)))  # fmt: skip
            self._field(tr("O que escrever"), what)
        elif self.tool == "thing":
            place = self._combo(tr("Para onde"), list(names.GROUPS.items()), options.group,
                                partial(put, "group"))  # fmt: skip
            self._field(tr("Para onde"), place)
            tiles = grid(3, 6)
            for index, piece in enumerate(k for k in KINDS if k.group == options.group):
                tile = self._picture(piece.id, tr(names.THINGS[piece.id]),
                                     options.thing == piece.id)  # fmt: skip
                tile.clicked.connect(partial(put, "thing", piece.id))
                tiles.addWidget(tile, index // 3, index % 3)
            self.body.addLayout(tiles)
            self.body.addWidget(label(tr(names.THINGS[options.thing]), "strong"))
            self._tones(options.thing, options.color, partial(put, "color"))
        elif self.tool == "floor":
            self._finishes(options.finish, partial(put, "finish"))

    def _tones(self, kind: str, now: str, then: Callable[[str], object]) -> None:
        """The colors of a piece, the usual one first."""
        shades = furniture.SHADES[self.tokens.dark]
        tiles = grid(7, 4)
        for index, tone in enumerate(TONES):
            each = QToolButton()
            each.setProperty("role", "piece")
            each.setCheckable(True)
            each.setChecked(tone == now)
            each.setIcon(QIcon(_dot(shades[tone or kind_of(kind).tone], self.tokens,
                                    usual=not tone)))  # fmt: skip
            each.setIconSize(QSize(22, 22))
            each.setFixedSize(32, 32)
            each.setToolTip(tr(names.TONES[tone]))
            each.setAccessibleName(tr(names.TONES[tone]))
            each.setCursor(Qt.CursorShape.PointingHandCursor)
            each.clicked.connect(partial(then, tone))
            tiles.addWidget(each, index // 7, index % 7)
        self.body.addLayout(tiles)

    def _finishes(self, now: str, then: Callable[[str], object]) -> None:
        tiles = grid(3, 6)
        for index, finish in enumerate(FINISHES):
            each = QToolButton()
            each.setProperty("role", "piece")
            each.setCheckable(True)
            each.setChecked(finish == now)
            each.setIcon(QIcon(_swatch(finish, self.tokens)))
            each.setIconSize(QSize(62, 34))
            each.setText(tr(names.FINISHES[finish]))
            each.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextUnderIcon)
            each.setAccessibleName(tr(names.FINISHES[finish]))
            each.setCursor(Qt.CursorShape.PointingHandCursor)
            each.setFixedSize(82, 66)
            each.clicked.connect(partial(then, finish))
            tiles.addWidget(each, index // 3, index % 3)
        self.body.addLayout(tiles)

    def _tile(self, icon_name: str, name: str, on: bool, then: Callable[[], object]) -> QToolButton:
        t = self.tokens
        each = QToolButton()
        each.setProperty("role", "tool")
        each.setCheckable(True)
        each.setChecked(on)
        each.setIcon(icons.icon(icon_name, t.text, 18, active=t.accent_text))
        each.setIconSize(icons.size(18))
        each.setText(f" {name}")
        each.setAccessibleName(name)
        each.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        each.setCursor(Qt.CursorShape.PointingHandCursor)
        each.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        each.clicked.connect(lambda: then())
        return each

    def _picture(self, kind: str, name: str, on: bool) -> QToolButton:
        """A piece of furniture as it will be on the plan."""
        t = self.tokens
        each = QToolButton()
        each.setProperty("role", "piece")
        each.setCheckable(True)
        each.setChecked(on)
        each.setIcon(QIcon(piece_picture(kind, t)))
        each.setIconSize(QSize(58, 44))
        each.setToolTip(name)
        each.setAccessibleName(name)
        each.setCursor(Qt.CursorShape.PointingHandCursor)
        each.setFixedSize(76, 56)
        return each

    def _wrong(self, draft: Draft) -> None:
        """What looks wrong, with a click to put it right. Nothing here stops anybody."""
        found = edit.issues(draft.floor)
        if not found:
            return
        self.body.addWidget(hline())
        self._title(tr("Para conferir"))
        texts = {
            "gap": tr("Uma parede para a {size} da outra"),
            "double": tr("Duas paredes a {size} uma da outra"),
            "overlap": tr("Uma porta ou janela em cima da outra"),
        }
        for issue in found[:4]:
            text = texts[issue.kind].format(size=length_text(edit.shown(issue.size)))
            line = row(
                label(text, "muted"),
                link(tr("Consertar"),
                     lambda one=issue: draft.do(edit.fixed(draft.floor, one))),  # type: ignore[misc]
            )  # fmt: skip
            line.setStretch(0, 1)
            self.body.addLayout(line)


def _where(side: shapes.Side, middle: tuple[float, float]) -> str:
    """Where a wall is, seen from the middle of the room."""
    x, y = (side.a[0] + side.b[0]) / 2 - middle[0], (side.a[1] + side.b[1]) / 2 - middle[1]
    if abs(x) > abs(y):
        return tr("à direita") if x > 0 else tr("à esquerda")
    return tr("embaixo") if y > 0 else tr("em cima")


def _far(dimension: Dimension) -> float:
    a, b = dimension.a, dimension.b
    return float(((a[0] - b[0]) ** 2 + (a[1] - b[1]) ** 2) ** 0.5)


def _dot(color: str, tokens: Tokens, *, usual: bool) -> QPixmap:
    made = QPixmap(44, 44)
    made.setDevicePixelRatio(2)
    made.fill(Qt.GlobalColor.transparent)
    painter = QPainter(made)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    painter.setPen(QPen(QColor(tokens.outline), 1.2))
    painter.setBrush(QColor(color))
    painter.drawEllipse(QRectF(2, 2, 18, 18))
    if usual:
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(tokens.text))
        painter.drawEllipse(QRectF(8.5, 8.5, 5, 5))
    painter.end()
    return made


@lru_cache(maxsize=64)
def _swatch(finish: str, tokens: Tokens) -> QPixmap:
    if finish:
        return QPixmap.fromImage(finishes.sample(finish, 62, 34, dark=tokens.dark))
    made = QPixmap(124, 68)
    made.setDevicePixelRatio(2)
    made.fill(QColor(tokens.surface))
    painter = QPainter(made)
    painter.setPen(QPen(QColor(tokens.outline), 1))
    painter.drawRect(QRectF(0.5, 0.5, 61, 33))
    painter.end()
    return made


@lru_cache(maxsize=256)
def piece_picture(kind: str, tokens: Tokens) -> QPixmap:
    size = SIZES[kind]
    wide, high, ratio = 58, 44, 2
    picture = QPixmap(wide * ratio, high * ratio)
    picture.setDevicePixelRatio(ratio)
    picture.fill(Qt.GlobalColor.transparent)
    painter = QPainter(picture)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    thing = Thing("x", kind, (0, 0), (size[0], max(size[1], 160)))
    half = thing.size[0] / 2, thing.size[1] / 2
    view = around((-half[0], -half[1], half[0], half[1]), QRectF(3, 3, wide - 6, high - 6))
    drawing.paint_thing(painter, view, thing, tokens)
    painter.end()
    return picture


__all__ = ["WIDTH", "LengthField", "PlanPanel", "piece_picture"]
