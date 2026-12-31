"""The home as a small model seen from above and from one side: what stands on the floor, how high
it is, and what hides what. Only shapes and their order; ``model_view`` paints them."""

from __future__ import annotations

import math
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field, replace

from ispbench.domain import plan_shapes as shapes
from ispbench.domain.floorplan import Floor, Opening, Thing, Wall
from ispbench.domain.furniture import kind_of

Flat = tuple[tuple[float, float], ...]
LOW_MM, WHOLE_MM = 1100, 2600
"""The walls cut, to see inside; and whole."""
SILL_MM, DOOR_MM, RAIL_MM, MURET_MM = 900, 2050, 1000, 900


@dataclass(frozen=True, slots=True)
class Block:
    """A shape of the floor that goes up from ``low`` to ``high``."""

    ring: Flat
    low: float
    high: float
    what: str
    """``wall``, ``glass``, ``leaf``, or a color of the furniture."""
    thing: Thing | None = None
    """What it is a part of."""
    marked: bool = False
    """The marks of the drawing go on top of it."""


@dataclass(slots=True)
class Piece:
    """What is drawn together: a wall, or a sofa with all of its parts."""

    ring: Flat
    blocks: list[Block] = field(default_factory=list)


Box = tuple[float, float, float, float, float, float, str]
"""``x, y, width, depth`` in shares of the piece, from and up to which height in millimeters, and
the color."""


def _seat(x: float, y: float, w: float, h: float, back: str) -> tuple[Box, ...]:
    thin = {"up": (x, y, w, h * 0.2), "down": (x, y + h * 0.8, w, h * 0.2),
            "left": (x, y, w * 0.2, h), "right": (x + w * 0.8, y, w * 0.2, h)}[back]  # fmt: skip
    return ((x, y, w, h, 380, 440, "light"), (*thin, 440, 860, "deep"))


def _bed(tall: int = 430) -> tuple[Box, ...]:
    return ((0, 0.03, 1, 0.97, 0, tall, "white"), (0, 0, 1, 0.045, 0, 1000, "wood"),
            (0.08, 0.08, 0.38, 0.15, tall, tall + 110, "light"),
            (0.54, 0.08, 0.38, 0.15, tall, tall + 110, "light"),
            (0, 0.3, 1, 0.7, tall, tall + 60, "base"))  # fmt: skip


def _table(high: int, x: float = 0, y: float = 0, w: float = 1, h: float = 1) -> tuple[Box, ...]:
    leg = 0.05
    return (*((x + (w - leg) * i, y + (h - leg) * j, leg, leg, 0, high - 45, "deep")
              for i in (0, 1) for j in (0, 1)),
            (x, y, w, h, high - 45, high, "base"))  # fmt: skip


PARTS: Mapping[str, tuple[Box, ...]] = {
    "sofa": ((0, 0, 1, 0.28, 0, 800, "deep"), (0, 0.28, 0.09, 0.72, 0, 620, "deep"),
             (0.91, 0.28, 0.09, 0.72, 0, 620, "deep"), (0.09, 0.28, 0.82, 0.72, 0, 400, "base"),
             (0.1, 0.29, 0.395, 0.68, 400, 470, "light"),
             (0.505, 0.29, 0.395, 0.68, 400, 470, "light")),
    "corner_sofa": ((0, 0, 1, 0.14, 0, 800, "deep"), (0, 0.14, 0.09, 0.86, 0, 800, "deep"),
                    (0.93, 0.14, 0.07, 0.36, 0, 620, "deep"),
                    (0.09, 0.14, 0.84, 0.36, 0, 440, "light"),
                    (0.09, 0.5, 0.25, 0.5, 0, 440, "light")),
    "armchair": ((0, 0, 1, 0.28, 0, 850, "deep"), (0, 0.28, 0.18, 0.7, 0, 620, "deep"),
                 (0.82, 0.28, 0.18, 0.7, 0, 620, "deep"), (0.18, 0.28, 0.64, 0.7, 0, 440, "light")),
    "tv": ((0, 0.2, 1, 0.8, 0, 480, "base"), (0.14, 0.05, 0.72, 0.12, 520, 1250, "black")),
    "piano": ((0, 0, 1, 0.62, 0, 1200, "base"), (0, 0.62, 1, 0.38, 560, 720, "deep"),
              (0.06, 0.68, 0.88, 0.26, 720, 735, "white")),
    "bed": _bed(), "king_bed": _bed(),
    "single_bed": ((0, 0.03, 1, 0.97, 0, 430, "white"), (0, 0, 1, 0.045, 0, 950, "wood"),
                   (0.14, 0.08, 0.72, 0.15, 430, 530, "light"),
                   (0, 0.3, 1, 0.7, 430, 490, "base")),
    "bunk_bed": ((0, 0, 0.88, 1, 0, 420, "white"), (0, 0.3, 0.88, 0.7, 420, 470, "blue"),
                 *((x, y, 0.07, 0.04, 0, 1650, "base") for x in (0.0, 0.81) for y in (0.0, 0.96)),
                 (0, 0, 0.88, 1, 1230, 1400, "white"), (0, 0.3, 0.88, 0.7, 1400, 1450, "blue")),
    "crib": ((0.06, 0.04, 0.88, 0.92, 0, 480, "white"), (0, 0, 1, 0.05, 0, 950, "wood"),
             (0, 0.95, 1, 0.05, 0, 950, "wood"), (0.09, 0.4, 0.82, 0.52, 480, 530, "base")),
    "nightstand": ((0, 0, 1, 1, 0, 500, "base"), (0.4, 0.36, 0.2, 0.22, 500, 640, "deep"),
                   (0.26, 0.2, 0.48, 0.54, 640, 860, "yellow")),
    "lamp": ((0.28, 0.28, 0.44, 0.44, 0, 40, "deep"), (0.46, 0.46, 0.08, 0.08, 40, 1250, "deep"),
             (0.12, 0.12, 0.76, 0.76, 1250, 1600, "base")),
    "table": _table(760), "coffee_table": _table(400), "desk": (
        *_table(750), (0.3, 0.1, 0.4, 0.05, 800, 1150, "black"),
        (0.46, 0.1, 0.08, 0.08, 750, 800, "black"), (0.33, 0.52, 0.3, 0.2, 750, 775, "white"),
        (0.06, 0.3, 0.14, 0.4, 750, 760, "white")),
    "corner_desk": ((0, 0, 1, 0.42, 705, 750, "base"), (0, 0.42, 0.4, 0.58, 705, 750, "base"),
                    (0, 0, 0.05, 0.05, 0, 705, "deep"), (0.95, 0, 0.05, 0.05, 0, 705, "deep"),
                    (0, 0.95, 0.05, 0.05, 0, 705, "deep"), (0.45, 0.05, 0.32, 0.03, 790, 1130,
                                                            "black")),
    "vanity": (*_table(760), (0.3, 0.0, 0.4, 0.08, 760, 1400, "blue")),
    "dining": (*(b for x in (0.17, 0.42, 0.67) for b in _seat(x, 0, 0.16, 0.24, "up")),
               *_table(760, 0.08, 0.2, 0.84, 0.6),
               *(b for x in (0.17, 0.42, 0.67) for b in _seat(x, 0.76, 0.16, 0.24, "down"))),
    "round_table": (*_seat(0.37, 0, 0.26, 0.27, "up"), *_seat(0, 0.37, 0.27, 0.26, "left"),
                    (0.45, 0.45, 0.1, 0.1, 0, 715, "deep"),
                    *_seat(0.73, 0.37, 0.27, 0.26, "right"),
                    *_seat(0.37, 0.73, 0.26, 0.27, "down")),
    "chair": _seat(0, 0, 1, 1, "up"),
    "office_chair": ((0.42, 0.42, 0.16, 0.16, 0, 420, "black"),
                     (0.16, 0.2, 0.68, 0.66, 420, 520, "base"),
                     (0.18, 0.08, 0.64, 0.14, 520, 1000, "deep")),
    "toilet": ((0, 0, 1, 0.3, 0, 780, "base"), (0.12, 0.3, 0.76, 0.66, 0, 400, "base"),
               (0.22, 0.4, 0.56, 0.48, 400, 415, "light")),
    "shower": ((0, 0, 1, 1, 0, 60, "white"), (0.46, 0, 0.08, 0.04, 60, 2000, "gray"),
               (0.4, 0.04, 0.2, 0.16, 1950, 2000, "gray"), (0.97, 0, 0.03, 1, 60, 1900, "pane")),
    "car": ((0, 0.12, 0.08, 0.18, 0, 560, "black"), (0.92, 0.12, 0.08, 0.18, 0, 560, "black"),
            (0, 0.7, 0.08, 0.18, 0, 560, "black"), (0.92, 0.7, 0.08, 0.18, 0, 560, "black"),
            (0.03, 0, 0.94, 1, 200, 820, "base"), (0.13, 0.32, 0.74, 0.5, 820, 1300, "blue"),
            (0.16, 0.38, 0.68, 0.38, 1300, 1420, "base")),
    "bench": ((0.05, 0.1, 0.05, 0.8, 0, 400, "deep"), (0.9, 0.1, 0.05, 0.8, 0, 400, "deep"),
              (0, 0, 1, 1, 400, 450, "base")),
    "parasol": ((0.48, 0.48, 0.04, 0.04, 0, 2150, "white"),),
    "doghouse": ((0, 0, 1, 1, 0, 520, "wood"), (0.0, 0, 1, 1, 520, 640, "base"),
                 (0.2, 0, 0.6, 1, 640, 760, "base")),
    "stairs": tuple((0, 1 - (i + 1) / 14, 1, 1 / 14, 0, 190 * (i + 1), "base")
                    for i in range(14)),
}  # fmt: skip
ROUND = ("plant", "tree", "bush")


def around(ring: Sequence[Sequence[float]]) -> Flat:
    """The same shape, always the same way around, so that each side knows where it looks."""
    area = sum(a[0] * b[1] - b[0] * a[1] for a, b in zip(ring, [*ring[1:], ring[0]], strict=True))
    made = tuple((float(p[0]), float(p[1])) for p in ring)
    return made if area >= 0 else made[::-1]


def _rect(x: float, y: float, w: float, h: float) -> Flat:
    return (x, y), (x + w, y), (x + w, y + h), (x, y + h)


def _placed(thing: Thing, ring: Sequence[tuple[float, float]]) -> Flat:
    """From shares of the piece to the home."""
    turn = math.radians(thing.angle)
    cos, sin = math.cos(turn), math.sin(turn)
    made = []
    for x, y in ring:
        px, py = (x - 0.5) * thing.size[0], (y - 0.5) * thing.size[1]
        if thing.flip:
            px = -px
        made.append((thing.at[0] + px * cos - py * sin, thing.at[1] + px * sin + py * cos))
    return tuple(made)


def _circle(x: float, y: float, r: float, sides: int = 14) -> Flat:
    steps = [2 * math.pi * i / sides for i in range(sides)]
    return tuple((x + r * math.cos(a), y + r * math.sin(a)) for a in steps)


def thing_piece(thing: Thing) -> Piece:
    tall = kind_of(thing.kind).tall
    piece = Piece(_placed(thing, _rect(0, 0, 1, 1)))
    if thing.kind in ROUND:
        x, y = thing.at
        r = min(thing.size) / 2
        trunk = tall * (0.35 if thing.kind != "bush" else 0.05)
        foot = _circle(x, y, r * (0.12 if thing.kind == "tree" else 0.4), 10)
        piece.blocks.append(Block(foot, 0, trunk, "dark", thing))
        steps = 7
        for i in range(steps):
            wide = math.sin(math.pi * (0.16 + 0.78 * (i + 0.5) / steps)) * r
            low = trunk + (tall - trunk) * i / steps
            shade = "deep" if i < 2 else "base" if i < 5 else "light"
            piece.blocks.append(
                Block(_circle(x, y, wide), low, low + (tall - trunk) / steps, shade, thing)
            )
        return piece
    parts = PARTS.get(thing.kind)
    if parts is None:
        piece.blocks.append(Block(piece.ring, 0, tall, "base", thing, marked=True))
        return piece
    for left, top, w, h, under, over, color in parts:
        ring = _placed(thing, _rect(left, top, w, h))
        piece.blocks.append(Block(ring, under, over, color, thing))
    if thing.kind == "parasol":
        ring = _placed(thing, _circle(0.5, 0.5, 0.5, 8))
        piece.blocks.append(Block(ring, 2100, 2200, "base", thing, marked=True))
    elif thing.kind == "round_table":
        ring = _placed(thing, _circle(0.5, 0.5, 0.31, 20))
        piece.blocks.append(Block(ring, 715, 760, "base", thing))
    return piece


def _slice(floor: Floor, wall: Wall, start: float, end: float, thick: float) -> Flat:
    a, b = floor.ends(wall)
    ux, uy = shapes.direction(a, b)
    nx, ny = -uy * thick / 2, ux * thick / 2
    p, q = (a[0] + ux * start, a[1] + uy * start), (a[0] + ux * end, a[1] + uy * end)
    return ((p[0] + nx, p[1] + ny), (q[0] + nx, q[1] + ny), (q[0] - nx, q[1] - ny),
            (p[0] - nx, p[1] - ny))  # fmt: skip


def _opening_piece(floor: Floor, wall: Wall, opening: Opening, cut: float) -> Piece | None:
    start, end = float(opening.at), float(opening.at + opening.width)
    ring = _slice(floor, wall, start, end, wall.thick)
    piece = Piece(ring)
    if opening.kind == "window":
        piece.blocks.append(Block(ring, 0, min(SILL_MM, cut), "wall"))
        glass = _slice(floor, wall, start, end, 40)
        if cut > SILL_MM:
            piece.blocks.append(Block(glass, SILL_MM, min(cut, DOOR_MM), "pane"))
    elif opening.kind == "wide_window":
        piece.blocks.append(Block(_slice(floor, wall, start, end, 40), 0, min(cut, DOOR_MM),
                                  "pane"))  # fmt: skip
    elif opening.kind == "garage":
        piece.blocks.append(Block(_slice(floor, wall, start, end, 60), 0, min(cut, DOOR_MM),
                                  "gray"))  # fmt: skip
    if cut > DOOR_MM:
        piece.blocks.append(Block(ring, DOOR_MM, cut, "wall"))
    return piece if piece.blocks else None


def _leaf_piece(floor: Floor, wall: Wall, opening: Opening, cut: float) -> Piece | None:
    """The door, open as on the drawing."""
    if opening.kind != "door":
        return None
    a, b = floor.ends(wall)
    ux, uy = shapes.direction(a, b)
    side = 1 if opening.other_side else -1
    nx, ny = -uy * side, ux * side
    along = opening.at + (opening.width if opening.far_hinge else 0)
    x, y = a[0] + ux * along, a[1] + uy * along
    back = -20 if opening.far_hinge else 20
    far = opening.width
    ring = ((x, y), (x + ux * back * 2, y + uy * back * 2),
            (x + ux * back * 2 + nx * far, y + uy * back * 2 + ny * far),
            (x + nx * far, y + ny * far))  # fmt: skip
    return Piece(ring, [Block(ring, 0, min(cut, DOOR_MM), "wood")])


def pieces_of(floor: Floor, *, whole: bool = False, things: bool = True) -> list[Piece]:
    """All that stands on a floor."""
    cut = WHOLE_MM if whole else LOW_MM
    made = shapes.shape(floor)
    found: list[Piece] = []
    joints: set[str] = set()
    for wall in floor.walls:
        if wall.material == "open":
            continue
        if wall.over:
            size = floor.length(wall)
            ring = _slice(floor, wall, 0, size, wall.thick if wall.material == "low" else 50)
            low = wall.material == "low"
            found.append(Piece(ring, [Block(ring, 0, min(cut, MURET_MM if low else RAIL_MM),
                                            "wall" if low else "pane")]))  # fmt: skip
            continue
        joints |= {wall.a, wall.b}
        for polygon in made.pieces[wall.id]:
            found.append(Piece(polygon, [Block(polygon, 0, cut, "wall")]))
        for opening in floor.openings:
            if opening.wall == wall.id:
                for piece in (_opening_piece(floor, wall, opening, cut),
                              _leaf_piece(floor, wall, opening, cut)):  # fmt: skip
                    if piece is not None:
                        found.append(piece)
    for corner, joint in made.joints.items():
        if corner in joints and len(joint) > 2:
            found.append(Piece(tuple(joint), [Block(tuple(joint), 0, cut, "wall")]))
    if things:
        found += [thing_piece(t) for t in floor.things if kind_of(t.kind).tall > 20]
    return [
        Piece(around(p.ring), [replace(b, ring=around(b.ring)) for b in p.blocks]) for p in found
    ]


# --- what hides what ------------------------------------------------------------------------------


def _gap(one: Flat, other: Flat) -> tuple[float, float]:
    """How far apart a straight line can keep the two, looking only along the sides of ``one``; and
    whether ``other`` is on the side of the viewer (+1) or beyond (-1)."""
    best, side = -math.inf, 0.0
    size = len(one)
    cx = sum(p[0] for p in one) / size
    cy = sum(p[1] for p in one) / size
    for i in range(size):
        (ax, ay), (bx, by) = one[i - 1], one[i]
        nx, ny = by - ay, ax - bx
        long = math.hypot(nx, ny)
        if long < 1e-6:
            continue
        nx, ny = nx / long, ny / long
        if (cx - ax) * nx + (cy - ay) * ny > 0:
            nx, ny = -nx, -ny
        apart = min((p[0] - ax) * nx + (p[1] - ay) * ny for p in other)
        if apart > best:
            best, side = apart, ny
    return best, side


def in_order(pieces: Sequence[Piece], azimuth: float) -> list[Piece]:
    """From the farthest to the nearest: each one hides what comes before it. The viewer is at the
    bottom of the drawing once it is turned by ``azimuth``."""
    cos, sin = math.cos(azimuth), math.sin(azimuth)
    turned = [tuple((x * cos - y * sin, x * sin + y * cos) for x, y in p.ring) for p in pieces]
    spans = [(min(p[0] for p in r), max(p[0] for p in r), min(p[1] for p in r),
              max(p[1] for p in r)) for r in turned]  # fmt: skip
    count = len(pieces)
    behind: list[list[int]] = [[] for _ in range(count)]
    by_left = sorted(range(count), key=lambda i: spans[i][0])
    for at, i in enumerate(by_left):
        _, right, far, near = spans[i]
        for j in by_left[at + 1 :]:
            if spans[j][0] >= right - 1:
                break
            if near <= spans[j][2] + 1:
                behind[j].append(i)
            elif spans[j][3] <= far + 1:
                behind[i].append(j)
            else:
                one, other = _gap(turned[i], turned[j]), _gap(turned[j], turned[i])
                in_front = one[1] > 0 if one[0] >= other[0] else other[1] < 0
                behind[j if in_front else i].append(i if in_front else j)
    done: list[Piece] = []
    seen = [False] * count
    for first in sorted(range(count), key=lambda i: spans[i][3]):
        if seen[first]:
            continue
        seen[first] = True
        stack = [(first, iter(behind[first]))]
        while stack:
            i, waiting = stack[-1]
            # One already seen and not done is a ring of pieces, each before the next: it is cut.
            after = next((j for j in waiting if not seen[j]), None)
            if after is None:
                stack.pop()
                done.append(pieces[i])
            else:
                seen[after] = True
                stack.append((after, iter(behind[after])))
    return done


__all__ = ["LOW_MM", "WHOLE_MM", "Block", "Piece", "around", "in_order", "pieces_of", "thing_piece"]
