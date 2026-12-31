"""The map, worked out away from the screen: the colors of a floor and what they say. While it
does, the plan keeps following the pointer; the colors of a question that already changed are
thrown away."""

from __future__ import annotations

import logging
import threading
import time
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field, replace

from PySide6.QtCore import QObject, Signal
from PySide6.QtGui import QColor, QPainterPath

from ispbench import homemap
from ispbench import simulation as simulating
from ispbench.analysis.heatmap import Ground, Heat, gathered, heat, smoothed, typical_error
from ispbench.analysis.propagation import GOOD_DBM, Air, speed_of
from ispbench.domain import FloorPlan
from ispbench.domain import plan_shapes as shapes
from ispbench.domain.floorplan import Point, to_m
from ispbench.gui import screen_first
from ispbench.gui.plan import colors
from ispbench.gui.plan.drawing import HeatPicture, contour, heat_picture, names_picture
from ispbench.gui.plan.sim_desk import Asked
from ispbench.homemap import Grounds, Place, Reading, Suggestion
from ispbench.simulation import Advice, Simulated, trend_of

log = logging.getLogger(__name__)
BRIEF_S = 0.05
"""Most homes are ready in this time, and then nothing flickers."""


@dataclass(frozen=True, slots=True)
class Question:
    """What to paint."""

    plan: FloorPlan
    floor: str
    found: tuple[Place, ...]
    what: str
    """A metric, ``use:calls``, or ``nodes``."""
    dark: bool
    before: tuple[Place, ...] | None = None
    """The other side of a comparison."""
    change: bool = False
    """The difference, instead of one beside the other."""
    nodes: Mapping[str, int] = field(default_factory=dict)
    """Which device of the home answered each place, by its key."""
    sim: Asked | None = None
    """What is being tried: then nothing on the map is measured."""


@dataclass(slots=True)
class Painted:
    question: Question
    picture: HeatPicture | None = None
    other: HeatPicture | None = None
    reading: Reading | None = None
    before: Reading | None = None
    hints: list[Suggestion] = field(default_factory=list)
    scale: tuple[float, float] = (0.0, 1.0)
    """The worst and the best end of the colors."""
    colors: dict[str, QColor] = field(default_factory=dict)
    """Of each place, by its key."""
    old_colors: dict[str, QColor] = field(default_factory=dict)
    """Of the other side: the same place may have been measured before and after."""
    weighs: bool | None = None
    """Whether the materials of the walls count; ``None`` when nobody said any."""
    better_pct: float | None = None
    worse_pct: float | None = None
    """How much of what is known on both sides got better, or worse, by enough to matter."""
    error: float | None = None
    """How far off the colors of the signal typically are between the spots."""
    leaned: bool = False
    """The router and the walls helped to paint between the spots."""
    sim: Simulated | None = None
    today: Simulated | None = None
    """The same with the devices where the plan has them."""
    air: Air | None = None
    line: QPainterPath | None = None
    """Up to where the signal is good, in millimeters."""
    walls: list[tuple[Point, Point, QColor]] = field(default_factory=list)
    """The ones that hold the signal more than the plan says, or less."""


@dataclass(slots=True)
class Advised:
    """What takes longer than the colors, and comes after them."""

    question: Question
    advice: Advice
    zone: QPainterPath | None = None
    """The area where the device does about as well as in the best place."""


def use_in(what: str) -> str:
    """``calls`` for ``use:calls``; nothing for a number."""
    return what.removeprefix("use:") if what.startswith("use:") else ""


def _value(question: Question) -> Callable[[Place], float | None]:
    if question.what == "nodes":
        return lambda place: question.nodes.get(place.key)
    if use := use_in(question.what):
        rule = homemap.use_of(use)
        return lambda place: homemap.use_level(place, rule)
    metric = homemap.metric_of(question.what)
    return lambda place: place.value(metric)


def paint(question: Question) -> Painted:
    """Everything the screen shows of a floor."""
    done = Painted(question)
    spots = [p.at for p in (*question.found, *(question.before or ())) if p.floor == question.floor]
    grounds = Grounds.of(question.plan, question.floor, spots)
    if grounds is None:
        return done
    value, metric = _value(question), homemap.metric_of(question.what)
    use, dark = use_in(question.what), question.dark
    if question.sim is not None:
        return _simulated(done, grounds, question.sim)
    if question.what == "nodes":
        return _by_node(done, grounds, value)
    here = [p for p in question.found if p.floor == question.floor]
    values = [v for p in (*question.found, *(question.before or ()))
              if (v := value(p)) is not None]  # fmt: skip
    done.scale = (0.0, 3.0) if use else metric.scale(values)
    worst, best = done.scale

    def share(number: float | None) -> float | None:
        return None if number is None else max(0.0, min(1.0, (number - worst) / (best - worst)))

    table = _zones(dark) if use else colors.ramp(dark=dark)
    top = len(table) - 1
    for places, shades in ((question.found, done.colors), (question.before or (), done.old_colors)):
        for place in places:
            part = share(value(place))
            if part is not None:
                shades[place.key] = table[round(part * top)]

    def colored(found: Sequence[Place]) -> Heat | None:
        known = homemap.samples(question.plan, question.floor, found, value)
        if not known:
            return None
        ground = grounds.best(known)
        if question.what == "signal":
            trend = trend_of(question.plan, question.floor, ground, found)
            if trend is not None:
                done.error, done.leaned = trend.error, True
                return simulating.painted(ground, known, trend)
            done.error, done.leaned = typical_error(ground, known), False
        return heat(ground, known)

    def picture(painted: Heat | None) -> HeatPicture | None:
        if painted is None:
            return None
        return heat_picture(painted, [share(v) for v in painted.values], table)

    now = colored(question.found)
    less = metric.less_is_better and not use
    matters = 0.5 if use else metric.matters(values)
    done.reading = homemap.read(grounds, question.found, now, value, zones=bool(use),
                                less_is_better=less, apart=matters)  # fmt: skip
    known = homemap.samples(question.plan, question.floor, question.found, value)
    done.weighs = grounds.weighs(known) if known else None
    if question.before is None:
        done.picture = picture(now)
        if shapes.closes(question.plan.floor(question.floor)):
            hint = homemap.metric_of("signal") if use else metric
            done.hints = homemap.suggestions(grounds, here, hint)
        return done
    then = colored(question.before)
    done.before = homemap.read(grounds, question.before, then, value, zones=bool(use),
                               less_is_better=less, apart=matters)  # fmt: skip
    if then is not None and now is not None:
        change = homemap.difference(then, now)
        _changes(done, grounds, change, -matters if less else matters)
        if question.change:
            far = max(matters * 2, *(abs(v) for v, c in zip(change.values, change.certainty,
                                                           strict=True)
                                     if v is not None and c >= homemap.KNOWN), matters)  # fmt: skip
            sign = -1 if less else 1
            shares = [None if v is None else 0.5 + sign * v / far / 2 for v in change.values]
            done.picture = heat_picture(change, shares, colors.ramp(dark=dark, change=True))
            done.scale = (-far * sign, far * sign)
            return done
    if question.change:
        return done  # one of the sides has nothing: there is no difference to paint
    done.picture, done.other = picture(now), picture(then)
    return done


_today: list[tuple[object, Simulated]] = []
"""The last one with the devices where they are: it does not change while one of them is moved."""


def _simulated(done: Painted, grounds: Grounds, asked: Asked) -> Painted:
    question, metric = done.question, homemap.metric_of("signal")
    plan, floor, ground = question.plan, question.floor, grounds.plain
    air = done.air = simulating.air_of(plan, asked.found, asked.band, asked.today or asked.sources)
    made = done.sim = simulating.simulate(plan, floor, ground, air, asked.sources)
    if asked.sources == asked.today:
        done.today = made
    elif asked.today:
        name = (id(ground), floor, air, asked.today)
        if not _today or _today[0][0] != name:
            _today[:] = [(name, simulating.simulate(plan, floor, ground, air, asked.today))]
        done.today = _today[0][1]
    done.scale = metric.scale(())
    if asked.layer == "holds":
        _holding(done, ground, asked)
        return done
    if asked.layer == "nodes":
        table = colors.node_colors(dark=question.dark)
        done.picture = names_picture(made.heat, [None if n < 0 else n for n in made.nodes], table)
        return done
    if asked.layer == "speed":
        top = speed_of(-45.0, asked.band)
        shares = [None if v is None else min(1.0, speed_of(v, asked.band) / top)
                  for v in made.heat.values]  # fmt: skip
    else:
        shares = [None if v is None else metric.share(v, done.scale) for v in made.heat.values]
        done.line = contour(ground, made.heat, GOOD_DBM)
    done.picture = heat_picture(made.heat, shares, colors.ramp(dark=question.dark))
    return done


HOLDS_DB = 2.5
"""For each meter: from here up, the color is at its strongest."""
WALL_DB = 12.0


def _holding(done: Painted, ground: Ground, asked: Asked) -> None:
    """Where the signal is lost besides what the plan says: the floor by how much each meter of it
    takes, and the walls that stray from what they are made of."""
    question = done.question
    plan, dark = question.plan, question.dark
    known = simulating.study(plan, asked.found, asked.today or asked.sources)
    held = known.maze.held(known.learned.home, "5")
    there = held.fields.get(plan.floor(question.floor).id)
    values: list[float | None] = [None] * len(ground.room)
    if there is not None:
        for index in ground.cells_inside:
            x, y = ground.center(index)
            values[index] = there.at(x, y)
    values, _ = smoothed(ground, values, [1.0] * len(values), times=10)
    shares = [None if v is None else min(1.0, max(0.0, v) / HOLDS_DB) for v in values]
    flat = Heat(ground.left, ground.top, ground.step, ground.columns, ground.rows, tuple(values),
                tuple(0.85 * (s or 0.0) for s in shares), tuple(ground.inside or ()))  # fmt: skip
    worse = colors.change_color(0.0, dark=dark)
    made = heat_picture(flat, [0.0 if s is None else s for s in shares], [worse, worse])
    done.picture = replace(made, bare=True)
    floor = plan.floor(question.floor)
    for wall in floor.walls:
        extra = held.walls.get((floor.id, wall.id), 0.0)
        if abs(extra) >= 1.0:
            a, b = (to_m(p) for p in floor.ends(wall))
            share = 0.5 - extra / WALL_DB / 2
            done.walls.append((a, b, colors.change_color(share, dark=dark)))


def advise(question: Question, stop: Callable[[], bool]) -> Advised | None:
    asked = question.sim
    if asked is None:
        return None
    grounds = Grounds.of(question.plan, question.floor, [])
    if grounds is None:
        return None
    found = simulating.advice(
        question.plan, question.floor, grounds.plain, asked.found, asked.band, asked.sources,
        asked.chosen, today=asked.today, stop=stop,
    )  # fmt: skip
    if found is None:
        return None
    made = Advised(question, found)
    if found.ideal is not None:
        zone = found.ideal.zone
        most = max((v for v in zone.values if v is not None), default=0.0)
        if most > 0:
            made.zone = contour(grounds.plain, zone, 0.5 * most)
    return made


def _zones(dark: bool) -> list[QColor]:
    """Three colors instead of a scale, changing where the level of a use does."""
    return [colors.zone_color(homemap.zone(i / 255 * 3), dark=dark) for i in range(256)]


def _changes(done: Painted, grounds: Grounds, change: Heat, matters: float) -> None:
    better = worse = total = 0
    sign = 1 if matters > 0 else -1
    for index in grounds.plain.cells_inside:
        value = change.values[index]
        if value is None or change.certainty[index] < homemap.KNOWN:
            continue
        total += 1
        better += sign * value >= abs(matters)
        worse += sign * value <= -abs(matters)
    if total:
        done.better_pct, done.worse_pct = 100 * better / total, 100 * worse / total


def _by_node(done: Painted, grounds: Grounds, value: Callable[[Place], float | None]) -> Painted:
    """Each place with the color of the device that answers the nearest spot."""
    question = done.question
    known = homemap.samples(question.plan, question.floor, question.found, value)
    if not known:
        return done
    ground = grounds.plain
    painted = heat(ground, known)
    # One for each place, and not the middle of several: a name has no middle.
    few = gathered(ground, known)
    reach = ground.reach(few)
    nearest: list[int | None] = [None] * len(ground.room)
    for cell, spot in zip(reach.cells, reach.spots, strict=True):
        if nearest[cell] is None and painted.values[cell] is not None:
            nearest[cell] = round(few[spot].value)
    table = colors.node_colors(dark=question.dark)
    done.picture = names_picture(painted, nearest, table)
    for place in question.found:
        node = value(place)
        if node is not None:
            done.colors[place.key] = table[int(node) % len(table)]
    done.reading = homemap.read(grounds, question.found, painted, value)
    return done


class Colorist(QObject):
    painted = Signal(object)
    """A ``Painted``, always of the last question."""
    advised = Signal(object)
    """An ``Advised``: the best place for a device, after the colors of the same question."""
    _done = Signal(int, object)

    def __init__(self, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self._wake = threading.Condition()
        self._question: Question | None = None
        self._number = 0
        self._closing = False
        self._idle = threading.Event()
        self._idle.set()
        self._colored = threading.Event()
        """The colors of the last question are ready; what comes after them may not be."""
        self._last: tuple[int, Painted] | None = None
        self._took = 0.0
        """How long the last one took."""
        self._thread: threading.Thread | None = None
        self._done.connect(self._deliver)

    def ask(self, question: Question) -> None:
        with self._wake:
            if self._closing:
                return
            self._number += 1
            self._question = question
            self._idle.clear()
            self._colored.clear()
            if self._thread is None:
                self._thread = threading.Thread(target=self._work, name="ispbench-map", daemon=True)
                self._thread.start()
            self._wake.notify()
        if self._took > BRIEF_S:
            return  # it would only stop the screen, and nothing would be ready
        with screen_first.waiting():
            ready = self._colored.wait(BRIEF_S)
        if ready:
            self.flush()

    def flush(self) -> None:
        """Deliver what is ready now, without waiting for the event loop."""
        last, self._last = self._last, None
        if last is not None:
            self._deliver(*last)

    def wait(self, timeout_s: float = 20.0) -> bool:
        with screen_first.waiting():
            done = self._idle.wait(timeout_s)
        self.flush()
        return done

    def close(self) -> None:
        with self._wake:
            self._closing = True
            self._question = None
            self._wake.notify()
        if self._thread is not None:
            self._thread.join(timeout=10)

    def _work(self) -> None:
        while True:
            with self._wake:
                while self._question is None and not self._closing:
                    self._idle.set()
                    self._wake.wait()
                if self._closing:
                    self._idle.set()
                    return
                question, number = self._question, self._number
                self._question = None
            assert question is not None  # noqa: S101 - for the type checker
            began = time.perf_counter()
            try:
                found = paint(question)
            except ValueError, ArithmeticError, LookupError:
                log.exception("the map was not painted")
                found = Painted(question)
            self._took = time.perf_counter() - began
            self._last = (number, found)
            with self._wake:
                if self._question is None:
                    self._colored.set()
            self._done.emit(number, found)
            if question.sim is not None:
                self._advise(question)

    def _advise(self, question: Question) -> None:
        """It gives way to the next question, and goes on from there after it."""
        try:
            found = advise(question, lambda: self._question is not None or self._closing)
        except ValueError, ArithmeticError, LookupError:
            log.exception("no best place was found")
            return
        if found is not None and not self._closing:
            self.advised.emit(found)

    def _deliver(self, number: int, found: Painted) -> None:
        if self._last is not None and self._last[0] == number:
            self._last = None
        if number == self._number and not self._closing:
            self._number += 1  # delivered once, whoever arrives first
            self.painted.emit(found)


__all__ = ["Advised", "Colorist", "Painted", "Question", "advise", "paint", "use_in"]
