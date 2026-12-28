"""Closed vocabularies stored as text in the database.

The values are part of the data format: never rename one, only add new ones.
"""

from __future__ import annotations

from enum import StrEnum


class Medium(StrEnum):
    ETHERNET = "ethernet"
    WIFI = "wifi"
    CELLULAR = "cellular"
    OTHER = "other"
    ANY = "any"
    """Only of a scenario: whatever the computer is on, each connection with its own numbers."""


class AccessTech(StrEnum):
    FIBER = "fiber"
    CABLE = "cable"
    DSL = "dsl"
    FWA_4G = "fwa_4g"
    FWA_5G = "fwa_5g"
    SATELLITE = "satellite"
    RADIO = "radio"
    OTHER = "other"


class WifiStandard(StrEnum):
    WIFI4 = "wifi4"
    WIFI5 = "wifi5"
    WIFI6 = "wifi6"
    WIFI6E = "wifi6e"
    WIFI7 = "wifi7"


class Profile(StrEnum):
    QUICK = "quick"
    STANDARD = "standard"
    STABILITY = "stability"
    LAN = "lan"
    SWEEP = "sweep"
    """A few seconds at each spot of the home, to make a map of it."""
    LEGACY = "legacy"
    """Runs imported from the old Bash tool (method version 0)."""


class Trigger(StrEnum):
    MANUAL = "manual"
    SCHEDULED = "scheduled"
    IMPORTED = "imported"


class SkipReason(StrEnum):
    """Why a scheduled moment of a campaign was not measured (``campaign_skip``)."""

    NO_NETWORK = "no_network"
    OTHER_NETWORK = "other_network"
    """On a Wi-Fi network where this scenario was never measured: another house, a café."""
    OTHER_MEDIUM = "other_medium"
    PAUSED = "paused"
    """The person asked the campaigns to wait."""
    BATTERY = "battery"
    """The person asked to measure only with the charger."""
    """The scenario is about the cable and the computer is on the Wi-Fi, or the other way."""
    BUSY = "busy"
    """Another measurement was still running after a long wait."""


class Place(StrEnum):
    """Where an outage was, seen from this computer."""

    HOME = "home"
    """The router went silent too: it, the Wi-Fi or the cable."""
    ISP = "isp"
    """The router answered and nothing past it did."""
    UNKNOWN = "unknown"
    """The router never answers a ping, so there is no telling."""


class RunStatus(StrEnum):
    OK = "ok"
    PARTIAL = "partial"
    FAILED = "failed"
    CANCELLED = "cancelled"


class Origin(StrEnum):
    LOCAL = "local"
    IMPORTED = "imported"
    LEGACY = "legacy"


class Phase(StrEnum):
    IDLE = "idle"
    DOWNLOAD = "download"
    UPLOAD = "upload"
    STABILITY = "stability"
    """The long idle phase of the Stability profile."""
    START = "start"
    """Route snapshot taken at the start of a run (Stability profile)."""
    MICRO = "micro"
    """Many packets a second for some seconds, looking for very short cuts."""
    SERVICES = "services"
    """Connecting to the services people use."""
    END = "end"
    """Route snapshot taken near the end of a run."""


class ProbeKind(StrEnum):
    ICMP = "icmp"
    TCP = "tcp"
    DNS = "dns"
    HTTPS = "https"
    ECHO = "echo"
    """One byte to the partner computer and back (``ispbench.lan``)."""


class ThroughputKind(StrEnum):
    INTERNET = "internet"
    LAN = "lan"


class Direction(StrEnum):
    DOWNLOAD = "download"
    UPLOAD = "upload"


class ResultStatus(StrEnum):
    OK = "ok"
    FAILED = "failed"
    SKIPPED = "skipped"


class EventKind(StrEnum):
    """Timed events of a run (``run_event``)."""

    OUTAGE = "outage"
    """Every reference target silent for 5 s or more."""
    MICRO_CUT = "micro_cut"
    """A tenth of a second or more without anything arriving; ``target`` says on which path, and
    ``home`` whether the router was silent too."""
    CONTEXT_CHANGED = "context_changed"
    """Interface, access point, band or VPN changed during the run."""
    PHASE_FAILED = "phase_failed"
    WARNING = "warning"
