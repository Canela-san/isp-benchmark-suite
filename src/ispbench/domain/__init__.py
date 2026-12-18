"""Domain model: scenarios, runs and their results. No I/O, no Qt."""

from ispbench.domain.enums import (
    AccessTech,
    Direction,
    Medium,
    Origin,
    Phase,
    ProbeKind,
    Profile,
    ResultStatus,
    RunStatus,
    ThroughputKind,
    Trigger,
    WifiStandard,
)
from ispbench.domain.ids import new_id, uuid7, uuid7_from
from ispbench.domain.models import (
    LatencySeries,
    RouteHop,
    RouteTrace,
    Run,
    RunBundle,
    RunPrivate,
    Scenario,
    ThroughputTest,
)

__all__ = [
    "AccessTech",
    "Direction",
    "LatencySeries",
    "Medium",
    "Origin",
    "Phase",
    "ProbeKind",
    "Profile",
    "ResultStatus",
    "RouteHop",
    "RouteTrace",
    "Run",
    "RunBundle",
    "RunPrivate",
    "RunStatus",
    "Scenario",
    "ThroughputKind",
    "ThroughputTest",
    "Trigger",
    "WifiStandard",
    "new_id",
    "uuid7",
    "uuid7_from",
]
