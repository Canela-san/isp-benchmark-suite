"""Scenarios, runs and their results (docs/plano/02-produto.md, 2.4, and 04-dados.md, 4.4).

Immutable dataclasses. Absent values are ``None``, never 0: a failed probe or a field the system
could not read stays empty, and the analysis knows the difference. Units are in the field names.
"""

from __future__ import annotations

import json
import math
import re
from collections.abc import Mapping
from dataclasses import dataclass, field, replace
from datetime import date
from typing import Any

from ispbench.domain.enums import (
    AccessTech,
    Direction,
    EventKind,
    Medium,
    Origin,
    Phase,
    Place,
    ProbeKind,
    Profile,
    ResultStatus,
    RunStatus,
    SkipReason,
    ThroughputKind,
    Trigger,
    WifiStandard,
)


def _check_pct(name: str, value: float | None) -> None:
    if value is not None and not 0.0 <= value <= 100.0:
        raise ValueError(f"{name} must be between 0 and 100, got {value}")


def _check_non_negative(name: str, value: float | None) -> None:
    if value is not None and value < 0:
        raise ValueError(f"{name} cannot be negative, got {value}")


DECIDING = ("price_month", "price_setup", "contract_months", "needs")
"""What the person said of the money and of the home, to decide. It is of nobody else's business:
it stays out of what is shared."""


@dataclass(frozen=True, slots=True, kw_only=True)
class Scenario:
    """What is being evaluated: an ISP in a home. The room and the connection are of each run;
    it has its own title and description."""

    id: str
    title: str
    description: str = ""
    isp_name: str | None = None
    isp_asn: int | None = None
    access_tech: AccessTech | None = None
    plan_down_mbps: float | None = None
    plan_up_mbps: float | None = None
    medium: Medium = Medium.OTHER
    wifi_standard: WifiStandard | None = None
    wifi_band_ghz: float | None = None
    router_label: str | None = None
    location_label: str | None = None
    device_label: str | None = None
    color: str | None = None
    plan_id: str | None = None
    """The floor plan of the home, shared by the scenarios measured there."""
    price_month: float | None = None
    """In the money of the person."""
    price_setup: float | None = None
    """Paid once, to have it installed."""
    contract_months: int | None = None
    """For how long leaving it costs a fine."""
    needs: tuple[tuple[str, int], ...] = ()
    """What the home does online at the same time: ``("video_4k", 2)``."""
    tags: tuple[str, ...] = ()
    origin: Origin = Origin.LOCAL
    archived: bool = False
    starred: bool = False
    """Among the first of every list."""
    created_at: str
    updated_at: str

    def __post_init__(self) -> None:
        if not self.title.strip():
            raise ValueError("a scenario needs a title")
        _check_non_negative("plan_down_mbps", self.plan_down_mbps)
        _check_non_negative("plan_up_mbps", self.plan_up_mbps)
        _check_non_negative("price_month", self.price_month)
        _check_non_negative("price_setup", self.price_setup)
        _check_non_negative("contract_months", self.contract_months)
        if any(count < 0 for _, count in self.needs):
            raise ValueError("nobody does something less than zero times")
        if self.wifi_band_ghz is not None and self.wifi_band_ghz not in (2.4, 5.0, 6.0):
            raise ValueError(f"unknown Wi-Fi band: {self.wifi_band_ghz} GHz")

    @property
    def only_one_medium(self) -> bool:
        """Whether it is about the cable, or about the Wi-Fi, and not about any of them."""
        return self.medium not in (Medium.ANY, Medium.OTHER)

    def to_share(self) -> Scenario:
        """As it goes to someone else."""
        return replace(self, price_month=None, price_setup=None, contract_months=None, needs=())


@dataclass(frozen=True, slots=True, kw_only=True)
class Computer:
    """A computer that measured. ``id`` is made from the system's own identifier and does not give
    it away (``netinfo.hardware``)."""

    id: str
    name: str | None = None
    """What the person calls it."""
    maker: str | None = None
    model: str | None = None
    form: str | None = None
    """``laptop``, ``desktop``, ``tablet`` or ``server``."""
    cpu: str | None = None
    cores: int | None = None
    memory_gb: int | None = None
    system: str | None = None
    """As last seen; each run keeps the one it had."""
    created_at: str
    updated_at: str


TIME_OF_DAY = re.compile(r"([01]\d|2[0-3]):[0-5]\d")


@dataclass(frozen=True, slots=True, kw_only=True)
class Campaign:
    """Runs of a scenario at fixed times of the day, for some days (docs/plano/02-produto.md)."""

    id: str
    scenario_id: str
    title: str
    profile: Profile = Profile.STANDARD
    times: tuple[str, ...]
    """Local times, ``HH:MM``, in order."""
    speed_tests_per_day: int
    """How many of the day's runs include the speed test: it is what spends data."""
    starts_on: str
    """Local date, ``YYYY-MM-DD``."""
    days: int | None
    """``None``: until someone stops it."""
    active: bool = True
    every_link: bool = False
    """Measure by each connection that is on, one after the other, instead of only one."""
    room: str | None = None
    """Where the computer stays meanwhile."""
    changed_at: str | None = None
    """When the schedule last changed: what was not measured before then was not missed."""
    created_at: str
    updated_at: str

    def __post_init__(self) -> None:
        if not self.title.strip():
            raise ValueError("a campaign needs a title")
        if not self.times:
            raise ValueError("a campaign needs at least one time of the day")
        if any(not TIME_OF_DAY.fullmatch(t) for t in self.times):
            raise ValueError(f"times must be HH:MM, got {self.times}")
        if list(self.times) != sorted(set(self.times)):
            raise ValueError("times must be in order, without repetition")
        if not 0 <= self.speed_tests_per_day <= len(self.times):
            raise ValueError("speed tests per day must be between 0 and the number of times")
        if self.days is not None and self.days < 1:
            raise ValueError("a campaign lasts at least one day")
        date.fromisoformat(self.starts_on)


@dataclass(frozen=True, slots=True, kw_only=True)
class CampaignSkip:
    """A moment of a campaign that was reached and not measured."""

    campaign_id: str
    at: str
    reason: SkipReason


@dataclass(frozen=True, slots=True, kw_only=True)
class Run:
    """One execution of tests inside a scenario. It records what was observed, which may differ
    from what the scenario declares (a 6 GHz scenario measured on 5 GHz, for instance)."""

    id: str
    scenario_id: str
    campaign_id: str | None = None
    title: str | None = None
    notes: str = ""
    profile: Profile
    trigger: Trigger
    status: RunStatus
    started_at: str
    ended_at: str | None = None
    local_tz: str
    app_version: str
    method_version: int
    os: str | None = None
    iface_kind: Medium | None = None
    link_mbps: float | None = None
    wifi_standard: WifiStandard | None = None
    wifi_freq_mhz: int | None = None
    wifi_channel: int | None = None
    wifi_width_mhz: int | None = None
    wifi_rssi_dbm: float | None = None
    wifi_tx_mbps: float | None = None
    wifi_rx_mbps: float | None = None
    isp_asn: int | None = None
    isp_name_seen: str | None = None
    background_mbps: float | None = None
    computer_id: str | None = None
    adapter_key: str | None = None
    """The model of the network card, the same on any computer: ``pci:168c:003e``."""
    adapter_name: str | None = None
    router_name: str | None = None
    room: str | None = None
    """Where the computer was, as the person calls it: ``Quarto``."""
    spot: tuple[float, float] | None = None
    """Where in the floor plan, in meters."""
    plan_id: str | None = None
    """The floor plan the spot is on: drawn again, or moved to another home, it is no longer it."""
    floor: str | None = None
    """Which floor of it; none said is the first."""
    ignored: bool = False
    """Kept and shown, but out of every average, verdict and comparison."""
    tags: tuple[str, ...] = ()
    """The person's own words to find it by: ``chuva``, ``técnico em casa``."""
    starred: bool = False
    flags: tuple[str, ...] = ()
    context: Mapping[str, Any] = field(default_factory=dict)
    """The rest of what was read. From the database, it is only read when someone looks."""

    def __post_init__(self) -> None:
        if self.method_version < 0:
            raise ValueError("method_version cannot be negative")
        _check_non_negative("link_mbps", self.link_mbps)
        if self.spot is not None and not all(math.isfinite(v) for v in self.spot):
            raise ValueError("the spot is not a place")
        if (self.spot is None) != (self.plan_id is None):
            raise ValueError("a spot is on a plan")
        if self.floor is not None and self.spot is None:
            raise ValueError("a floor is of a spot")
        if isinstance(self.context, dict):
            # It is stored as JSON: fail here, not deep inside the database layer.
            json.dumps(self.context)


@dataclass(frozen=True, slots=True, kw_only=True)
class RunPrivate:
    """Data that identifies the person or the place. Never exported (04-dados.md, 4.7)."""

    run_id: str
    ssid: str | None = None
    bssid: str | None = None
    gateway_mac: str | None = None
    """Tells a changed router from the same one."""


@dataclass(frozen=True, slots=True, kw_only=True)
class LatencySeries:
    """Summary of the probes sent to one target in one phase. Samples are optional (the legacy
    tool only kept summaries)."""

    target_id: str
    address: str | None
    probe: ProbeKind
    ip_version: int
    phase: Phase
    sent: int
    received: int
    loss_pct: float
    rtt_min_ms: float | None = None
    rtt_p50_ms: float | None = None
    rtt_p95_ms: float | None = None
    rtt_p99_ms: float | None = None
    rtt_max_ms: float | None = None
    rtt_mean_ms: float | None = None
    rtt_stdev_ms: float | None = None
    jitter_ms: float | None = None
    max_loss_burst: int | None = None
    flags: tuple[str, ...] = ()
    samples: tuple[tuple[int, int | None], ...] = ()
    """``(t_ms, rtt_us)`` per probe; ``rtt_us`` is ``None`` when there was no reply."""

    def __post_init__(self) -> None:
        if self.ip_version not in (4, 6):
            raise ValueError(f"ip_version must be 4 or 6, got {self.ip_version}")
        if self.sent < 0 or not 0 <= self.received <= self.sent:
            raise ValueError(f"received ({self.received}) must be between 0 and sent ({self.sent})")
        _check_pct("loss_pct", self.loss_pct)


@dataclass(frozen=True, slots=True, kw_only=True)
class ThroughputTest:
    kind: ThroughputKind
    provider: str
    direction: Direction
    status: ResultStatus
    server_id: str | None = None
    server_name: str | None = None
    server_location: str | None = None
    streams: int | None = None
    duration_s: float | None = None
    bytes: int | None = None
    mbps_mean: float | None = None
    mbps_p50: float | None = None
    mbps_p90: float | None = None
    error: str | None = None
    raw: dict[str, Any] | None = None
    """Provider response, already without IP addresses and coordinates."""
    samples: tuple[tuple[int, float], ...] = ()
    """``(t_ms, mbps)`` every 250 ms, ``t_ms`` counted from the start of the run."""

    def __post_init__(self) -> None:
        for name in ("mbps_mean", "mbps_p50", "mbps_p90", "duration_s", "bytes"):
            _check_non_negative(name, getattr(self, name))
        if self.status is ResultStatus.OK and self.error:
            raise ValueError("a successful test cannot carry an error")
        if any(mbps < 0 for _, mbps in self.samples):
            raise ValueError("throughput samples cannot be negative")
        if self.raw is not None:
            json.dumps(self.raw)


@dataclass(frozen=True, slots=True, kw_only=True)
class RouteHop:
    hop: int
    address: str | None = None
    hostname: str | None = None
    asn: int | None = None
    sent: int | None = None
    received: int | None = None
    loss_pct: float | None = None
    rtt_last_ms: float | None = None
    rtt_best_ms: float | None = None
    rtt_avg_ms: float | None = None
    rtt_worst_ms: float | None = None
    rtt_stdev_ms: float | None = None

    def __post_init__(self) -> None:
        if self.hop < 1:
            raise ValueError(f"hop numbers start at 1, got {self.hop}")
        _check_pct("loss_pct", self.loss_pct)


@dataclass(frozen=True, slots=True, kw_only=True)
class RouteTrace:
    target_id: str
    address: str | None
    phase: Phase
    tool: str
    probes_per_hop: int | None = None
    reached: bool | None = None
    hops: tuple[RouteHop, ...] = ()


@dataclass(frozen=True, slots=True, kw_only=True)
class RunEvent:
    """Something that happened at a moment of the run: an outage, a change of access point."""

    t_ms: int
    kind: EventKind
    duration_ms: int | None = None
    detail: dict[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        _check_non_negative("t_ms", self.t_ms)
        _check_non_negative("duration_ms", self.duration_ms)
        json.dumps(self.detail)


@dataclass(frozen=True, slots=True, kw_only=True)
class RunBundle:
    """A run and everything measured in it, saved in one transaction."""

    run: Run
    private: RunPrivate | None = None
    latency: tuple[LatencySeries, ...] = ()
    throughput: tuple[ThroughputTest, ...] = ()
    routes: tuple[RouteTrace, ...] = ()
    events: tuple[RunEvent, ...] = ()
    computer: Computer | None = None

    def __post_init__(self) -> None:
        if self.computer is not None and self.computer.id != self.run.computer_id:
            raise ValueError("the computer is not the one of the run")
        if self.private is not None and self.private.run_id != self.run.id:
            raise ValueError("private data belongs to another run")


@dataclass(frozen=True, slots=True, kw_only=True)
class WatchSpan:
    """A stretch of time the outage watch was looking, by one connection. Without it, "no outages"
    could just mean the computer was off."""

    id: str
    scenario_id: str
    started_at: str
    ended_at: str
    medium: Medium | None = None


@dataclass(frozen=True, slots=True, kw_only=True)
class Outage:
    id: str
    scenario_id: str
    started_at: str
    ended_at: str | None = None
    """``None``: still down when last seen."""
    place: Place
    medium: Medium | None = None


@dataclass(frozen=True, slots=True, kw_only=True)
class PortDrop:
    """The port of the cable went from a speed to a lower one, or lost contact for a moment: the
    sign of a bad cable, a badly crimped plug or a worn port."""

    id: str
    scenario_id: str
    started_at: str
    ended_at: str | None = None
    """``None``: it had not come back when last seen."""
    before_mbps: float
    after_mbps: float
    """0: no contact."""

    def __post_init__(self) -> None:
        _check_non_negative("after_mbps", self.after_mbps)
        if self.before_mbps <= self.after_mbps:
            raise ValueError("a drop goes to a lower speed")


@dataclass(frozen=True, slots=True, kw_only=True)
class Milestone:
    """Something that happened, as the person tells it: ``troquei o roteador``."""

    id: str
    scenario_id: str | None = None
    """``None``: it matters to every scenario."""
    at: str
    title: str
    notes: str = ""
    created_at: str
    updated_at: str

    def __post_init__(self) -> None:
        if not self.title.strip():
            raise ValueError("a milestone needs a title")


@dataclass(frozen=True, slots=True, kw_only=True)
class Contact:
    """One time the person talked to the ISP, or to who watches over it, about a problem."""

    id: str
    scenario_id: str
    at: str
    who: str = "isp"
    """``isp``, ``ombudsman``, ``regulator``, ``consumer`` or ``other``."""
    channel: str = "phone"
    """``phone``, ``chat``, ``app``, ``site``, ``visit`` or ``other``."""
    protocol: str = ""
    notes: str = ""
    promised_for: str | None = None
    """The day they said it would be solved, ``YYYY-MM-DD``."""
    solved: bool = False
    created_at: str
    updated_at: str

    def __post_init__(self) -> None:
        if self.promised_for is not None:
            date.fromisoformat(self.promised_for)


@dataclass(frozen=True, slots=True, kw_only=True)
class Session:
    """A game or a meeting that was followed (``ispbench.follow``)."""

    id: str
    scenario_id: str
    kind: str
    """``game`` or ``meeting``."""
    title: str = ""
    started_at: str
    ended_at: str | None = None
    data: Mapping[str, Any] = field(default_factory=dict)
    """What ``analysis.sitting.packed`` made of it."""
    created_at: str


@dataclass(frozen=True, slots=True, kw_only=True)
class NetworkCheck:
    """Whether the ISP gets in the way (``tools/interference.py`` says what is in ``data``)."""

    id: str
    scenario_id: str
    at: str
    data: Mapping[str, Any]


@dataclass(frozen=True, slots=True, kw_only=True)
class Arranged:
    """A panel or a filter the person gave a name (``ispbench.explore`` reads ``data``)."""

    id: str
    name: str
    data: Mapping[str, Any]
    created_at: str
    updated_at: str

    def __post_init__(self) -> None:
        if not self.name.strip():
            raise ValueError("it needs a name")
