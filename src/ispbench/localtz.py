"""The IANA name of this computer's time zone (``America/Sao_Paulo``).

Runs store UTC times plus the local zone, so the "time of day" of a measurement is the one the
person lived (docs/plano/04-dados.md, 4.1).
"""

from __future__ import annotations

import contextlib
import os
import sys
from pathlib import Path
from zoneinfo import ZoneInfo

FALLBACK = "UTC"


def _valid(name: str) -> bool:
    try:
        ZoneInfo(name)
    except Exception:
        return False
    return True


if sys.platform == "win32":
    import time
    import winreg

    # Windows names its zones differently ("E. South America Standard Time").
    WINDOWS_ZONES = {
        "E. South America Standard Time": "America/Sao_Paulo",
        "SA Eastern Standard Time": "America/Fortaleza",
        "Bahia Standard Time": "America/Bahia",
        "Tocantins Standard Time": "America/Araguaina",
        "Central Brazilian Standard Time": "America/Cuiaba",
        "SA Western Standard Time": "America/Manaus",
        "SA Pacific Standard Time": "America/Rio_Branco",
        "UTC-02": "America/Noronha",
        "Pacific SA Standard Time": "America/Santiago",
        "Argentina Standard Time": "America/Argentina/Buenos_Aires",
        "GMT Standard Time": "Europe/London",
        "W. Europe Standard Time": "Europe/Berlin",
        "Romance Standard Time": "Europe/Paris",
        "Eastern Standard Time": "America/New_York",
        "Pacific Standard Time": "America/Los_Angeles",
        "UTC": "UTC",
    }
    BY_OFFSET = {-3: "America/Sao_Paulo", -4: "America/Manaus", -5: "America/Rio_Branco", 0: "UTC"}

    def _system_zone() -> str | None:
        try:
            with winreg.OpenKey(
                winreg.HKEY_LOCAL_MACHINE,
                r"SYSTEM\CurrentControlSet\Control\TimeZoneInformation",
            ) as key:
                name = str(winreg.QueryValueEx(key, "TimeZoneKeyName")[0])
        except OSError:
            name = ""
        if name in WINDOWS_ZONES:
            return WINDOWS_ZONES[name]
        return BY_OFFSET.get(-time.timezone // 3600)

else:

    def _system_zone() -> str | None:
        candidates = []
        with contextlib.suppress(OSError):
            link = Path("/etc/localtime").resolve()
            if "zoneinfo" in link.parts:
                candidates.append("/".join(link.parts[link.parts.index("zoneinfo") + 1 :]))
        with contextlib.suppress(OSError):
            candidates.append(Path("/etc/timezone").read_text().strip())
        return next((name for name in candidates if name and _valid(name)), None)


def local_zone_name() -> str:
    env = os.environ.get("TZ", "").lstrip(":")
    if env and _valid(env):
        return env
    zone = _system_zone()
    return zone if zone and _valid(zone) else FALLBACK
