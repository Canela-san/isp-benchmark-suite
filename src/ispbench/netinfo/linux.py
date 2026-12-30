"""Connection context on Linux: ``/proc``, ``/sys``, ``ip`` and ``iw``. No root needed."""

from __future__ import annotations

import ctypes
import fcntl
import ipaddress
import json
import shutil
import socket
import struct
import subprocess
import sys
from dataclasses import replace
from pathlib import Path

from ispbench.domain import Medium
from ispbench.egress import Link, current
from ispbench.netinfo import NetContext, is_vpn_name
from ispbench.netinfo.radio import Radio, parse_station, with_survey
from ispbench.netinfo.wifi import (
    Around,
    Heard,
    WifiInfo,
    crowding,
    merge_iw_info,
    parse_iw_link,
    parse_nmcli_heard,
    parse_nmcli_list,
    parse_power_save,
)
from ispbench.paths import system_environment

# Imported only on Linux (netinfo.collect); the assert also tells mypy to skip this file elsewhere.
assert sys.platform == "linux"  # noqa: S101

SYS_NET = Path("/sys/class/net")
PROC_ROUTE = Path("/proc/net/route")
PROC_ROUTE6 = Path("/proc/net/ipv6_route")
_RTF_REJECT = 0x0200


def _run(*argv: str, timeout: float = 3.0) -> str | None:
    """A system tool's output, or ``None``. Always an argument list, never a shell."""
    if shutil.which(argv[0]) is None:
        return None
    try:
        done = subprocess.run(  # noqa: S603
            argv,
            capture_output=True,
            text=True,
            timeout=timeout,
            check=False,
            env=system_environment(),
        )
    except OSError, subprocess.TimeoutExpired:
        return None
    return done.stdout if done.returncode == 0 else None


def default_routes_v4(text: str | None = None) -> list[tuple[str, str | None, int]]:
    """``(interface, gateway, metric)`` of the IPv4 default routes, best first."""
    if text is None:
        try:
            text = PROC_ROUTE.read_text()
        except OSError:
            return []
    routes = []
    for line in text.splitlines()[1:]:
        fields = line.split()
        if len(fields) < 8 or fields[1] != "00000000" or fields[7] != "00000000":
            continue
        flags = int(fields[3], 16)
        if flags & _RTF_REJECT:
            continue
        gateway_raw = int(fields[2], 16)
        gateway = socket.inet_ntoa(struct.pack("<I", gateway_raw)) if gateway_raw else None
        routes.append((fields[0], gateway, int(fields[6])))
    return sorted(routes, key=lambda r: r[2])


def default_routes_v6(text: str | None = None) -> list[tuple[str, str | None, int]]:
    if text is None:
        try:
            text = PROC_ROUTE6.read_text()
        except OSError:
            return []
    routes = []
    for line in text.splitlines():
        fields = line.split()
        if len(fields) < 10 or fields[0] != "0" * 32 or fields[1] != "00":
            continue
        if fields[9] == "lo" or int(fields[8], 16) & _RTF_REJECT:
            continue
        hop = ipaddress.IPv6Address(bytes.fromhex(fields[4]))
        routes.append((fields[9], None if hop.is_unspecified else str(hop), int(fields[5], 16)))
    return sorted(routes, key=lambda r: r[2])


def route_device(destination: str) -> tuple[str | None, str | None]:
    """``(interface, gateway)`` the kernel would use for ``destination``, policy routing
    included (VPNs often route through rules, not the main table)."""
    output = _run("ip", "-j", "route", "get", destination)
    if not output:
        return None, None
    try:
        routes = json.loads(output)
    except json.JSONDecodeError:
        return None, None
    if not routes:
        return None, None
    return routes[0].get("dev"), routes[0].get("gateway")


def iface_kind(name: str, sys_net: Path = SYS_NET) -> Medium:
    base = sys_net / name
    if (base / "wireless").exists() or (base / "phy80211").exists():
        return Medium.WIFI
    try:
        uevent = (base / "uevent").read_text()
    except OSError:
        uevent = ""
    if "DEVTYPE=wwan" in uevent or name.startswith(("wwan", "ww")):
        return Medium.CELLULAR
    try:
        arp_type = int((base / "type").read_text().strip())
    except OSError, ValueError:
        arp_type = None
    if arp_type == 1 and (base / "device").exists():
        return Medium.ETHERNET
    return Medium.OTHER


def link_speed(name: str, sys_net: Path = SYS_NET) -> float | None:
    try:
        speed = int((sys_net / name / "speed").read_text().strip())
    except OSError, ValueError:
        return None
    return float(speed) if speed > 0 else None


def ports_linux(sys_net: Path = SYS_NET) -> dict[str, float]:
    found = {}
    for base in sorted(sys_net.iterdir()) if sys_net.is_dir() else ():
        if iface_kind(base.name, sys_net) is Medium.ETHERNET:
            found[base.name] = link_speed(base.name, sys_net) or 0.0
    return found


SIOCETHTOOL = 0x8946
ETHTOOL_GSET = 0x1
_MODES = ((0, 10.0), (1, 10.0), (2, 100.0), (3, 100.0), (4, 1000.0), (5, 1000.0), (12, 10000.0),
          (15, 2500.0))  # fmt: skip
"""Bits of the modes of a port and their speeds, from ``linux/ethtool.h``."""


def fastest(modes: int) -> float | None:
    return max((speed for bit, speed in _MODES if modes >> bit & 1), default=None)


def parse_modes(answer: bytes) -> tuple[float | None, float | None]:
    """From a ``struct ethtool_cmd``: the modes supported and the ones of the other end."""
    supported, partner = (struct.unpack_from("I", answer, at)[0] for at in (4, 32))
    return fastest(supported), fastest(partner)


def abilities(name: str) -> tuple[float | None, float | None]:
    """What this end of the cable can do and what the other end said it can, as ``ethtool`` shows
    them. Reading needs no permission; a card that does not say gives ``None``."""
    answer = ctypes.create_string_buffer(struct.pack("I", ETHTOOL_GSET), 44)
    request = struct.pack("16sP", name.encode()[:15], ctypes.addressof(answer))
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
            fcntl.ioctl(sock.fileno(), SIOCETHTOOL, request)
    except OSError:
        return None, None
    return parse_modes(answer.raw)


def links_linux() -> list[Link]:
    found: dict[str, Link] = {}
    for name, _, _ in default_routes_v4():
        if name in found or is_vpn_name(name):
            continue
        kind = iface_kind(name)
        if kind is not Medium.OTHER:
            found[name] = Link(name, kind)
    return list(found.values())


def link_dns(name: str) -> tuple[str, ...]:
    """The resolvers of one connection, when systemd-resolved keeps them apart."""
    text = _run("resolvectl", "dns", name) or ""
    servers = []
    for word in text.partition("):")[2].split():
        address = word.partition("%")[0].partition("#")[0]
        try:
            ipaddress.ip_address(address)
        except ValueError:
            continue
        servers.append(address)
    return tuple(servers)


def dns_servers() -> tuple[str, ...]:
    """The resolvers the system really asks. With systemd-resolved, /etc/resolv.conf points to a
    local stub (127.0.0.53); the upstream servers are in /run/systemd/resolve/resolv.conf."""
    for path in (Path("/run/systemd/resolve/resolv.conf"), Path("/etc/resolv.conf")):
        try:
            text = path.read_text()
        except OSError:
            continue
        servers = []
        for line in text.splitlines():
            fields = line.split()
            if len(fields) >= 2 and fields[0] == "nameserver":
                address = fields[1].split("%")[0]
                try:
                    if ipaddress.ip_address(address).is_loopback:
                        continue
                except ValueError:
                    continue
                servers.append(address)
        if servers:
            return tuple(servers)
    return ()


def wifi_info(name: str) -> WifiInfo | None:
    link = _run("iw", "dev", name, "link")
    if link is None:
        return WifiInfo(problem="iw_missing" if shutil.which("iw") is None else "iw_failed")
    wifi = parse_iw_link(link)
    if wifi is None:
        return None
    info = _run("iw", "dev", name, "info")
    if info:
        wifi = merge_iw_info(wifi, info)
    power = _run("iw", "dev", name, "get", "power_save")
    if power:
        wifi = replace(wifi, power_save=parse_power_save(power))
    return wifi


def wifi_now_linux(name: str) -> WifiInfo | None:
    text = _run("iw", "dev", name, "link")
    return None if text is None else parse_iw_link(text)


def radio_linux(name: str) -> Radio | None:
    station = _run("iw", "dev", name, "station", "dump")
    if not station:
        return None
    return with_survey(parse_station(station), _run("iw", "dev", name, "survey", "dump") or "")


def metered_linux(name: str) -> bool | None:
    """NetworkManager knows: phones say so when they share their connection."""
    text = _run("nmcli", "-t", "-f", "GENERAL.METERED", "device", "show", name) or ""
    answer = text.partition(":")[2].strip()
    return None if not answer or answer.startswith("unknown") else answer.startswith("yes")


def look_around_linux(name: str, wifi: WifiInfo) -> Around | None:
    """Through NetworkManager, which may scan without root. Without it, nothing is known."""
    text = _run(
        "nmcli", "-t", "-f", "IN-USE,FREQ,SIGNAL", "dev", "wifi", "list", "ifname", name,
        "--rescan", "yes", timeout=12.0,
    )  # fmt: skip
    if text is None or wifi.freq_mhz is None:
        return None
    others = [(freq, signal) for used, freq, signal in parse_nmcli_list(text) if not used]
    return crowding(others, wifi.freq_mhz, wifi.width_mhz)


def heard_linux(name: str, *, scan: bool) -> list[Heard] | None:
    text = _run(
        "nmcli", "-t", "-f", "IN-USE,SSID-HEX,BSSID,FREQ,SIGNAL", "dev", "wifi", "list", "ifname",
        name, "--rescan", "yes" if scan else "no", timeout=15.0,
    )  # fmt: skip
    return None if text is None else parse_nmcli_heard(text)


def collect_linux(os_name: str) -> NetContext:
    from ispbench.netinfo.hardware_linux import adapter_info

    problems: list[str] = []
    link = current()
    routes4 = [r for r in default_routes_v4() if link is None or r[0] == link.interface]
    routes6 = default_routes_v6()
    device, via = route_device("1.1.1.1") if link is None else (link.interface, None)
    vpn_interface = device if device and is_vpn_name(device) else None
    physical = [r for r in routes4 if not is_vpn_name(r[0])]
    if physical:
        interface, gateway4, _ = physical[0]
    elif device and not vpn_interface:
        interface, gateway4 = device, via
    else:
        interface, gateway4 = None, None
    if routes4 and is_vpn_name(routes4[0][0]):
        vpn_interface = vpn_interface or routes4[0][0]
    gateway6 = next((gw for dev, gw, _ in routes6 if dev == interface and gw), None)
    if interface is None:
        problems.append("no_default_route")
        return NetContext(os=os_name, problems=tuple(problems), dns_servers=dns_servers())
    kind = iface_kind(interface)
    wifi = wifi_info(interface) if kind is Medium.WIFI else None
    own, peer = abilities(interface) if kind is Medium.ETHERNET else (None, None)
    resolvers = (link_dns(interface) if link is not None else ()) or dns_servers()
    if wifi is not None and wifi.problem:
        problems.append(f"wifi:{wifi.problem}")
    return NetContext(
        os=os_name,
        interface=interface,
        iface_kind=kind,
        link_mbps=link_speed(interface) if kind is not Medium.WIFI else None,
        port_max_mbps=own,
        port_peer_mbps=peer,
        gateway_v4=gateway4,
        gateway_v6=gateway6,
        vpn=vpn_interface is not None,
        vpn_interface=vpn_interface,
        wifi=wifi,
        adapter=adapter_info(interface),
        dns_servers=resolvers,
        problems=tuple(problems),
    )
