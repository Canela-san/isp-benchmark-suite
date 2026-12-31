"""The long calculations stop while the screen has something to do."""

from __future__ import annotations

import threading
import time

from ispbench import calm
from ispbench.analysis.heatmap import NEAR_SPOTS, Ground, Sample, gathered, heat, left_out
from tests.homes import draw_home


def test_nobody_waits_without_a_screen() -> None:
    calm.set_hold(None)
    calm.breathe()


def test_a_calculation_waits_for_its_turn() -> None:
    free = threading.Event()
    waited: list[float] = []

    def hold() -> None:
        began = time.monotonic()
        free.wait(5)
        waited.append(time.monotonic() - began)

    ground = Ground.of(draw_home(), materials=False)
    assert ground is not None
    calm.set_hold(hold)
    try:
        worker = threading.Thread(target=heat, args=(ground, [Sample((1.0, 1.0), -50.0)]))
        worker.start()
        time.sleep(0.05)
        assert worker.is_alive() and not waited
        free.set()
        worker.join(10)
        assert not worker.is_alive() and waited[0] >= 0.04
    finally:
        calm.set_hold(None)


def test_thousands_of_spots_cost_as_much_as_dozens() -> None:
    """Counted in work done, and not in time: a busy computer does not fail this."""
    ground = Ground.of(draw_home(), materials=False)
    assert ground is not None
    size = len(ground.room)
    inside = [ground.center(i) for i in ground.cells_inside]
    for count in (60, 3000):
        spots = [Sample(inside[(n * 37) % len(inside)], -40.0 - n % 45) for n in range(count)]
        known = gathered(ground, spots)
        assert len(known) <= 150
        reach = ground.reach(known)
        assert len(reach.cells) <= size * NEAR_SPOTS
        assert len(left_out(ground, spots)) <= 48
    painted = heat(ground, spots)
    assert all(-85.0 <= v <= -40.0 for v in painted.values if v is not None)
