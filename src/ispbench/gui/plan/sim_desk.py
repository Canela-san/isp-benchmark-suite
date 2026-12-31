"""What is being tried in the simulation: the devices of the home where the person put them, and
which band and which number the colors show. Nothing here changes the plan until they ask."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, replace

from PySide6.QtCore import QObject, Signal

from ispbench import simulation as sim
from ispbench.analysis.heatmap import Ground
from ispbench.domain import FloorPlan
from ispbench.domain import plan_edit as edit
from ispbench.domain.floorplan import MAX_STAYS, Point, Stay, to_mm
from ispbench.homemap import Place
from ispbench.i18n import tr
from ispbench.simulation import Advice, Source

MOST = 4
"""Devices to try: with more, the colors that tell them apart run out."""


@dataclass(frozen=True, slots=True)
class Asked:
    """One picture of the simulation."""

    sources: tuple[Source, ...]
    today: tuple[Source, ...]
    """As the plan has them."""
    band: str
    layer: str
    """``signal``, ``speed``, ``nodes`` or ``holds``: what keeps the signal back."""
    found: tuple[Place, ...] = ()
    """What was measured by Wi-Fi, in any band."""
    chosen: str = ""
    """The device whose best place is looked for; one that is not among ``sources`` is new."""


class SimDesk(QObject):
    changed = Signal()

    def __init__(self, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self.plan: FloorPlan | None = None
        self.floor = ""
        self.found: tuple[Place, ...] = ()
        self.today: tuple[Source, ...] = ()
        self.sources: tuple[Source, ...] = ()
        self.chosen = ""
        self.band = "5"
        self._band_picked = False
        self.layer = "signal"
        self.guessed = False
        """The plan has no router, and the app put one where it seems to be."""
        self.advice: Advice | None = None
        """The last one, of what is being tried now."""
        self._adding = ""
        """The device that comes in as soon as its best place is known."""

    def take(self, plan: FloorPlan, floor: str, found: Sequence[Place]) -> None:
        """What was tried stays while the devices drawn are the same."""
        today = sim.sources_of(plan)
        same = self.plan is not None and self.plan.id == plan.id and today == self.today
        same = same and all(s.floor in {f.id for f in plan.floors} for s in self.sources)
        self.plan, self.floor, self.found = plan, floor, tuple(found)
        if found and not self._band_picked:  # the one this home was measured in
            bands = [sim.band_of_place(p) for p in found]
            self.band = max(set(bands), key=bands.count)
        if same and self.sources:
            return
        self.today = self.sources = today
        self.guessed = not today
        if not today:
            ground = Ground.of(plan, floor=floor, materials=False)
            at = sim.likely_router(plan, floor, ground, found) if ground is not None else (1.0, 1.0)
            self.sources = (Source("new1", (round(at[0], 2), round(at[1], 2)), floor),)
        self.chosen = self.sources[0].id
        if self.layer == "nodes":
            self.layer = "signal"

    @property
    def moved(self) -> bool:
        return self.sources != self.today

    @property
    def here(self) -> list[Source]:
        return [s for s in self.sources if s.floor == self.floor]

    def asked(self) -> Asked:
        return Asked(self.sources, self.today, self.band, self.layer, self.found,
                     self._adding or self.chosen)  # fmt: skip

    def take_advice(self, advice: Advice, chosen: str) -> bool | None:
        """What the worker found out. For a device that was waiting to come in, whether it helps."""
        if not self._adding or chosen != self._adding:
            self.advice = advice
            return None
        name, self._adding = self._adding, ""
        ideal = advice.ideal
        at = ideal.at if ideal is not None else self._middle()
        self.sources = (*self.sources, Source(name, at, self.floor, "repeater"))
        self.chosen = name
        self._change()
        return ideal is not None and ideal.gain >= sim.WORTH_PCT

    def _middle(self) -> Point:
        ground = None if self.plan is None else (
            Ground.of(self.plan, floor=self.floor, materials=False))  # fmt: skip
        if ground is None or not ground.cells_inside:
            return 1.0, 1.0
        at = ground.center(ground.cells_inside[len(ground.cells_inside) // 2])
        return round(at[0], 2), round(at[1], 2)

    def _change(self) -> None:
        self.advice = None
        self.changed.emit()

    def name(self, source: Source) -> str:
        if source.name:
            return source.name
        number = [s.id for s in self.sources].index(source.id) + 1
        if source.kind == "router" and number == 1:
            return tr("Roteador")
        return tr("Aparelho {n}").format(n=number)

    # --- trying ---------------------------------------------------------------------------------

    def choose(self, name: str) -> None:
        if name != self.chosen and any(s.id == name for s in self.sources):
            self.chosen = name
            self._change()

    def move(self, name: str, at: Point) -> None:
        self.chosen = name
        self.sources = tuple(replace(s, at=at, floor=self.floor) if s.id == name else s
                             for s in self.sources)  # fmt: skip
        self._change()

    @property
    def adding(self) -> bool:
        return bool(self._adding)

    def add(self) -> None:
        """One more: it shows up as soon as the place where it does the most is known."""
        if self.plan is None or len(self.sources) >= MOST or self._adding:
            return
        used = {s.id for s in self.sources}
        self._adding = next(f"new{n}" for n in range(1, MOST + 2) if f"new{n}" not in used)
        self.changed.emit()

    def drop(self, name: str) -> None:
        if len(self.sources) > 1:
            self.sources = tuple(s for s in self.sources if s.id != name)
            if self.chosen == name:
                self.chosen = self.sources[0].id
            if len(self.sources) == 1 and self.layer == "nodes":
                self.layer = "signal"
            self._change()

    def to_best(self) -> None:
        """The chosen one to the place where it does the most."""
        ideal = self.advice.ideal if self.advice is not None else None
        if ideal is not None:
            self.move(self.chosen, ideal.at)

    def back(self) -> None:
        self.sources, self._adding = (), ""
        if self.plan is not None:
            self.take(self.plan, self.floor, self.found)
        self._change()

    def show(self, *, layer: str) -> None:
        self.layer = layer
        self.changed.emit()

    def pick_band(self, band: str) -> None:
        self.band, self._band_picked = band, True
        self._change()

    # --- keeping --------------------------------------------------------------------------------

    def kept(self, *, moved: str = "") -> FloorPlan | None:
        """The plan with the devices where they were tried. ``moved``: they were really taken there
        at that moment, and what was measured before is about where they were."""
        plan = self.plan
        if self.plan is None or plan is None or not self.moved:
            return None
        tried = {s.id: s for s in self.sources}
        drawn = {s.id: s for s in self.today}
        for floor in plan.floors:
            stay = []
            for device in floor.devices:
                now = tried.get(device.id)
                if device.id in drawn and (now is None or now.floor != floor.id):
                    continue
                if now is None or now == drawn.get(device.id):
                    stay.append(device)
                    continue
                before = device.before
                if moved and device.id in drawn:
                    before = (*before, Stay(moved, device.at, floor.id))[-MAX_STAYS:]
                stay.append(replace(device, at=to_mm(now.at), before=before))
            made = replace(floor, devices=tuple(stay))
            for source in self.sources:
                was = drawn.get(source.id)
                if source.floor != floor.id or (was is not None and was.floor == floor.id):
                    continue
                made = edit.with_device(made, source.kind, to_mm(source.at), source.name)
                new = made.devices[-1]
                if moved and was is not None:
                    old = next(d for f in self.plan.floors for d in f.devices
                               if d.id == source.id)  # fmt: skip
                    stays = (*old.before, Stay(moved, old.at, was.floor))[-MAX_STAYS:]
                    new = replace(new, before=stays, since=old.since)
                elif moved:
                    new = replace(new, since=moved)
                made = replace(made, devices=(*made.devices[:-1], new))
            plan = plan.with_floor(made)
        return plan


__all__ = ["MOST", "Asked", "SimDesk"]
