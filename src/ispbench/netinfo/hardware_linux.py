"""The computer and the network card on Linux: ``/sys``, ``/proc`` and what udev already knows."""

from __future__ import annotations

import array
import fcntl
import platform
import re
import socket
import struct
import sys
from pathlib import Path

from ispbench.egress import current
from ispbench.netinfo.hardware import Adapter, Facts, meaningful, short_maker

assert sys.platform == "linux"  # noqa: S101 - see netinfo.linux

DMI = Path("/sys/class/dmi/id")
SYS_NET = Path("/sys/class/net")
UDEV = Path("/run/udev/data")
PROFILE = Path("/sys/firmware/acpi/platform_profile")
CPU = Path("/sys/devices/system/cpu/cpu0/cpufreq")
_LAPTOPS = {8, 9, 10, 11, 14, 31, 32}
_TABLETS = {30}
_DESKTOPS = {3, 4, 5, 6, 7, 13, 15, 16, 24, 35, 36}
_SERVERS = {17, 23, 28, 29}
_POWER = {
    "low-power": "saver", "quiet": "saver", "cool": "saver", "power": "saver",
    "balance_power": "saver", "balanced": "balanced", "balanced-performance": "balanced",
    "balance_performance": "balanced", "default": "balanced", "performance": "performance",
}  # fmt: skip
_SIOCETHTOOL = 0x8946
_ETHTOOL_GDRVINFO = 0x3


def _read(path: Path) -> str | None:
    try:
        return path.read_text(encoding="utf-8", errors="replace").strip("\x00\n ") or None
    except OSError:
        return None


# --- the computer ---------------------------------------------------------------------------------


def facts(dmi: Path = DMI) -> Facts:
    maker = meaningful(_read(dmi / "sys_vendor"))
    model = meaningful(_read(dmi / "product_name"))
    if maker and maker.lower().startswith("lenovo"):
        # Lenovo writes a part number where the others write the model.
        model = meaningful(_read(dmi / "product_version")) or model
    if model is None:
        maker = meaningful(_read(dmi / "board_vendor")) or maker
        model = meaningful(_read(dmi / "board_name")) or _read(Path("/proc/device-tree/model"))
    try:
        system = platform.freedesktop_os_release().get("PRETTY_NAME")
    except OSError:
        system = None
    return Facts(
        identifier=_read(Path("/etc/machine-id")) or _read(Path("/var/lib/dbus/machine-id")),
        maker=maker,
        model=model,
        form=form_of(_read(dmi / "chassis_type")),
        cpu=_cpu_name(),
        system=system,
        power=power_mode(),
    )


def form_of(chassis_type: str | None) -> str | None:
    if chassis_type is None or not chassis_type.isdigit():
        return None
    number = int(chassis_type)
    for name, numbers in (
        ("laptop", _LAPTOPS), ("tablet", _TABLETS), ("desktop", _DESKTOPS), ("server", _SERVERS),
    ):  # fmt: skip
        if number in numbers:
            return name
    return None


def _cpu_name() -> str | None:
    match = re.search(r"^model name\s*:\s*(.+)$", _read(Path("/proc/cpuinfo")) or "", re.MULTILINE)
    return match[1] if match else None


def power_mode() -> str | None:
    """The energy profile chosen in the system, however it is applied."""
    for path in (PROFILE, CPU / "energy_performance_preference"):
        mode = _POWER.get(_read(path) or "")
        if mode:
            return mode
    return None


# --- the card -------------------------------------------------------------------------------------


def adapter_info(name: str, sys_net: Path = SYS_NET, udev: Path = UDEV) -> Adapter:
    base = sys_net / name
    device = base / "device"
    known = _udev(_read(base / "ifindex"), udev)
    bus = _target(device / "subsystem") or known.get("ID_BUS")
    holder = device.resolve().parent if bus == "usb" else device
    vendor = _hex(_read(holder / ("idVendor" if bus == "usb" else "vendor")))
    product = _hex(_read(holder / ("idProduct" if bus == "usb" else "device")))
    maker = known.get("ID_VENDOR_FROM_DATABASE")
    model = known.get("ID_MODEL_FROM_DATABASE")
    speed = None
    if bus == "usb":
        maker = maker or _read(holder / "manufacturer")
        model = model or _read(holder / "product")
        speed = _number(_read(holder / "speed"))
    driver, version, firmware = driver_info(name)
    mtu = _number(_read(base / "mtu"))
    duplex = _read(base / "duplex")
    return Adapter(
        key=f"{bus}:{vendor}:{product}" if bus and vendor and product else None,
        maker=short_maker(maker),
        model=meaningful(model),
        bus=bus,
        bus_mbps=speed,
        driver=_target(device / "driver") or driver,
        # The drivers that come with the kernel repeat its version.
        driver_version=None if version == platform.release() else version,
        firmware=firmware,
        mtu=None if mtu is None else int(mtu),
        duplex=duplex if duplex in ("full", "half") else None,
    )


def _target(path: Path) -> str | None:
    try:
        return path.resolve(strict=True).name
    except OSError:
        return None


def _hex(text: str | None) -> str | None:
    clean = (text or "").removeprefix("0x").lower()
    return clean if re.fullmatch(r"[0-9a-f]{4}", clean) else None


def _number(text: str | None) -> float | None:
    try:
        value = float(text or "")
    except ValueError:
        return None
    return value if value > 0 else None


def _udev(ifindex: str | None, folder: Path) -> dict[str, str]:
    """What udev found out about the card when it appeared: the names from its hardware list."""
    text = _read(folder / f"n{ifindex}") if ifindex else None
    pairs = (line[2:].partition("=") for line in (text or "").splitlines() if line[:2] == "E:")
    return {key: value for key, _, value in pairs}


def driver_info(name: str) -> tuple[str | None, str | None, str | None]:
    """``(driver, version, firmware)``, as ``ethtool -i`` shows."""
    answer = array.array("B", struct.pack("I", _ETHTOOL_GDRVINFO) + bytes(192))
    request = struct.pack("16sP16x", name.encode()[:15], answer.buffer_info()[0])
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as handle:
            fcntl.ioctl(handle.fileno(), _SIOCETHTOOL, request)
    except OSError:
        return None, None, None
    raw = answer.tobytes()
    parts = [raw[i : i + 32].split(b"\x00")[0].decode("ascii", "replace") for i in (4, 36, 68)]
    driver, version, firmware = (meaningful(part) for part in parts)
    return driver, version, firmware


def mac_of(address: str | None) -> str | None:
    """The hardware address of a neighbor (the router), from the system's own table. Two networks
    may have a router at the same address: the card tells them apart."""
    link = current()
    for line in (_read(Path("/proc/net/arp")) or "").splitlines()[1:]:
        fields = line.split()
        if len(fields) < 6 or fields[0] != address or fields[3] == "00:00:00:00:00:00":
            continue
        if link is None or fields[5] == link.interface:
            return fields[3].lower()
    return None
