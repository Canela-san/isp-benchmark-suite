"""Micro-cuts: moments of a tenth of a second or more in which nothing arrives. A page does not
notice them; a call loses a syllable and a game jumps (docs/metodologia.md).

Found by what a call would feel: with a packet every 40 ms, how long the other side stayed without
receiving any. It does not matter whether they were lost or all arrived together, late."""

from __future__ import annotations

import itertools
import statistics
from collections.abc import Sequence
from dataclasses import dataclass

RATE = 25
"""Packets a second. Two lost in a row still pass; three are a hole of a tenth of a second."""
CUT_MS = 100.0
TOGETHER_MS = 60.0
"""Two paths cut at the same time, give or take this."""


@dataclass(frozen=True, slots=True)
class Cut:
    at_ms: int
    """When it started, in the time of the run."""
    ms: int

    def meets(self, other: Cut) -> bool:
        return (
            self.at_ms - TOGETHER_MS < other.at_ms + other.ms
            and other.at_ms - TOGETHER_MS < self.at_ms + self.ms
        )


def find_cuts(samples: Sequence[tuple[float, int | None]]) -> list[Cut]:
    """``samples``: when each packet left (ms) and its round trip (µs), ``None`` if lost."""
    sent = sorted(samples, key=lambda sample: sample[0])
    times = [rtt / 1000 for _, rtt in sent if rtt is not None]
    if len(sent) < 3 or not times:
        return []  # nothing ever came back: a dead line, or a server that does not answer
    usual = statistics.median(times)
    step = statistics.median(b[0] - a[0] for a, b in itertools.pairwise(sent))
    due = [t + usual for t, _ in sent]
    arrived = sorted(t + rtt / 1000 for t, rtt in sent if rtt is not None)
    # As if one had arrived right before the first and one right after the last.
    moments = [due[0] - step, *arrived, max(arrived[-1], due[-1]) + step]
    cuts, index = [], 0
    for before, after in itertools.pairwise(moments):
        while index < len(due) and due[index] <= before + step / 2:
            index += 1
        if index == len(due):
            break
        # Counted from the first packet that should have arrived, so a program that was late to
        # send does not look like a network that was late to deliver.
        silence = after - due[index]
        if silence >= CUT_MS:
            cuts.append(Cut(round(due[index] - usual), round(silence)))
    return cuts
