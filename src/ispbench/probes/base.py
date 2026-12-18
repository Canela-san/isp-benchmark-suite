"""What every probe returns, and the interface of the ICMP backends.

A probe sends one packet (or opens one connection) and says what came back. Rules shared by all of
them (docs/plano/03-metodologia.md, 3.4): monotonic clock for durations, a 2 s time limit, and a
missing reply is "no reply", never 0 ms.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum
from typing import Protocol

TIMEOUT_S = 2.0
"""Past this, a probe counts as lost."""


class ReplyKind(StrEnum):
    REPLY = "reply"
    """The target answered (for TCP, a refused connection also counts: it is an answer)."""
    TTL_EXCEEDED = "ttl_exceeded"
    """A router on the way answered; used by the route probe."""
    UNREACHABLE = "unreachable"
    TIMEOUT = "timeout"
    ERROR = "error"


@dataclass(frozen=True, slots=True)
class ProbeResult:
    kind: ReplyKind
    rtt_us: int | None = None
    responder: str | None = None
    """Address that answered: the target, or a router when the TTL ran out."""
    error: str | None = None

    @property
    def answered(self) -> bool:
        return self.kind is ReplyKind.REPLY

    @property
    def rtt_ms(self) -> float | None:
        return None if self.rtt_us is None else self.rtt_us / 1000


TIMED_OUT = ProbeResult(ReplyKind.TIMEOUT)


class IcmpUnavailableError(RuntimeError):
    """The system does not let this program send ICMP echo requests."""


class IcmpBackend(Protocol):
    """Sends one ICMP echo request. Implementations: Linux datagram sockets, Windows
    IcmpSendEcho2, and the simulated network of the tests."""

    name: str

    async def echo(
        self, address: str, *, timeout: float = TIMEOUT_S, ttl: int | None = None
    ) -> ProbeResult: ...
