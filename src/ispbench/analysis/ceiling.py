"""The most a connection can carry, whatever the ISP delivers (docs/plano/12, 12.4).

A gigabit port never shows 1,000 Mbps: headers and gaps between packets take 6%. On the Wi-Fi the
air is shared and every packet waits for an answer, so a good test gets about two thirds of the
rate the card and the router agreed on. Charging the ISP for what the port or the Wi-Fi did not let
through is the most common mistake of whoever reads a speed test.
"""

from __future__ import annotations

from typing import Final

from ispbench.domain import Medium

PORT: Final = "port"
WIFI: Final = "wifi"

PORT_SHARE = 0.941
"""TCP over Ethernet with the usual 1,500 bytes: 1,448 of every 1,538 on the wire."""
WIFI_SHARE = 0.65
"""What a good test gets of the agreed rate: 60% to 70% from Wi-Fi 5 on, less before."""
NEAR_PORT = 0.90
NEAR_WIFI = 0.70
"""Past this share of the ceiling, the link is the likely limit. The Wi-Fi's own is an estimate,
so its mark comes earlier."""


def ceiling_mbps(
    medium: Medium | None,
    port_mbps: float | None,
    wifi_mbps: float | None,
    speed_mbps: float | None = None,
) -> float | None:
    """The most a test can show: by the cable, from the speed of the port; by the Wi-Fi, from the
    agreed rate. A Wi-Fi card at rest agrees on a few Mbps, so a rate under the speed that the
    test got (``speed_mbps``) is not of the test, and says nothing."""
    if medium is Medium.ETHERNET and port_mbps:
        return round(PORT_SHARE * port_mbps, 1)
    if medium is Medium.WIFI and wifi_mbps and wifi_mbps > (speed_mbps or 0.0):
        # An estimate: a test that got more than it moves it up.
        return round(max(WIFI_SHARE * wifi_mbps, speed_mbps or 0.0), 1)
    return None


def limited_by(
    medium: Medium | None, speed_mbps: float | None, ceiling: float | None
) -> str | None:
    """``port`` or ``wifi`` when the test came close to what the link carries: the ISP may deliver
    more than the number shows."""
    if not speed_mbps or ceiling is None:
        return None
    if medium is Medium.ETHERNET:
        return PORT if speed_mbps >= NEAR_PORT * ceiling else None
    return WIFI if speed_mbps >= NEAR_WIFI * ceiling else None
