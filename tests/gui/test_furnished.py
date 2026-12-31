"""The furniture, the floors and the home in three dimensions, as they are painted."""

from __future__ import annotations

import math
from itertools import pairwise

import pytest

pytest.importorskip("PySide6")

from PySide6.QtCore import Qt
from PySide6.QtGui import QColor, QImage, QPainter
from pytestqt.qtbot import QtBot

from ispbench.domain import plan_edit as edit
from ispbench.domain.floorplan import MATERIALS, Floor, Thing
from ispbench.domain.furniture import FINISHES, GROUPS, KINDS, TONES
from ispbench.gui.plan import finishes, furniture, names, volumes
from ispbench.gui.plan.model_view import ModelDialog, ModelView
from ispbench.gui.plan.view import View
from ispbench.gui.theme import DARK, LIGHT, Tokens
from tests.gui.test_plan_tools import board, floor_of
from tests.plans import make_plan, two_rooms

pytestmark = pytest.mark.gui


def painted(kind: str, t: Tokens, *, colored: bool = True) -> QImage:
    image = QImage(96, 96, QImage.Format.Format_ARGB32_Premultiplied)
    image.fill(Qt.GlobalColor.transparent)
    p = QPainter(image)
    furniture.paint(p, kind, 96, 96, t, ink=QColor(t.text), colored=colored)
    p.end()
    return image


def test_everything_has_a_name() -> None:
    assert set(names.THINGS) == {k.id for k in KINDS}
    assert {k.group for k in KINDS} == set(names.GROUPS) == set(GROUPS)
    assert set(names.TONES) == set(TONES) and set(names.FINISHES) == set(FINISHES)
    assert {key for key, _, _ in names.MATERIALS} == set(MATERIALS)


@pytest.mark.parametrize("t", [LIGHT, DARK], ids=["light", "dark"])
def test_no_two_pieces_look_the_same(t: Tokens) -> None:
    seen: dict[bytes, str] = {}
    for kind in KINDS:
        bits = bytes(painted(kind.id, t).constBits())
        assert any(bits), kind.id
        assert bits not in seen, f"{kind.id} = {seen.get(bits)}"
        seen[bits] = kind.id
        assert bytes(painted(kind.id, t, colored=False).constBits()) != bits


@pytest.mark.parametrize("finish", [f for f in FINISHES if f])
def test_a_floor_repeats_without_a_seam_of_another_color(finish: str) -> None:
    for t in (LIGHT, DARK):
        image = finishes.brush(finish, View(0, 0, 0.05), dark=t.dark).textureImage()
        middle = finishes.color_of(finish, dark=t.dark)
        near = [abs(image.pixelColor(x, x).lightness() - middle.lightness())
                for x in range(0, image.width(), 5)]  # fmt: skip
        assert not image.isNull() and sum(near) / len(near) < 45


def test_the_bucket_covers_the_floor_and_takes_it_out(qtbot: QtBot) -> None:
    canvas, hand = board(qtbot, two_rooms())
    canvas.draft.options.finish = "tile"
    canvas.use("floor")
    hand.click((2, 2))
    assert [r.finish for r in floor_of(canvas).rooms] == ["tile", ""]
    canvas.grab()
    hand.click((2, 2))
    assert [r.finish for r in floor_of(canvas).rooms] == ["", ""]


def test_a_piece_keeps_the_color_chosen(qtbot: QtBot) -> None:
    canvas, hand = board(qtbot, two_rooms())
    canvas.draft.options.thing, canvas.draft.options.color = "armchair", "blue"
    canvas.use("thing")
    hand.click((2, 2))
    assert [(x.kind, x.color) for x in floor_of(canvas).things] == [("armchair", "blue")]


def furnished() -> Floor:
    floor = edit.with_finish(two_rooms(), (2000, 2000), "wood", "")
    for i, kind in enumerate(KINDS):
        at = 700 + i % 9 * 820, 700 + i // 9 * 330
        floor = edit.with_thing(floor, kind.id, at, 15 * i)
    return edit.with_device(floor, "router", (500, 500))


def test_nothing_is_left_out_of_the_model() -> None:
    floor = furnished()
    pieces = volumes.pieces_of(floor)
    assert len(pieces) > len(floor.walls) + 60
    for turn in range(12):
        order = volumes.in_order(pieces, turn * math.pi / 6)
        assert len(order) == len(pieces) and {id(p) for p in order} == {id(p) for p in pieces}


def test_what_is_nearer_is_painted_later() -> None:
    row = [volumes.thing_piece(Thing(str(i), "box", (0, i * 1000), (600, 600))) for i in range(5)]
    for azimuth, step in ((0.0, 1), (math.pi, -1), (0.4, 1), (math.pi + 0.4, -1)):
        order = [row.index(p) for p in volumes.in_order(row[::-1], azimuth)]
        assert all(b - a == step for a, b in pairwise(order))


def test_the_model_turns_and_comes_closer(qtbot: QtBot) -> None:
    dialog = ModelDialog(make_plan(furnished()), "f1", None, LIGHT)
    qtbot.addWidget(dialog)
    dialog.show()
    view = dialog.view
    before = view.picture(600)
    was = view.azimuth
    qtbot.keyClick(view, Qt.Key.Key_Left)
    qtbot.keyClicks(view, "+")
    assert view.azimuth != was and view.zoom > 1
    assert view.picture(600) != before
    view.turn(0, 9)
    assert view.tilt < math.pi / 2
    view.set_whole(True)
    assert max(b.high for p in view._pieces for b in p.blocks) >= volumes.WHOLE_MM
    assert not dialog.colors.isVisible()


def test_an_empty_home_has_nothing_to_show(qtbot: QtBot) -> None:
    view = ModelView(DARK)
    qtbot.addWidget(view)
    view.show_floor(Floor(id="f1"), None)
    assert not view.picture(300).isNull()
