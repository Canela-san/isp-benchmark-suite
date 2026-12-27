"""The computer, its network card and what they were doing when a run happened.

Everything here can be read without administrator rights and none of it says who the person is: no
serial number, no MAC address, no computer or user name. The computer's id is a keyed digest of the
system's own identifier, so the same computer is recognized and the identifier cannot be recovered.
"""

from __future__ import annotations

import hashlib
import hmac
import math
import re
import sys
from dataclasses import asdict, dataclass
from typing import Any

import psutil

from ispbench.domain import Computer
from ispbench.domain.clock import utc_now

_ID_KEY = b"ispbench computer id v1"
_PLACEHOLDERS = {
    "", "none", "n/a", "na", "unknown", "default string", "system product name", "system version",
    "system manufacturer", "to be filled by o.e.m.", "to be filled by oem", "o.e.m.", "oem",
    "not applicable", "not specified", "invalid", "undefined", "empty", "0", "x.x",
    "base board product name", "all series", "sku",
}  # fmt: skip
_COMPANY_WORDS = re.compile(
    r"[\s,]+(?:co|ltd|inc|corp|corporation|company|limited|llc|gmbh|semiconductor|electronics|"
    r"computer|technology|technologies|international|incorporated|communications)\b\.?",
    re.IGNORECASE,
)
_CARD_WORDS = re.compile(
    r"\s+(?:pci express|pcie|wireless|gigabit|ethernet|network|adapter|controller|connection|"
    r"card|family|nic|lan)$",
    re.IGNORECASE,
)


@dataclass(frozen=True, slots=True)
class Adapter:
    """The network card that carried the traffic."""

    key: str | None = None
    """What it is, not which one: ``pci:168c:003e``. The same model has the same key anywhere."""
    maker: str | None = None
    model: str | None = None
    bus: str | None = None
    """``pci``, ``usb``, ``sdio``..."""
    bus_mbps: float | None = None
    """What a USB port can carry at most: a gigabit adapter on USB 2.0 has 480."""
    driver: str | None = None
    driver_version: str | None = None
    firmware: str | None = None
    mtu: int | None = None
    duplex: str | None = None

    @property
    def name(self) -> str | None:
        """Short enough for a list: ``Qualcomm Atheros QCA6174 802.11ac``."""
        return joined(self.maker, short_card(self.model)) or self.key

    def public(self) -> dict[str, Any]:
        return {k: v for k, v in asdict(self).items() if v is not None}


@dataclass(frozen=True, slots=True)
class Moment:
    """What the computer was like at the start of the run."""

    system: str | None = None
    power: str | None = None
    """``saver``, ``balanced`` or ``performance``."""
    battery_pct: float | None = None
    memory_used_pct: float | None = None

    def public(self) -> dict[str, Any]:
        return {k: v for k, v in asdict(self).items() if v is not None}


# --- names ----------------------------------------------------------------------------------------


def meaningful(text: str | None) -> str | None:
    """``None`` for what makers leave when they fill nothing in."""
    clean = " ".join((text or "").replace("\x00", " ").split())
    return None if clean.lower().strip(" .") in {p.strip(" .") for p in _PLACEHOLDERS} else clean


def short_maker(text: str | None) -> str | None:
    """``TOSHIBA CORPORATION`` is ``Toshiba``; ``Intel Corporation`` is ``Intel``."""
    clean = meaningful(text)
    if clean is None:
        return None
    short = _COMPANY_WORDS.sub("", clean).strip(" ,.") or clean
    return short.title() if short.isupper() and len(short) > 4 else short


def short_card(text: str | None) -> str | None:
    clean = meaningful(re.sub(r"\((?:R|TM|C)\)|[®™]", "", text or "", flags=re.IGNORECASE))
    if clean is None:
        return None
    short = clean
    while (cut := _CARD_WORDS.sub("", short)) != short:
        short = cut
    return short if any(c.isdigit() for c in short) else clean


def short_cpu(text: str | None) -> str | None:
    """``Intel(R) Core(TM) i5-8250U CPU @ 1.60GHz`` is ``Intel Core i5-8250U``."""
    clean = re.sub(r"\((?:R|TM)\)|[®™]", "", text or "", flags=re.IGNORECASE)
    clean = re.sub(r"\s+(?:CPU\b.*|@.*|w(?:ith|/) .*|\S+-Core Processor.*|Processor)$", "", clean)
    clean = re.sub(r"\s+CPU(?=\s|$).*", "", clean)
    return meaningful(clean)


def joined(maker: str | None, model: str | None) -> str | None:
    """The maker and the model, without saying the maker twice."""
    if maker and model and model.lower().startswith(maker.split()[0].lower()):
        return model
    return " ".join(part for part in (maker, model) if part) or None


def installed_gb(total_bytes: int) -> int:
    """The size on the box: the system keeps some of the memory and reports a little less."""
    gb = math.ceil(total_bytes / 1024**3)
    return gb if gb <= 32 else math.ceil(gb / 4) * 4


def digest(identifier: str) -> str:
    """An id for the computer that does not give the system's identifier away."""
    return hmac.new(_ID_KEY, identifier.strip().lower().encode(), hashlib.sha256).hexdigest()[:32]


# --- reading --------------------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class Facts:
    """What each system tells, before it is tidied."""

    identifier: str | None = None
    maker: str | None = None
    model: str | None = None
    form: str | None = None
    cpu: str | None = None
    system: str | None = None
    power: str | None = None


def _facts() -> Facts:
    if sys.platform == "win32":
        from ispbench.netinfo.hardware_windows import facts

        return facts()
    elif sys.platform == "linux":
        from ispbench.netinfo.hardware_linux import facts

        return facts()
    else:
        return Facts()


def _identifier(found: str | None) -> str:
    if found:
        return found
    # A system without an identifier (a minimal container): one made up once and kept.
    from uuid import uuid4

    from ispbench import paths

    path = paths.data_dir() / "computer-id"
    try:
        kept = path.read_text(encoding="utf-8").strip()
    except OSError:
        kept = ""
    if not kept:
        kept = uuid4().hex
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(kept, encoding="utf-8")
        except OSError:
            pass
    return kept


def read_computer() -> tuple[Computer, Moment]:
    """This computer, and how it is right now."""
    found = _facts()
    now = utc_now()
    memory = psutil.virtual_memory()
    computer = Computer(
        id=digest(_identifier(found.identifier)),
        maker=short_maker(found.maker),
        model=meaningful(found.model),
        form=found.form,
        cpu=short_cpu(found.cpu),
        cores=psutil.cpu_count(logical=False) or psutil.cpu_count(),
        memory_gb=installed_gb(memory.total),
        system=found.system,
        created_at=now,
        updated_at=now,
    )
    try:
        battery = psutil.sensors_battery()
    except NotImplementedError, OSError, RuntimeError:
        battery = None
    moment = Moment(
        system=found.system,
        power=found.power,
        battery_pct=None if battery is None else round(battery.percent),
        memory_used_pct=round(memory.percent),
    )
    return computer, moment


@dataclass(frozen=True, slots=True)
class CpuTime:
    """Seconds of processor since some point: the difference between two readings is the use."""

    busy: float
    total: float
    own: float
    """Of this program, over all cores."""
    wall: float

    def use_since(self, before: CpuTime) -> tuple[float, float] | None:
        """``(computer, this program)`` in percent. The second is of one core, because one is all
        a single-threaded program can use: at 100 it cannot go faster."""
        total, wall = self.total - before.total, self.wall - before.wall
        if total <= 0 or wall <= 0:
            return None
        whole = min(100.0, max(0.0, 100 * (self.busy - before.busy) / total))
        return round(whole, 1), round(max(0.0, 100 * (self.own - before.own) / wall), 1)


def cpu_time() -> CpuTime:
    import time

    times = psutil.cpu_times()
    # Linux counts the time of virtual machines inside the user time as well.
    counted_twice = getattr(times, "guest", 0.0) + getattr(times, "guest_nice", 0.0)
    total = sum(times) - counted_twice
    idle = times.idle + getattr(times, "iowait", 0.0)
    own = psutil.Process().cpu_times()
    return CpuTime(total - idle, total, own.user + own.system, time.monotonic())


def interface_errors(interface: str | None) -> int | None:
    """Damaged packets the card saw since it was turned on, both ways."""
    if interface is None:
        return None
    try:
        counters = psutil.net_io_counters(pernic=True).get(interface)
    except OSError:
        return None
    return None if counters is None else counters.errin + counters.errout
