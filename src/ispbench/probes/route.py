"""The path to a target, hop by hop (traceroute), over the ICMP backend.

Every TTL from 1 to ``max_hops`` is sent at once, a few rounds apart, like ``mtr`` does; the route
ends at the first hop where the target itself answered. A hop that never answers stays in the
route as a hop without address: many routers do not reply to expired packets, and that alone is
not a problem (docs/plano/03-metodologia.md, 3.10).
"""

from __future__ import annotations

import asyncio
import ipaddress
from collections import defaultdict
from dataclasses import dataclass

from ispbench.analysis.stats import mean, pstdev
from ispbench.domain import Phase, RouteHop, RouteTrace
from ispbench.probes.base import IcmpBackend, ProbeResult, ReplyKind

MAX_HOPS = 24
PROBES_PER_HOP = 3
ROUND_GAP_S = 0.5


@dataclass(frozen=True, slots=True)
class HopReplies:
    hop: int
    replies: tuple[ProbeResult, ...]


async def probe_hops(
    icmp: IcmpBackend,
    address: str,
    *,
    max_hops: int = MAX_HOPS,
    rounds: int = PROBES_PER_HOP,
    timeout: float = 2.0,
    gap_s: float = ROUND_GAP_S,
) -> tuple[list[HopReplies], bool]:
    """Send ``rounds`` probes to each TTL. Returns the hops up to the target and whether it was
    reached."""
    per_hop: dict[int, list[ProbeResult]] = defaultdict(list)
    for round_number in range(rounds):
        if round_number:
            await asyncio.sleep(gap_s)
        results = await asyncio.gather(
            *(icmp.echo(address, timeout=timeout, ttl=ttl) for ttl in range(1, max_hops + 1))
        )
        for ttl, result in enumerate(results, start=1):
            per_hop[ttl].append(result)
    reached_at = next(
        (ttl for ttl in sorted(per_hop) if any(r.kind is ReplyKind.REPLY for r in per_hop[ttl])),
        None,
    )
    last = reached_at or _last_answering_hop(per_hop) or 0
    hops = [HopReplies(ttl, tuple(per_hop[ttl])) for ttl in range(1, last + 1)]
    return hops, reached_at is not None


def _last_answering_hop(per_hop: dict[int, list[ProbeResult]]) -> int | None:
    answering = [ttl for ttl, results in per_hop.items() if any(r.responder for r in results)]
    return max(answering) if answering else None


def summarize_hops(hops: list[HopReplies]) -> tuple[RouteHop, ...]:
    """One row per hop and responder (a hop has several rows when the path branches)."""
    rows: list[RouteHop] = []
    for hop in hops:
        by_responder: dict[str | None, list[ProbeResult]] = defaultdict(list)
        for reply in hop.replies:
            by_responder[reply.responder].append(reply)
        answered = {k: v for k, v in by_responder.items() if k is not None}
        sent = len(hop.replies)
        if not answered:
            rows.append(RouteHop(hop=hop.hop, sent=sent, received=0, loss_pct=100.0))
            continue
        for responder, replies in answered.items():
            rtts = [r.rtt_us / 1000 for r in replies if r.rtt_us is not None]
            received = len(replies)
            rows.append(
                RouteHop(
                    hop=hop.hop,
                    address=responder,
                    sent=sent,
                    received=received,
                    loss_pct=round(100 * (sent - sum(len(v) for v in answered.values())) / sent, 3),
                    rtt_last_ms=_r(rtts[-1]) if rtts else None,
                    rtt_best_ms=_r(min(rtts)) if rtts else None,
                    rtt_avg_ms=_r(mean(rtts)),
                    rtt_worst_ms=_r(max(rtts)) if rtts else None,
                    rtt_stdev_ms=_r(pstdev(rtts)),
                )
            )
    return tuple(rows)


def _r(value: float | None) -> float | None:
    return None if value is None else round(value, 3)


async def trace(
    icmp: IcmpBackend,
    target_id: str,
    address: str,
    *,
    phase: Phase = Phase.END,
    max_hops: int = MAX_HOPS,
    rounds: int = PROBES_PER_HOP,
    gap_s: float = ROUND_GAP_S,
) -> RouteTrace:
    hops, reached = await probe_hops(icmp, address, max_hops=max_hops, rounds=rounds, gap_s=gap_s)
    return RouteTrace(
        target_id=target_id,
        address=address,
        phase=phase,
        tool="icmp",
        probes_per_hop=rounds,
        reached=reached,
        hops=summarize_hops(hops),
    )


# --- reading the first hops: the router, the ISP's edge, CGNAT and double NAT ---------------------

CGNAT = ipaddress.ip_network("100.64.0.0/10")
"""Shared address space of RFC 6598: an address here after the router means carrier-grade NAT."""


def address_class(address: str | None) -> str:
    """``none`` (no answer), ``cgnat``, ``private``, ``public`` or ``other``."""
    if address is None:
        return "none"
    ip = ipaddress.ip_address(address)
    if ip.version == 4 and ip in CGNAT:
        return "cgnat"
    if ip.is_private or ip.is_link_local:
        return "private"
    if ip.is_global:
        return "public"
    return "other"


@dataclass(frozen=True, slots=True)
class PathReading:
    """What the first hops say about the connection (docs/plano/11-expansao.md, 11.3)."""

    gateway: str | None
    isp_edge: str | None
    """First public hop after the router: the ISP's equipment closest to you."""
    isp_edge_hop: int | None
    cgnat: bool
    double_nat: str
    """``no``, ``possible`` (a private hop right after the router, maybe the ISP's own network) or
    ``likely`` (a home-router range with LAN-like latency: two routers in cascade)."""
    hop_classes: tuple[str, ...]


def read_path(hops: list[HopReplies]) -> PathReading:
    first_responders: list[tuple[int, str | None, float | None]] = []
    for hop in hops:
        answered = [r for r in hop.replies if r.responder]
        responder = answered[0].responder if answered else None
        rtts = sorted(r.rtt_us / 1000 for r in answered if r.rtt_us is not None)
        first_responders.append((hop.hop, responder, rtts[len(rtts) // 2] if rtts else None))
    classes = tuple(address_class(address) for _, address, _ in first_responders)
    gateway = first_responders[0][1] if first_responders else None
    if gateway is not None and address_class(gateway) == "public":
        gateway = None  # the first hop is already public: modem in bridge mode or a direct link
    edge = next(
        (
            (hop, address)
            for hop, address, _ in first_responders
            if address_class(address) == "public"
        ),
        (None, None),
    )
    before_edge = [
        (number, address, rtt)
        for number, address, rtt in first_responders[1:]
        if edge[0] is None or number < edge[0]
    ]
    cgnat = any(address_class(address) == "cgnat" for _, address, _ in before_edge)
    double_nat = "no"
    gateway_rtt = first_responders[0][2] if first_responders else None
    for number, address, rtt in before_edge:
        if number != 2 or address_class(address) != "private" or address is None:
            continue
        lan_like = rtt is not None and gateway_rtt is not None and rtt - gateway_rtt < 1.5
        home_range = ipaddress.ip_address(address) in ipaddress.ip_network("192.168.0.0/16") or (
            ipaddress.ip_address(address) in ipaddress.ip_network("172.16.0.0/12")
        )
        double_nat = "likely" if lan_like and home_range else "possible"
    return PathReading(
        gateway=gateway,
        isp_edge=edge[1],
        isp_edge_hop=edge[0],
        cgnat=cgnat,
        double_nat=double_nat,
        hop_classes=classes,
    )
