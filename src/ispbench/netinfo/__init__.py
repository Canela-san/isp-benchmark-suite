"""The state of the connection: interface, router, Wi-Fi, VPN (docs/plano/03-metodologia.md, 3.8).

Read at the start and at the end of each run. Nothing here needs administrator rights. What the
system does not tell stays ``None``; the SSID and BSSID go only to ``run_private``.
"""

from __future__ import annotations

import platform
import sys
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

import psutil

from ispbench.domain import Medium
from ispbench.egress import Link, through
from ispbench.netinfo.hardware import Adapter
from ispbench.netinfo.radio import Radio
from ispbench.netinfo.wifi import Around, Heard, WifiInfo

__all__ = [
    "Adapter",
    "Around",
    "Heard",
    "Link",
    "NetContext",
    "WifiInfo",
    "collect",
    "collect_all",
    "heard",
    "interface_bytes",
    "links",
    "look_around",
    "metered",
    "neighbor_mac",
    "radio",
    "wifi_now",
]

VPN_NAME_PREFIXES = (
    "wg", "tun", "tap", "ppp", "tailscale", "zt", "nordlynx", "proton", "cscotun", "utun",
    "ipsec", "vpn", "mullvad", "warp", "cloudflarewarp",
)  # fmt: skip


@dataclass(frozen=True, slots=True)
class NetContext:
    os: str
    interface: str | None = None
    """Interface that carries the traffic (the physical one, under a VPN)."""
    iface_kind: Medium | None = None
    link_mbps: float | None = None
    """Negotiated speed of the cable; for Wi-Fi see ``wifi``."""
    port_max_mbps: float | None = None
    """The most this end of the cable can do, and what the other end says it can. Both above
    ``link_mbps``: what is between them, the cable or a plug, does not let them."""
    port_peer_mbps: float | None = None
    gateway_v4: str | None = None
    gateway_v6: str | None = None
    vpn: bool = False
    vpn_interface: str | None = None
    wifi: WifiInfo | None = None
    adapter: Adapter | None = None
    dns_servers: tuple[str, ...] = ()
    on_battery: bool | None = None
    problems: tuple[str, ...] = field(default=())
    """What could not be read, for the diagnostics."""

    @property
    def connected(self) -> bool:
        return self.interface is not None

    @property
    def dns_in_use(self) -> str | None:
        """The first of the list, IPv4 if there is one: the system only asks the next when it
        fails."""
        ipv4 = next((s for s in self.dns_servers if ":" not in s), None)
        return ipv4 or next(iter(self.dns_servers), None)

    def signature(self) -> dict[str, Any]:
        """What must not change during a run (docs/plano/03-metodologia.md, 3.10)."""
        wifi = self.wifi
        return {
            "interface": self.interface,
            "vpn": self.vpn,
            "bssid": wifi.bssid if wifi else None,
            "band_ghz": wifi.band_ghz if wifi else None,
        }

    def public(self) -> dict[str, Any]:
        """The context as stored with the run: no SSID, no BSSID, no addresses of the computer."""
        data: dict[str, Any] = {
            "interface": self.interface,
            "iface_kind": None if self.iface_kind is None else str(self.iface_kind),
            "link_mbps": self.link_mbps,
            "vpn": self.vpn,
            "has_gateway_v4": self.gateway_v4 is not None,
            "has_gateway_v6": self.gateway_v6 is not None,
            "on_battery": self.on_battery,
        }
        if self.port_max_mbps is not None:
            data["port_max_mbps"] = self.port_max_mbps
        if self.port_peer_mbps is not None:
            data["port_peer_mbps"] = self.port_peer_mbps
        if self.wifi is not None:
            data["wifi"] = {
                "standard": None if self.wifi.standard is None else str(self.wifi.standard),
                "freq_mhz": self.wifi.freq_mhz,
                "band_ghz": self.wifi.band_ghz,
                "channel": self.wifi.channel,
                "width_mhz": self.wifi.width_mhz,
                "rssi_dbm": self.wifi.rssi_dbm,
                "tx_mbps": self.wifi.tx_mbps,
                "rx_mbps": self.wifi.rx_mbps,
                "streams": self.wifi.streams,
                "power_save": self.wifi.power_save,
                "problem": self.wifi.problem,
            }
        if self.problems:
            data["problems"] = list(self.problems)
        return data


def _battery() -> bool | None:
    try:
        battery = psutil.sensors_battery()
    except NotImplementedError, OSError, RuntimeError:
        return None
    return None if battery is None else not battery.power_plugged


def links() -> list[Link]:
    """The connections this computer could use now, the one the system prefers first. A VPN is not
    one of them: it goes over one of these."""
    if sys.platform == "win32":
        from ispbench.netinfo.windows import links_windows

        return links_windows()
    elif sys.platform == "linux":
        from ispbench.netinfo.linux import links_linux

        return links_linux()
    else:
        return []


def ports() -> dict[str, float]:
    """The speed of every cable port of this computer, in Mbps; 0 with nothing plugged in. Cheap:
    the outage watch reads it every few seconds."""
    if sys.platform == "win32":
        from ispbench.netinfo.windows import ports_windows

        return ports_windows()
    elif sys.platform == "linux":
        from ispbench.netinfo.linux import ports_linux

        return ports_linux()
    else:
        return {}


def collect() -> NetContext:
    """Read the context of this computer now: the connection the system uses, or the one chosen
    with ``egress.through``."""
    os_name = f"{platform.system()} {platform.release()}"
    if sys.platform == "win32":
        from ispbench.netinfo.windows import collect_windows

        context = collect_windows(os_name)
    elif sys.platform == "linux":
        from ispbench.netinfo.linux import collect_linux

        context = collect_linux(os_name)
    else:
        context = NetContext(os=os_name, problems=("unsupported_system",))
    return NetContext(**{**_fields(context), "on_battery": _battery()})


def collect_all(
    find: Callable[[], list[Link]] | None = None, read: Callable[[], NetContext] | None = None
) -> list[NetContext]:
    """The context of each connection that is on, the one the system prefers first."""
    find, read = find or links, read or collect
    found = find()
    if len(found) < 2:
        return [read()]
    contexts = []
    for link in found:
        with through(link):
            contexts.append(read())
    return contexts


def look_around(context: NetContext) -> Around | None:
    """How crowded the Wi-Fi is. It makes the card listen to every channel for some seconds, so it
    only happens when nothing is being measured."""
    if context.interface is None or context.wifi is None or context.wifi.freq_mhz is None:
        return None
    if sys.platform == "win32":
        from ispbench.netinfo.windows import look_around_windows

        return look_around_windows(context.wifi)
    elif sys.platform == "linux":
        from ispbench.netinfo.linux import look_around_linux

        return look_around_linux(context.interface, context.wifi)
    else:
        return None


def wifi_now(context: NetContext) -> WifiInfo | None:
    """Only which access point the card is on and how loud it is: light enough to ask several times
    in a second."""
    if context.interface is None:
        return None
    if sys.platform == "win32":
        from ispbench.netinfo.windows import wifi_now_windows

        return wifi_now_windows(context.interface)
    elif sys.platform == "linux":
        from ispbench.netinfo.linux import wifi_now_linux

        return wifi_now_linux(context.interface)
    else:
        return None


def heard(context: NetContext, *, scan: bool = True) -> list[Heard] | None:
    """Every Wi-Fi in sight, without saying whose. ``scan`` makes the card listen to every channel
    for some seconds; without it, this is what the system already knew."""
    if context.interface is None or context.wifi is None:
        return None
    if sys.platform == "win32":
        from ispbench.netinfo.windows import heard_windows

        return heard_windows(context.wifi, scan=scan)
    elif sys.platform == "linux":
        from ispbench.netinfo.linux import heard_linux

        return heard_linux(context.interface, scan=scan)
    else:
        return None


def radio(context: NetContext) -> Radio | None:
    """What the Wi-Fi card of ``context`` says of its work right now. Quick, and it disturbs
    nothing."""
    if context.interface is None or context.wifi is None:
        return None
    if sys.platform == "win32":
        from ispbench.netinfo.windows import radio_windows

        return radio_windows(context.interface)
    elif sys.platform == "linux":
        from ispbench.netinfo.linux import radio_linux

        return radio_linux(context.interface)
    else:
        return None


def metered(context: NetContext) -> bool | None:
    """Whether the connection has a data limit, like the one of a phone: what the system was told,
    or guesses. ``None`` when it does not say."""
    if context.iface_kind is Medium.CELLULAR:
        return True
    if context.interface is None:
        return None
    if sys.platform == "win32":
        from ispbench.netinfo.windows import metered_windows

        return metered_windows()
    elif sys.platform == "linux":
        from ispbench.netinfo.linux import metered_linux

        return metered_linux(context.interface)
    else:
        return None


def neighbor_mac(address: str | None) -> str | None:
    """The hardware address of the router, to notice when it is another one. Private: it is kept
    only in ``run_private``."""
    if sys.platform == "win32":
        from ispbench.netinfo.hardware_windows import mac_of

        return mac_of(address)
    elif sys.platform == "linux":
        from ispbench.netinfo.hardware_linux import mac_of

        return mac_of(address)
    else:
        return None


def _fields(context: NetContext) -> dict[str, Any]:
    return {name: getattr(context, name) for name in context.__dataclass_fields__}


def interface_bytes(interface: str | None) -> int | None:
    """Bytes sent plus received by ``interface`` since boot (for the background traffic)."""
    if interface is None:
        return None
    try:
        counters = psutil.net_io_counters(pernic=True).get(interface)
    except OSError:
        return None
    return None if counters is None else counters.bytes_sent + counters.bytes_recv


def is_vpn_name(name: str) -> bool:
    return name.lower().startswith(VPN_NAME_PREFIXES)
