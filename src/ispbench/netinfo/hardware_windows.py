"""The computer and the network card on Windows: the registry and the power status."""

from __future__ import annotations

import contextlib
import ctypes
import platform
import re
import socket
import struct
import sys
import winreg
from ctypes import wintypes

from ispbench.egress import current
from ispbench.netinfo.hardware import Adapter, Facts, meaningful

assert sys.platform == "win32"  # noqa: S101 - see netinfo.windows

_BIOS = r"HARDWARE\DESCRIPTION\System\BIOS"
_CPU = r"HARDWARE\DESCRIPTION\System\CentralProcessor\0"
_CRYPTOGRAPHY = r"SOFTWARE\Microsoft\Cryptography"
_VERSION = r"SOFTWARE\Microsoft\Windows NT\CurrentVersion"
_CARDS = r"SYSTEM\CurrentControlSet\Control\Class\{4d36e972-e325-11ce-bfc1-08002be10318}"
_FORMS = {1: "desktop", 2: "laptop", 3: "desktop", 4: "server", 5: "server", 7: "server",
          8: "tablet"}  # fmt: skip
_IDS = re.compile(r"(pci|usb)\\(?:ven|vid)_([0-9a-f]{4})&(?:dev|pid)_([0-9a-f]{4})", re.IGNORECASE)


class SYSTEM_POWER_STATUS(ctypes.Structure):  # noqa: N801 - Windows name
    _fields_ = (
        ("ACLineStatus", ctypes.c_ubyte),
        ("BatteryFlag", ctypes.c_ubyte),
        ("BatteryLifePercent", ctypes.c_ubyte),
        ("SystemStatusFlag", ctypes.c_ubyte),
        ("BatteryLifeTime", wintypes.DWORD),
        ("BatteryFullLifeTime", wintypes.DWORD),
    )


def _value(path: str, name: str) -> str | None:
    try:
        with winreg.OpenKey(
            winreg.HKEY_LOCAL_MACHINE, path, 0, winreg.KEY_READ | winreg.KEY_WOW64_64KEY
        ) as key:
            value, _ = winreg.QueryValueEx(key, name)
    except OSError:
        return None
    return value if isinstance(value, str) and value else None


def facts() -> Facts:
    maker = meaningful(_value(_BIOS, "SystemManufacturer"))
    model = meaningful(_value(_BIOS, "SystemProductName"))
    if maker and maker.lower().startswith("lenovo"):
        model = meaningful(_value(_BIOS, "SystemFamily")) or model
    if model is None:
        maker = meaningful(_value(_BIOS, "BaseBoardManufacturer")) or maker
        model = meaningful(_value(_BIOS, "BaseBoardProduct"))
    release = " ".join(
        part for part in (platform.release(), _value(_VERSION, "DisplayVersion")) if part
    )
    return Facts(
        identifier=_value(_CRYPTOGRAPHY, "MachineGuid"),
        maker=maker,
        model=model,
        form=_form(),
        cpu=_value(_CPU, "ProcessorNameString"),
        system=f"Windows {release}",
        power=_power(),
    )


def _form() -> str | None:
    with contextlib.suppress(OSError, AttributeError):
        return _FORMS.get(int(ctypes.WinDLL("powrprof").PowerDeterminePlatformRoleEx(2)))
    return None


def _power() -> str | None:
    status = SYSTEM_POWER_STATUS()
    if not ctypes.WinDLL("kernel32").GetSystemPowerStatus(ctypes.byref(status)):
        return None
    return "saver" if status.SystemStatusFlag == 1 else None


def adapter_info(guid: str, description: str, mtu: int | None) -> Adapter:
    """``guid`` is the ``AdapterName`` of ``GetAdaptersAddresses``."""
    found = _card(guid)
    ids = _IDS.search(found.get("MatchingDeviceId", "") or found.get("ComponentId", ""))
    bus = ids[1].lower() if ids else None
    return Adapter(
        key=f"{bus}:{ids[2].lower()}:{ids[3].lower()}" if ids else None,
        model=meaningful(found.get("DriverDesc") or re.sub(r"\s+#\d+$", "", description)),
        bus=bus,
        driver=meaningful(found.get("ProviderName")),
        driver_version=meaningful(found.get("DriverVersion")),
        mtu=mtu if mtu and mtu < 65536 else None,
    )


def _card(guid: str) -> dict[str, str]:
    """The registry entry of a network card, found by its GUID."""
    wanted = guid.lower()
    for index in range(100):
        path = f"{_CARDS}\\{index:04d}"
        if (_value(path, "NetCfgInstanceId") or "").lower() == wanted:
            names = ("DriverDesc", "DriverVersion", "ProviderName", "MatchingDeviceId",
                     "ComponentId")  # fmt: skip
            return {name: value for name in names if (value := _value(path, name))}
    return {}


def mac_of(address: str | None) -> str | None:
    """The hardware address of a neighbor (the router)."""
    if address is None:
        return None
    link = current()
    own = link.source_v4 if link is not None and link.source_v4 else "0.0.0.0"  # noqa: S104 - any
    try:
        destination = struct.unpack("<I", socket.inet_aton(address))[0]
        source = struct.unpack("<I", socket.inet_aton(own))[0]
    except OSError:
        return None
    raw = (ctypes.c_ubyte * 8)()
    size = wintypes.ULONG(8)
    result = ctypes.WinDLL("iphlpapi").SendARP(
        wintypes.DWORD(destination), wintypes.DWORD(source), ctypes.byref(raw), ctypes.byref(size)
    )
    if result != 0 or size.value != 6:
        return None
    return ":".join(f"{b:02x}" for b in bytes(raw)[:6])
