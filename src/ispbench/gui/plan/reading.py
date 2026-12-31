"""From the colors of a floor to what is written over it: the number of each point and of each room.
The screen, the pictures and the report read the same."""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field

from PySide6.QtGui import QColor

from ispbench import homemap
from ispbench.gui.plan.canvas import Ghost, MapLayer, Pin
from ispbench.gui.plan.colorist import Painted, use_in
from ispbench.gui.plan.sim_panel import room_text
from ispbench.homemap import METRICS, Place, metric_of, room_values
from ispbench.i18n import tr, trn


@dataclass(slots=True)
class Read:
    layer: MapLayer
    text: Callable[[float | None], str]
    rooms: list[tuple[str, str, float]] = field(default_factory=list)
    """``(id, name, number)`` of each room with one, the best first."""
    both: list[tuple[str, str, str]] = field(default_factory=list)
    """The rooms measured on the two sides of a comparison, with the two numbers in words."""


def place_tip(place: Place) -> str:
    count = trn("{n} medição", "{n} medições", len(place.items)).format(n=len(place.items))
    lines = [f"{place.room or tr('Ponto')} · {count}"]
    for metric in METRICS:
        value = place.value(metric)
        if value is not None:
            lines.append(f"{metric.title}: {metric.text(value)}")
    return "\n".join(lines)


def read_painted(painted: Painted, node_names: Sequence[str], sides: tuple[str, str]) -> Read:
    question = painted.question
    what, use, metric = question.what, use_in(question.what), metric_of(question.what)
    rule = homemap.use_of(use) if use else None
    changing = question.change and question.before is not None
    floor = question.plan.floor(question.floor)

    def value(place: Place) -> float | None:
        if what == "nodes":
            return question.nodes.get(place.key)
        return homemap.use_level(place, rule) if rule is not None else place.value(metric)

    def text(number: float | None) -> str:
        if number is None:
            return ""
        if what == "nodes":
            return node_names[int(number)]
        return tr(homemap.ZONES[homemap.zone(number)]) if use else metric.text(number)

    def pins(found: Sequence[Place], shades: Mapping[str, QColor]) -> list[Pin]:
        # The colors of a difference are of no point: each one is of one side only.
        colored = {} if changing else shades
        return [Pin(p.key, p.at, text(value(p)), place_tip(p), colored.get(p.key), p.exact)
                for p in found if p.floor == question.floor]  # fmt: skip

    named = {r.id: r.name for r in floor.rooms}
    if question.sim is not None:
        there = painted.sim.rooms if painted.sim is not None else {}
        order = sorted(there.items(), key=lambda pair: pair[1], reverse=True)
        layer = MapLayer(
            picture=painted.picture, line=painted.line, walls=painted.walls,
            ghosts=[Ghost(s.id, s.kind, s.at) for s in question.sim.sources
                    if s.floor == question.floor],
            values={} if question.sim.layer in ("nodes", "holds") else
            {k: room_text(painted, v)[0] for k, v in order},
        )  # fmt: skip
        return Read(layer, metric.text, [(i, named[i], v) for i, v in order if i in named])
    by_room = room_values(question.found, question.floor, question.plan, value)
    values = {} if what == "nodes" else {k: text(v) for k, v in by_room.items()}
    both: list[tuple[str, str, str]] = []
    if question.before is not None:
        old = room_values(question.before, question.floor, question.plan, value)
        shared = [k for k in named if k in old and k in by_room]
        both = [(k, named[k], f"{text(old[k])} → {text(by_room[k])}") for k in shared]
        # A number on the drawing would be of one of the maps only.
        values = {}
        if changing and not use and what != "nodes":
            values = {k: metric.change(by_room[k] - old[k]) for k in shared}
    layer = MapLayer(
        picture=painted.picture, other=painted.other, pins=pins(question.found, painted.colors),
        other_pins=pins(question.before or (), painted.old_colors),
        divided=question.before is not None and not question.change, values=values, sides=sides,
    )  # fmt: skip
    less = metric.less_is_better and not use
    order = sorted(by_room.items(), key=lambda pair: pair[1], reverse=not less)
    return Read(layer, text, [(i, named[i], v) for i, v in order if i in named], both)


__all__ = ["Read", "place_tip", "read_painted"]
