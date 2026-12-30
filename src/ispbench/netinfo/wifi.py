"""Wi-Fi facts that do not depend on the system: bands, channels, standards, and the text of ``iw``.

How the standard is told apart (docs/plano/03-metodologia.md, 3.8): HT is Wi-Fi 4, VHT is Wi-Fi 5,
HE is Wi-Fi 6, or 6E when the frequency is in the 6 GHz band, and EHT is Wi-Fi 7.
"""

from __future__ import annotations

import re
from collections.abc import Sequence
from dataclasses import dataclass, replace

from ispbench.domain import WifiStandard


@dataclass(frozen=True, slots=True)
class WifiInfo:
    standard: WifiStandard | None = None
    freq_mhz: int | None = None
    channel: int | None = None
    width_mhz: int | None = None
    rssi_dbm: float | None = None
    tx_mbps: float | None = None
    rx_mbps: float | None = None
    streams: int | None = None
    """Spatial streams in use: how many antennas carry data at once. One halves the top speed."""
    power_save: bool | None = None
    ssid: str | None = None
    """Private: kept only in ``run_private``, never exported."""
    bssid: str | None = None
    """Private, like the SSID."""
    problem: str | None = None
    """Why some facts are missing, e.g. ``location_permission`` on Windows 11."""

    @property
    def band_ghz(self) -> float | None:
        return band_of(self.freq_mhz)


def band_of(freq_mhz: float | None) -> float | None:
    if freq_mhz is None:
        return None
    if 2400 <= freq_mhz <= 2500:
        return 2.4
    if 4900 <= freq_mhz < 5925:
        return 5.0
    if 5925 <= freq_mhz <= 7125:
        return 6.0
    return None


def channel_of(freq_mhz: float | None) -> int | None:
    if freq_mhz is None:
        return None
    f = round(freq_mhz)
    if f == 2484:
        return 14
    if 2412 <= f <= 2472:
        return (f - 2407) // 5
    if 5925 < f <= 7125:
        return (f - 5950) // 5
    if 4900 <= f <= 5925:
        return (f - 5000) // 5
    return None


def freq_of(channel: int, band_ghz: float) -> int | None:
    """Center frequency of a channel; used where the system gives the channel only."""
    if band_ghz == 2.4:
        return 2484 if channel == 14 else 2407 + 5 * channel
    if band_ghz == 5.0:
        return 5000 + 5 * channel
    if band_ghz == 6.0:
        return 5950 + 5 * channel
    return None


# --- the other networks around --------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class Around:
    """How crowded the air is. Counts only: the names of the neighbours' networks are not read."""

    networks: int
    """Networks in sight, besides the one in use."""
    same_channel: int
    overlapping: int
    """On any of the channels this connection uses, the main one included."""
    strongest_dbm: float | None = None
    """The loudest of the overlapping ones."""


@dataclass(frozen=True, slots=True)
class Heard:
    """An access point in sight. Neither its name nor its address: only whether it is of this
    home."""

    freq_mhz: int
    signal_dbm: float
    mine: bool = False
    connected: bool = False


@dataclass(frozen=True, slots=True)
class Seen:
    """As the system tells it. It goes no further than ``netinfo``: see ``without_names``."""

    connected: bool
    name: str
    address: str
    freq_mhz: int
    signal_dbm: float


def _same_device(one: str, other: str) -> bool:
    """The radios of one device, and the devices of one kit, have addresses that only differ at
    the ends."""
    a, b = one.lower().split(":"), other.lower().split(":")
    return len(a) == len(b) == 6 and a[1:5] == b[1:5]


def without_names(seen: Sequence[Seen]) -> list[Heard]:
    """Which ones are of this home, and then nothing that says whose the others are."""
    own = [s for s in seen if s.connected]
    return [
        Heard(
            s.freq_mhz, s.signal_dbm, s.connected or any(
                (s.name and s.name == o.name) or _same_device(s.address, o.address) for o in own
            ), s.connected,
        )
        for s in seen
    ]  # fmt: skip


def parse_nmcli_heard(text: str) -> list[Heard]:
    """``nmcli -t -f IN-USE,SSID-HEX,BSSID,FREQ,SIGNAL dev wifi list``."""
    seen = []
    for line in text.splitlines():
        match = re.fullmatch(
            r"([* ]?):([0-9A-Fa-f]*):((?:[0-9A-Fa-f]{2}\\?:){5}[0-9A-Fa-f]{2}):(\d+) MHz:(\d+)",
            line.strip("\n"),
        )
        if match:
            seen.append(Seen(match[1] == "*", match[2], match[3].replace("\\", ""),
                              int(match[4]), int(match[5]) / 2 - 100))  # fmt: skip
    return without_names(seen)


def channel_block(freq_mhz: int, width_mhz: int) -> tuple[float, int, int]:
    """Two access points with the same block share the air. In 5 and 6 GHz the channels are grouped
    in fixed blocks of 40, 80 and 160 MHz."""
    band, channel = band_of(freq_mhz) or 0.0, channel_of(freq_mhz) or 0
    first = 1 if band == 6.0 else (149 if channel >= 149 else 36)
    size = max(20, width_mhz) // 5
    return band, first, (channel - first) // size


def crowding(others: Sequence[tuple[int, float]], freq_mhz: int, width_mhz: int | None) -> Around:
    """``others``: frequency and signal of each network in sight, without the one in use."""
    width = width_mhz or 20

    def overlaps(other: int) -> bool:
        if band_of(freq_mhz) != band_of(other):
            return False
        if band_of(freq_mhz) == 2.4:
            return abs(other - freq_mhz) < 20  # channels 5 MHz apart, each 20 MHz wide
        return channel_block(other, width) == channel_block(freq_mhz, width)

    sharing = [signal for other, signal in others if overlaps(other)]
    return Around(
        networks=len(others),
        same_channel=sum(1 for other, _ in others if other == freq_mhz),
        overlapping=len(sharing),
        strongest_dbm=max(sharing, default=None),
    )


def parse_nmcli_list(text: str) -> list[tuple[bool, int, float]]:
    """``nmcli -t -f IN-USE,FREQ,SIGNAL dev wifi list``: in use, frequency and signal in dBm."""
    found = []
    for line in text.splitlines():
        match = re.fullmatch(r"([* ]?):(\d+) MHz:(\d+)", line.strip("\n"))
        if match:
            # NetworkManager turns -100 to -50 dBm into 0 to 100.
            found.append((match[1] == "*", int(match[2]), int(match[3]) / 2 - 100))
    return found


def standard_from_modulation(modulation: str | None, freq_mhz: float | None) -> WifiStandard | None:
    """From the modulation family that ``iw`` prints with the bit rate (HT, VHT, HE, EHT)."""
    if modulation is None:
        return None
    if modulation == "EHT":
        return WifiStandard.WIFI7
    if modulation == "HE":
        return WifiStandard.WIFI6E if band_of(freq_mhz) == 6.0 else WifiStandard.WIFI6
    if modulation == "VHT":
        return WifiStandard.WIFI5
    if modulation == "HT":
        return WifiStandard.WIFI4
    return None


def standard_from_windows_phy(phy_type: int, freq_mhz: float | None) -> WifiStandard | None:
    """``DOT11_PHY_TYPE`` of the WlanAPI."""
    return standard_from_modulation(
        {7: "HT", 8: "VHT", 10: "HE", 11: "EHT"}.get(phy_type), freq_mhz
    )


# --- iw (Linux) -----------------------------------------------------------------------------------

_BITRATE = re.compile(r"(?P<rate>[\d.]+)\s*MBit/s(?P<rest>.*)")
_MODULATION = re.compile(r"\b(EHT|HE|VHT)-MCS\b|\b(MCS)\s+\d+")
_WIDTH = re.compile(r"(\d+)\s*MHz")
_STREAMS = re.compile(r"-NSS\s+(\d+)")


def _bitrate(text: str) -> tuple[float | None, str | None, int | None, int | None]:
    """Rate, modulation, width and spatial streams of a ``bitrate:`` line."""
    match = _BITRATE.search(text)
    if not match:
        return None, None, None, None
    rest = match["rest"]
    family = _MODULATION.search(rest)
    modulation = None
    if family:
        modulation = family.group(1) or "HT"
    width = _WIDTH.search(rest)
    streams = None
    if nss := _STREAMS.search(rest):
        streams = int(nss[1])
    elif modulation == "HT" and (index := re.search(r"\bMCS\s+(\d+)", rest)):
        streams = int(index[1]) // 8 + 1  # Wi-Fi 4 numbers its rates 0-7 for each stream
    return float(match["rate"]), modulation, int(width.group(1)) if width else None, streams


def parse_iw_link(text: str) -> WifiInfo | None:
    """``iw dev <if> link``. ``None`` when not connected."""
    if "Not connected" in text or "Connected to" not in text:
        return None
    info: dict[str, object] = {}
    modulations: list[str] = []
    widths: list[int] = []
    streams: list[int] = []
    for raw in text.splitlines():
        line = raw.strip()
        if line.startswith("Connected to"):
            parts = line.split()
            if len(parts) >= 3:
                info["bssid"] = parts[2].lower()
        elif line.startswith("SSID:"):
            info["ssid"] = line.removeprefix("SSID:").strip()
        elif line.startswith("freq:"):
            info["freq_mhz"] = round(float(line.split()[1]))
        elif line.startswith("signal:"):
            info["rssi_dbm"] = float(line.split()[1])
        elif line.startswith(("rx bitrate:", "tx bitrate:")):
            rate, modulation, width, antennas = _bitrate(line)
            info["rx_mbps" if line.startswith("rx") else "tx_mbps"] = rate
            if modulation:
                modulations.append(modulation)
            if width:
                widths.append(width)
            if antennas:
                streams.append(antennas)
    freq = info.get("freq_mhz")
    freq_mhz = freq if isinstance(freq, int) else None
    order = ("EHT", "HE", "VHT", "HT")
    best = next((m for m in order if m in modulations), None)
    return WifiInfo(
        standard=standard_from_modulation(best, freq_mhz),
        freq_mhz=freq_mhz,
        channel=channel_of(freq_mhz),
        width_mhz=max(widths) if widths else None,
        rssi_dbm=_float(info.get("rssi_dbm")),
        tx_mbps=_float(info.get("tx_mbps")),
        rx_mbps=_float(info.get("rx_mbps")),
        streams=max(streams) if streams else None,
        ssid=_str(info.get("ssid")),
        bssid=_str(info.get("bssid")),
    )


_INFO_CHANNEL = re.compile(r"channel\s+(\d+)\s+\((\d+)\s*MHz\)(?:,\s*width:\s*(\d+)\s*MHz)?")


def merge_iw_info(wifi: WifiInfo, text: str) -> WifiInfo:
    """``iw dev <if> info`` adds the channel width (and the channel, when ``link`` had none)."""
    match = _INFO_CHANNEL.search(text)
    if not match:
        return wifi
    channel, freq, width = int(match[1]), int(match[2]), match[3]
    return replace(
        wifi,
        channel=wifi.channel or channel,
        freq_mhz=wifi.freq_mhz or freq,
        width_mhz=int(width) if width else wifi.width_mhz,
    )


def parse_power_save(text: str) -> bool | None:
    match = re.search(r"Power save:\s*(on|off)", text)
    return None if match is None else match[1] == "on"


def _float(value: object) -> float | None:
    return float(value) if isinstance(value, int | float) else None


def _str(value: object) -> str | None:
    return value if isinstance(value, str) and value else None
