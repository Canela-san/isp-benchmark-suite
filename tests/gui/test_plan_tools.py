"""Every tool of the plan, with the pointer and the keyboard, and the numbers it leaves."""

from __future__ import annotations

import math
import time
from itertools import pairwise

import pytest

pytest.importorskip("PySide6")

from PySide6.QtCore import QEvent, QPoint, QPointF, Qt
from PySide6.QtGui import QPixmap, QWheelEvent
from PySide6.QtWidgets import QApplication
from pytestqt.qtbot import QtBot

from ispbench.domain import plan_edit as edit
from ispbench.domain import plan_shapes as shapes
from ispbench.domain.floorplan import Floor
from ispbench.gui.plan import drawing, showing
from ispbench.gui.plan.canvas import MapLayer, Pin, PlanCanvas
from ispbench.gui.plan.draft import CLIP, Draft
from ispbench.gui.plan.tools import all_tools
from ispbench.gui.theme import LIGHT
from tests.gui.hand import ALT, CTRL, SHIFT, Hand
from tests.plans import grid_home, make_plan, two_rooms

pytestmark = pytest.mark.gui


def board(qtbot: QtBot, floor: Floor | None = None) -> tuple[PlanCanvas, Hand]:
    canvas = PlanCanvas(LIGHT)
    qtbot.addWidget(canvas)
    canvas.resize(1100, 760)
    canvas.tools = all_tools(canvas)
    canvas.set_draft(Draft(make_plan(floor)))
    canvas.set_showing(showing.level("usual", plan=True))
    canvas.set_editing(True)
    canvas.use("select")
    canvas.show()
    QApplication.processEvents()
    return canvas, Hand(canvas)


def floor_of(canvas: PlanCanvas) -> Floor:
    assert canvas.draft is not None
    return canvas.draft.floor


def sizes(canvas: PlanCanvas) -> list[int]:
    floor = floor_of(canvas)
    return sorted(edit.shown(shapes.clear_length(floor, w, "axis")) for w in floor.walls)


# --- drawing with exact measures ------------------------------------------------------------------


@pytest.mark.parametrize("zoom", [1.0, 0.31, 4.7])
def test_a_wall_of_the_length_that_was_typed(qtbot: QtBot, zoom: float) -> None:
    canvas, hand = board(qtbot)
    canvas.zoom(zoom)
    canvas.use("wall")
    hand.click((2, 2))
    hand.over((4, 2.05))
    hand.write("3,543")
    floor = floor_of(canvas)
    assert len(floor.walls) == 1 and sizes(canvas) == [3543]
    a, b = floor.ends(floor.walls[0])
    assert a[1] == b[1]  # and level, though the hand was not


def test_a_room_measured_wall_by_wall_from_the_inside(qtbot: QtBot) -> None:
    """As with a tape: each wall as it reads inside. What was typed first is still so at the end."""
    canvas, hand = board(qtbot)
    canvas.use("wall")
    hand.click((2, 2))
    for toward, text in (((5, 2), "3,543"), ((5.6, 5), "2,871"), ((2, 5), "3,543")):
        hand.over(toward)
        hand.write(text)
    hand.click((2, 2))  # the last one closes, and is not typed
    floor = floor_of(canvas)
    assert len(floor.walls) == 4 and len(shapes.shape(floor).faces) == 1
    read = sorted(edit.shown(s.length) for s in shapes.sides(floor))
    assert read == [2871, 2871, 3543, 3543]
    assert canvas.naming.isVisible()
    hand.write("Quarto")
    assert [r.name for r in floor_of(canvas).rooms] == ["Quarto"]


def test_an_angle_and_a_length(qtbot: QtBot) -> None:
    canvas, hand = board(qtbot)
    canvas.use("wall")
    hand.click((2, 5))
    hand.over((4, 5))
    hand.write("2m5", enter=False)
    hand.key(Qt.Key.Key_Tab)
    hand.write("30")
    floor = floor_of(canvas)
    assert sizes(canvas) == [2500] and edit.angle_of(floor, floor.walls[0]) == pytest.approx(
        30, abs=0.1
    )


def test_what_is_not_a_length_is_said_and_not_done(qtbot: QtBot) -> None:
    canvas, hand = board(qtbot)
    canvas.use("wall")
    hand.click((2, 2))
    hand.over((4, 2))
    hand.write("3,5,4")
    assert "Não entendi" in canvas.entry.note.text() and not floor_of(canvas).walls
    hand.key(Qt.Key.Key_Escape)
    hand.write("354,3 cm", enter=False)
    assert canvas.entry.note.text() == "= 3,543 m"
    hand.write("")
    assert sizes(canvas) == [3543]


def test_a_room_by_its_width_and_height(qtbot: QtBot) -> None:
    canvas, hand = board(qtbot)
    canvas.use("room")
    hand.click((1, 1))
    hand.over((3, 3))
    hand.write("3,543", enter=False)
    hand.key(Qt.Key.Key_Tab)
    hand.write("2,9")
    hand.write("Sala")
    floor = floor_of(canvas)
    (face,) = shapes.shape(floor).faces
    assert sorted({edit.shown(s.length) for s in shapes.sides(floor)}) == [2900, 3543]
    assert face.area == 3543 * 2900 and floor.rooms[0].name == "Sala"
    # Another one against it shares the wall, and it is exact too.
    canvas.use("room")
    hand.drag([(4.7, 1), (6, 2), (7.7, 3)])
    hand.write("Quarto")
    assert len(shapes.shape(floor_of(canvas)).faces) == 2
    assert len(floor_of(canvas).walls) >= 7


def test_scribbling_still_works(qtbot: QtBot) -> None:
    canvas, hand = board(qtbot)
    canvas.use("wall")
    around = [
        (2, 2),
        (4, 2.1),
        (6, 1.95),
        (6.1, 3.5),
        (6, 5),
        (4, 5.1),
        (2.05, 4.9),
        (2, 3),
        (2.1, 2.1),
    ]
    path = [
        (a[0] + (b[0] - a[0]) * n / 8, a[1] + (b[1] - a[1]) * n / 8)
        for a, b in pairwise(around) for n in range(8)
    ]  # fmt: skip
    hand.drag([*path, around[-1]])
    assert len(shapes.shape(floor_of(canvas)).faces) == 1 and canvas.naming.isVisible()


def test_the_row_of_walls_goes_back_one_and_stops_with_esc(qtbot: QtBot) -> None:
    canvas, hand = board(qtbot)
    canvas.use("wall")
    for at in ((1, 1), (4, 1), (4, 4), (6, 4)):
        hand.click(at)
    assert len(floor_of(canvas).walls) == 3
    hand.key(Qt.Key.Key_Z, CTRL)
    assert len(floor_of(canvas).walls) == 2
    hand.click((2, 4))
    assert sizes(canvas) == [2000, 3000, 3000]
    hand.key(Qt.Key.Key_Escape)
    hand.click((8, 1))
    assert len(floor_of(canvas).walls) == 3  # another row begins
    hand.key(Qt.Key.Key_Escape)
    hand.key(Qt.Key.Key_Escape)
    assert canvas.tool is canvas.tools["select"]


def test_a_tape_that_does_not_close_offers_to_share_the_difference(qtbot: QtBot) -> None:
    canvas, hand = board(qtbot)
    offers: list[tuple[str, str, object]] = []
    canvas.offered.connect(lambda *offer: offers.append(offer))
    canvas.use("wall")
    hand.click((2, 2))
    for toward, text in (((5, 2), "4"), ((6, 5), "3"), ((2, 5), "3,976"), ((2.02, 2.4), "2,98")):
        hand.over(toward)
        hand.write(text)
    hand.key(Qt.Key.Key_Escape)
    ((text, _, close),) = offers
    assert "Faltam" in text and not shapes.closes(floor_of(canvas))
    assert callable(close)
    close()
    assert shapes.closes(floor_of(canvas))


# --- choosing and moving --------------------------------------------------------------------------


def test_the_length_of_a_wall_changed_after(qtbot: QtBot) -> None:
    canvas, hand = board(qtbot, two_rooms())
    hand.click((2, 0))
    assert canvas.draft is not None and len(canvas.draft.walls) == 1
    hand.write("3,543")
    assert canvas.draft.length is not None and edit.shown(canvas.draft.length) == 3543
    right = max(x for x, _ in floor_of(canvas).corners.values())
    assert right == 8000 - 3850 + 3543  # the other room went along with its size
    canvas.draft.undo()
    canvas.draft.keys.push = False
    hand.click((2, 0))
    hand.write("3,543")
    assert max(x for x, _ in floor_of(canvas).corners.values()) == 8000


def test_a_click_on_a_number_is_to_change_it(qtbot: QtBot) -> None:
    canvas, hand = board(qtbot, two_rooms())
    words = [w for w in canvas._words if getattr(w.key, "kind", "") == "side" and w.at is not None]
    assert len(words) == 4  # the equal sides of a room are written once
    at = words[0].at
    assert at is not None
    x, y = canvas.view.to_plan(at)
    hand.twice((x / 1000, y / 1000))
    assert canvas.entry.isVisible()
    hand.write("2,5")
    assert 2500 in {edit.shown(s.length) for s in shapes.sides(floor_of(canvas))}


def test_a_wall_pulled_takes_the_neighbors(qtbot: QtBot) -> None:
    canvas, hand = board(qtbot, two_rooms())
    canvas.draft.keys.step = 100  # type: ignore[union-attr]
    hand.drag([(4, 3), (4.3, 3.2), (4.96, 3.5)])
    floor = floor_of(canvas)
    assert (5000, 0) in floor.corners.values() and (5000, 4000) in floor.corners.values()
    assert len(floor.walls) == 7 and len(floor.openings) == 1
    assert canvas.draft is not None and len(canvas.draft.past) == 1  # one pull, one step back
    canvas.draft.undo()
    hand.drag([(4, 3), (4.4, 3), (4.96, 3)], CTRL)
    assert len(floor_of(canvas).walls) == 9  # alone


def test_a_corner_goes_where_it_is_pulled(qtbot: QtBot) -> None:
    canvas, hand = board(qtbot, two_rooms())
    hand.click((2, 0))
    hand.drag([(0, 0), (-0.5, 0.2), (-1, 0.04)])
    assert (-1000, 0) in floor_of(canvas).corners.values()  # level with the one it was in line with
    hand.click((0, 2))
    assert len(floor_of(canvas).walls) == 7


def test_the_rectangle_the_arrows_and_the_eraser(qtbot: QtBot) -> None:
    canvas, hand = board(qtbot, edit.with_device(two_rooms(), "router", (6000, 1000)))
    hand.drag([(-0.6, -0.6), (3, 3), (4.4, 4.4)])
    assert canvas.draft is not None and len(canvas.draft.chosen) == 4
    hand.click((6, 1))
    canvas.draft.keys.step = 10
    hand.key(Qt.Key.Key_Right)
    hand.key(Qt.Key.Key_Down, SHIFT)
    assert floor_of(canvas).devices[0].at == (6010, 1100)
    hand.click((4, 3), SHIFT)
    assert len(canvas.draft.chosen) == 2
    hand.key(Qt.Key.Key_Delete)
    assert not floor_of(canvas).devices and len(floor_of(canvas).walls) == 4


def test_copy_paste_turn_and_the_way_back(qtbot: QtBot) -> None:
    canvas, hand = board(qtbot, two_rooms())
    before = floor_of(canvas)
    hand.click((2, 3))  # inside the bedroom
    assert canvas.draft is not None and canvas.draft.single is not None
    hand.key(Qt.Key.Key_C, CTRL)
    assert CLIP.piece is not None and len(CLIP.piece.walls) == 4
    canvas.fit()
    canvas.pointer = (14_000.0, 2000.0)
    hand.key(Qt.Key.Key_V, CTRL)
    assert len(floor_of(canvas).walls) == 11
    hand.key(Qt.Key.Key_G)
    hand.key(Qt.Key.Key_D, CTRL)
    for _ in range(3):
        hand.key(Qt.Key.Key_Z, CTRL)
    assert floor_of(canvas) == before
    hand.key(Qt.Key.Key_Z, CTRL | SHIFT)
    assert len(floor_of(canvas).walls) == 11


# --- the other tools ------------------------------------------------------------------------------


def test_doors_and_windows_only_on_walls(qtbot: QtBot) -> None:
    canvas, hand = board(qtbot, two_rooms())
    canvas.use("door")
    hand.click((2, 2))
    assert len(floor_of(canvas).openings) == 1  # the one there was
    hand.write("0,72")
    hand.click((1, 0.2))
    door = floor_of(canvas).openings[-1]
    assert (door.kind, door.width) == ("door", 720)
    canvas.use("window")
    hand.click((6.05, 0.02))
    window = floor_of(canvas).openings[-1]
    assert window.is_window and window.at + window.width / 2 == 2000  # it held on to the middle
    canvas.use("select")
    hand.drag([(1, 0), (1.5, 0), (3.95, 2.9)])  # to another wall
    moved = next(o for o in floor_of(canvas).openings if o.id == door.id)
    assert moved.wall != door.wall


def test_the_ruler_leaves_nothing_unless_asked(qtbot: QtBot) -> None:
    canvas, hand = board(qtbot, two_rooms())
    canvas.use("ruler")
    hand.drag([(1, 1), (2, 1), (3, 1)])
    assert not floor_of(canvas).dimensions
    hand.click((1, 2))
    hand.drag([(1, 2), (2, 2.05), (3, 2.02)], SHIFT)
    (kept,) = floor_of(canvas).dimensions
    assert (kept.a, kept.b) == ((1000, 2000), (3000, 2000))


def test_the_router_moves_and_the_repeaters_add_up(qtbot: QtBot) -> None:
    canvas, hand = board(qtbot, two_rooms())
    canvas.use("device")
    hand.click((1, 1))
    hand.click((2, 1))
    assert [d.at for d in floor_of(canvas).devices] == [(2000, 1000)]
    assert canvas.draft is not None
    canvas.draft.options.device = "repeater"
    hand.click((6, 1))
    hand.click((7, 1))
    assert [d.kind for d in floor_of(canvas).devices] == ["router", "repeater", "repeater"]


def test_a_bed_goes_against_the_wall(qtbot: QtBot) -> None:
    canvas, hand = board(qtbot, two_rooms())
    canvas.draft.options.thing = "bed"
    canvas.use("thing")
    hand.click((2, 1.1))
    bed = floor_of(canvas).things[0]
    assert bed.at == (2000, 75 + 990) and bed.angle == 0
    hand.click((6, 2), ALT)
    assert floor_of(canvas).things[1].at == pytest.approx((6000, 2000), abs=15)


def test_words_go_to_the_room_or_stay_as_a_note(qtbot: QtBot) -> None:
    canvas, hand = board(qtbot, two_rooms())
    canvas.known_rooms = lambda: ["Suíte", "Sala"]
    canvas.use("text")
    hand.click((1, 1))
    assert canvas.naming.field.text() == "Quarto"
    canvas.naming.field.clear()
    hand.write("Suite")
    assert {r.name for r in floor_of(canvas).rooms} == {"Suite", "Sala"}
    hand.click((9, 1))
    hand.write("Quadro de luz")
    assert floor_of(canvas).notes[0].text == "Quadro de luz"
    hand.click((9, 3))
    hand.key(Qt.Key.Key_Escape)
    assert not canvas.naming.isVisible() and len(floor_of(canvas).notes) == 1


def test_a_letter_picks_the_tool(qtbot: QtBot) -> None:
    canvas, hand = board(qtbot, two_rooms())
    picked: list[str] = []
    canvas.tool_changed.connect(picked.append)
    for letter in "PCDJMRTFBHV":
        hand.write(letter.lower(), enter=False)
    assert picked == ["wall", "room", "door", "window", "ruler", "device", "text", "thing",
                      "floor", "hand", "select"]  # fmt: skip
    canvas.letters = False
    hand.write("p", enter=False)
    assert canvas.tool is canvas.tools["select"]


# --- coming closer --------------------------------------------------------------------------------


def wheel(canvas: PlanCanvas, at: QPointF, turn: int, keys: Qt.KeyboardModifier,
          fingers: QPoint | None = None) -> None:  # fmt: skip
    phase = Qt.ScrollPhase.NoScrollPhase if fingers is None else Qt.ScrollPhase.ScrollUpdate
    event = QWheelEvent(
        at, QPointF(canvas.mapToGlobal(at.toPoint())), fingers or QPoint(), QPoint(0, turn),
        Qt.MouseButton.NoButton, keys, phase, False,
    )  # fmt: skip
    QApplication.sendEvent(canvas, event)


def test_the_wheel_comes_closer_to_what_is_under_the_pointer(qtbot: QtBot) -> None:
    canvas, hand = board(qtbot, two_rooms())
    none = Qt.KeyboardModifier.NoModifier
    at = canvas.to_screen((6, 1))
    before = canvas.view.scale
    for _ in range(12):
        wheel(canvas, at, 120, none)
    assert canvas.view.scale > before * 5
    still = canvas.to_screen((6, 1))
    assert (still - at).manhattanLength() < 0.01
    for _ in range(40):
        wheel(canvas, at, 120, none)
    assert canvas.view.scale == 1.0  # a pixel for each millimeter, and no closer
    here = canvas.view
    wheel(canvas, at, 30, none, QPoint(12, -40))  # two fingers move the sheet
    assert canvas.view.scale == here.scale and canvas.view.x < here.x and canvas.view.y > here.y
    wheel(canvas, at, 30, CTRL, QPoint(0, -40))
    hand.write("0", enter=False)
    assert canvas.view.scale == pytest.approx(before)
    hand.click((6, 0))
    hand.write("z", enter=False)
    assert canvas.view.scale > before


def test_the_sheet_follows_the_hand_with_the_space_bar(qtbot: QtBot) -> None:
    canvas, hand = board(qtbot, two_rooms())
    hand.hold(Qt.Key.Key_Space, " ", down=True)
    before = canvas.view
    start, end = canvas.to_screen((2, 2)), canvas.to_screen((3, 2))
    hand.drag([(2, 2), (3, 2)])
    hand.hold(Qt.Key.Key_Space, " ", down=False)
    moved = (before.x - canvas.view.x) * before.scale
    assert moved == pytest.approx(end.x() - start.x(), abs=1)
    assert floor_of(canvas) == two_rooms()


# --- words ----------------------------------------------------------------------------------------


@pytest.mark.parametrize("size", [(700, 500), (1100, 760), (1700, 1000)])
@pytest.mark.parametrize("closer", [1.0, 2.5])
def test_no_word_covers_another_nor_a_point(
    qtbot: QtBot, size: tuple[int, int], closer: float
) -> None:
    floor = grid_home(4, 2, 3000, 3500)
    names = ["Sala de estar", "Quarto 1", "Quarto 2", "Banheiro", "Cozinha", "Área de serviço",
             "Escritório", "Suíte"]  # fmt: skip
    for n, name in enumerate(names):
        floor = edit.with_room(floor, (1500 + n % 4 * 3000, 1750 + n // 4 * 3500), name)
    canvas, _ = board(qtbot, floor)
    canvas.resize(*size)
    canvas.set_editing(False)
    pins = [Pin(str(n), (0.6 + n % 10 * 1.2, 0.6 + n // 10 * 1.9), f"{200 + n},5 Mbps", "")
            for n in range(40)]  # fmt: skip
    canvas.set_map(MapLayer(pins=pins, values={r.id: "210,4 Mbps" for r in floor.rooms}))
    canvas.set_showing(showing.level("all"))
    QApplication.processEvents()
    canvas.zoom(closer)
    canvas.refresh()
    canvas.grab()
    placed = [w for w in canvas._words if w.at is not None]
    assert placed
    for i, one in enumerate(placed):
        assert not any(one.box.intersects(two.box) for two in placed[i + 1 :])
        for pin in pins:
            assert not one.box.contains(canvas.to_screen(pin.at)), (one.lines, pin)
    if closer == 1.0 and size[0] == 700:
        assert canvas.hidden_words > 0  # and it is said


def test_clean_has_no_words_at_all(qtbot: QtBot) -> None:
    canvas, hand = board(qtbot, edit.with_note(two_rooms(), "Quadro", (1000, 1000)))
    toggled: list[bool] = []
    canvas.words_toggled.connect(lambda: toggled.append(True))
    canvas.set_editing(False)
    for level in ("clean", "usual"):
        canvas.set_showing(showing.level(level))
        QApplication.processEvents()
        assert bool([w for w in canvas._words if w.at is not None]) is (level == "usual")
    canvas.set_showing(showing.level("all").quiet)
    QApplication.processEvents()
    assert not [w for w in canvas._words if w.at is not None]
    hand.hold(Qt.Key.Key_L, "l", down=True)
    hand.hold(Qt.Key.Key_L, "l", down=False)
    assert len(toggled) == 1  # a tap
    hand.hold(Qt.Key.Key_L, "l", down=True)
    canvas._peek = time.monotonic() - 1
    hand.hold(Qt.Key.Key_L, "l", down=False)
    assert len(toggled) == 3  # a look, and back


# --- fast enough ----------------------------------------------------------------------------------


def test_the_board_follows_the_hand_in_a_very_big_home(qtbot: QtBot) -> None:
    canvas, hand = board(qtbot, grid_home(12, 11))
    canvas.grab()
    start = time.perf_counter()
    for step in range(20):
        canvas.zoom(1.02 if step % 2 else 0.98)
        canvas.set_view(canvas.view.moved(3, 2))
        canvas.grab()
    each = (time.perf_counter() - start) / 20
    assert each < 0.05, each  # a picture that moves along, drawn again when the hand stops
    start = time.perf_counter()
    canvas._redraw()
    canvas.grab()
    assert time.perf_counter() - start < 0.6
    assert math.isfinite(canvas.view.scale)
    del hand


def test_pulling_draws_only_what_moves(qtbot: QtBot, monkeypatch: pytest.MonkeyPatch) -> None:
    """The whole home is drawn when the hand starts, however long it moves; and what the screen
    shows in between is what a whole drawing would show."""
    canvas, hand = board(qtbot, grid_home(4, 4))
    canvas.set_showing(showing.level("clean", plan=True))
    canvas.grab()
    drawn: list[int] = []
    whole = PlanCanvas._draw_layer

    def noted(self: PlanCanvas, draws: drawing.Draws = drawing.ALL) -> QPixmap:
        drawn.append(len(draws.names))
        return whole(self, draws)

    monkeypatch.setattr(PlanCanvas, "_draw_layer", noted)
    hand.over((5.0, 6.0))
    hand._send(QEvent.Type.MouseButtonPress, (5.0, 6.0), ALT)
    for step in range(1, 25):
        hand._send(QEvent.Type.MouseMove, (5.0 + step / 40, 6.0), ALT)
        canvas.grab()
    preview = canvas.preview
    assert preview is not None and preview != floor_of(canvas)
    assert len(drawn) <= 2, drawn
    canvas.tool = None  # its handles and its lengths are only there while it holds something
    pulled = canvas.grab().toImage()
    assert canvas.draft is not None
    canvas.preview = None
    canvas.draft.do(preview)
    still = canvas.grab().toImage()
    places = [(x, y) for x in range(30, pulled.width() - 4, 4)
              for y in range(30, pulled.height() - 4, 4)]  # fmt: skip
    different = sum(abs(pulled.pixelColor(*p).lightness() - still.pixelColor(*p).lightness()) > 60
                    for p in places)  # fmt: skip
    assert different < len(places) / 500
