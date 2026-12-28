"""What the Wi-Fi card tells of its own work while a run goes on: the rates it agreed with the
router, the packets it had to send again, the noise and how busy the channel is.

Drivers differ a lot in what they count. What one does not say stays ``None``, and a counter that
never moved after a million packets is one that does not count: never a zero."""

from __future__ import annotations

import re
import statistics
from collections.abc import Sequence
from dataclasses import dataclass, replace
from typing import Any

ENOUGH_PACKETS = 1000
ENOUGH_MS = 100


@dataclass(frozen=True, slots=True)
class Radio:
    signal_dbm: float | None = None
    rx_mbps: float | None = None
    tx_mbps: float | None = None
    tx_packets: int | None = None
    tx_retries: int | None = None
    noise_dbm: float | None = None
    active_ms: int | None = None
    """For how long the card listened to the channel, and for how much of it there was someone."""
    busy_ms: int | None = None


_RATE = re.compile(r"([\d.]+)\s*MBit/s")


def parse_station(text: str) -> Radio:
    """``iw dev <if> station dump``: connected to a router there is only one station."""
    found: dict[str, str] = {}
    for line in text.splitlines():
        name, separator, value = line.strip().partition(":")
        if separator:
            found.setdefault(name, value.strip())

    def count(name: str) -> int | None:
        value = found.get(name, "")
        return int(value) if value.isdigit() else None

    def rate(name: str) -> float | None:
        match = _RATE.search(found.get(name, ""))
        return float(match[1]) if match and float(match[1]) > 0 else None

    signal = re.match(r"-\d+", found.get("signal", ""))
    return Radio(
        signal_dbm=float(signal[0]) if signal else None,
        rx_mbps=rate("rx bitrate"),
        tx_mbps=rate("tx bitrate"),
        tx_packets=count("tx packets"),
        tx_retries=count("tx retries"),
    )


def with_survey(radio: Radio, text: str) -> Radio:
    """``iw dev <if> survey dump``: of every channel, the one in use."""
    for block in text.split("Survey data from"):
        if "[in use]" not in block:
            continue
        noise = re.search(r"noise:\s*(-\d+)", block)
        active = re.search(r"channel active time:\s*(\d+)", block)
        busy = re.search(r"channel busy time:\s*(\d+)", block)
        return replace(
            radio,
            noise_dbm=float(noise[1]) if noise else None,
            active_ms=int(active[1]) if active else None,
            busy_ms=int(busy[1]) if busy else None,
        )
    return radio


def _busy(readings: Sequence[Radio]) -> float | None:
    """How much of the time the channel was taken, from readings with this computer quiet."""
    seen = [
        (r.active_ms, r.busy_ms)
        for r in readings
        if r.active_ms is not None and r.busy_ms is not None
    ]
    if len(set(seen)) < 2:
        return None  # it did not look again during the run: old news
    (active0, busy0), (active, busy) = seen[0], seen[-1]
    if active - active0 >= ENOUGH_MS and 0 <= busy - busy0 <= active - active0:
        return 100 * (busy - busy0) / (active - active0)
    # Some drivers start from zero at each scan: the last reading stands by itself.
    return 100 * busy / active if active >= ENOUGH_MS and busy <= active else None


def _retries(readings: Sequence[Radio]) -> float | None:
    seen = [
        (r.tx_packets, r.tx_retries)
        for r in readings
        if r.tx_packets is not None and r.tx_retries is not None
    ]
    if len(seen) < 2:
        return None
    (packets0, again0), (packets, again) = seen[0], seen[-1]
    if again == 0 and packets >= ENOUGH_PACKETS:
        return None  # a driver that does not count
    if packets <= packets0 or again < again0:
        return None
    return 100 * (again - again0) / (packets - packets0 + again - again0)


def summary(readings: Sequence[tuple[str, Radio]]) -> dict[str, Any]:
    """What to keep with the run, from the readings and the phase each was made in. Only what is
    known."""

    def typical(values: Sequence[float | None]) -> float | None:
        known = [v for v in values if v is not None]
        return round(statistics.median(known), 1) if known else None

    quiet = [r for phase, r in readings if phase not in ("speed", "download", "upload", "micro")]
    everything = [r for _, r in readings]
    busy, again = _busy(quiet), _retries(everything)
    found = {
        "noise_dbm": typical([r.noise_dbm for r in everything]),
        "busy_pct": None if busy is None else round(busy, 1),
        "retry_pct": None if again is None else round(again, 2),
        "rx_load_mbps": typical([r.rx_mbps for phase, r in readings if phase == "download"]),
        "tx_load_mbps": typical([r.tx_mbps for phase, r in readings if phase == "upload"]),
    }
    return {name: value for name, value in found.items() if value is not None}
