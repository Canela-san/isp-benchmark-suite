"""Which DNS answers faster on this connection, and whether the ISP's plays fair.

- **cached**: popular names, already in the server's memory: what happens most of the time.
- **uncached**: real sites few people open, which the server usually has to go and look up.
- **redirects**: asked for a domain that does not exist, an honest server says so. Some ISPs answer
  with the address of a page of ads.
"""

from __future__ import annotations

import asyncio
import secrets
import statistics
import time
from collections.abc import Awaitable, Callable, Sequence
from dataclasses import asdict, dataclass

import dns.asyncquery
import dns.exception
import dns.message
import dns.rcode
import dns.rdatatype

from ispbench.analysis.dns_advice import worth_changing
from ispbench.probes.names import LESS_VISITED, less_visited
from ispbench.probes.net import DNS_NAMES

PUBLIC = (("Cloudflare", "1.1.1.1"), ("Google", "8.8.8.8"), ("Quad9", "9.9.9.9"))
NEW_NAMES = 12
ROUNDS = 2
TIMEOUT_S = 2.0
MAX_LOST = 0.1
"""Of the known names: a server that misses those does not work."""


@dataclass(frozen=True, slots=True)
class Answer:
    ms: float | None
    rcode: int | None = None
    addresses: int = 0


Ask = Callable[[str, str, float], Awaitable[Answer]]


async def ask(server: str, name: str, timeout: float) -> Answer:
    query = dns.message.make_query(name, dns.rdatatype.A)
    start = time.perf_counter_ns()
    try:
        response = await dns.asyncquery.udp(query, server, timeout=timeout)
    except dns.exception.DNSException, OSError:
        return Answer(None)
    elapsed = (time.perf_counter_ns() - start) / 1e6
    found = sum(len(rrset) for rrset in response.answer if rrset.rdtype == dns.rdatatype.A)
    return Answer(round(elapsed, 2), int(response.rcode()), found)


@dataclass(frozen=True, slots=True)
class ServerResult:
    name: str
    address: str
    system: bool
    cached_ms: float | None
    uncached_ms: float | None
    lost: int
    asked: int
    redirects: bool | None
    """``None`` when it did not answer that question."""
    new_lost: int = 0
    """Part of ``lost``: the rarely visited sites it did not answer about in two seconds."""
    new_asked: int = 0

    @property
    def new_lost_pct(self) -> float | None:
        return 100 * self.new_lost / self.new_asked if self.new_asked else None

    @property
    def works(self) -> bool:
        known = self.asked - self.new_asked
        lost = self.lost - self.new_lost
        return self.cached_ms is not None and lost <= MAX_LOST * known

    def as_dict(self) -> dict[str, object]:
        return asdict(self)


async def check_server(
    name: str,
    address: str,
    *,
    system: bool,
    new_names: Sequence[str] = LESS_VISITED[:NEW_NAMES],
    asker: Ask = ask,
) -> ServerResult:
    """One question at a time, like a browser waiting for a page: parallel questions would measure
    the queue."""
    cached: list[float] = []
    uncached: list[float] = []
    lost = asked = new_lost = new_asked = 0
    for round_ in range(ROUNDS + 1):
        for host in DNS_NAMES:
            answer = await asker(address, host, TIMEOUT_S)
            asked += 1
            if answer.ms is None:
                lost += 1
            elif round_ > 0:  # the first round only fills the server's memory
                cached.append(answer.ms)
        if lost == asked:
            break  # nobody there: do not wait for thirty timeouts
    if cached:
        for host in new_names:
            answer = await asker(address, host, TIMEOUT_S)
            new_asked += 1
            if answer.ms is None:
                new_lost += 1
            else:
                uncached.append(answer.ms)
    fake = await asker(address, f"ispbench-{secrets.token_hex(8)}.com", TIMEOUT_S)
    redirects = None
    if fake.rcode is not None:
        redirects = fake.rcode == dns.rcode.NOERROR and fake.addresses > 0
    return ServerResult(
        name=name,
        address=address,
        system=system,
        cached_ms=round(statistics.median(cached), 1) if cached else None,
        uncached_ms=round(statistics.median(uncached), 1) if uncached else None,
        lost=lost + new_lost,
        asked=asked + new_asked,
        redirects=redirects,
        new_lost=new_lost,
        new_asked=new_asked,
    )


async def compare(
    in_use: str | None,
    *,
    asker: Ask = ask,
    on_result: Callable[[ServerResult], object] | None = None,
) -> list[ServerResult]:
    """The DNS in use and the public ones, all at once: each has its own queue.

    ``in_use`` is one server even when the system lists more. It asks the first and only goes on to
    the next when that one fails; and an ISP's servers share their memory, so asking all of them
    made three look instant, with the answers the first had just gone to look up."""
    known = {address: name for name, address in PUBLIC}
    servers = [(known.pop(in_use, "Do sistema"), in_use, True)] if in_use else []
    servers += [(name, address, False) for address, name in known.items()]
    drawn = less_visited(NEW_NAMES, len(servers))
    jobs = [
        check_server(name, address, system=system, new_names=names, asker=asker)
        for (name, address, system), names in zip(servers, drawn, strict=True)
    ]
    results = []
    for job in asyncio.as_completed(jobs):
        result = await job
        results.append(result)
        if on_result is not None:
            on_result(result)
    return sorted(results, key=lambda r: (r.cached_ms is None, r.cached_ms or 0.0))


def _score(r: ServerResult) -> float:
    """Mostly the time of known names, with the others weighing about as often as they happen. A
    question without an answer costs the whole wait, except the first: a stray lost packet would
    change the winner from one minute to the next."""
    missed = max(0, r.new_lost - 1) / r.new_asked if r.new_asked else 0.0
    found = r.uncached_ms if r.uncached_ms is not None else TIMEOUT_S * 1000
    return (r.cached_ms or 0.0) + (found * (1 - missed) + TIMEOUT_S * 1000 * missed) / 4


def _gap(mine: float | None, other: float | None) -> float | None:
    return None if mine is None or other is None else mine - other


def best_change(results: Sequence[ServerResult]) -> ServerResult | None:
    """The public server worth changing to, if any: one that a person would feel, on the names
    everybody uses or on the others."""
    current = next((r for r in results if r.system), None)
    others = [r for r in results if not r.system and r.works and not r.redirects]
    if current is None or not others:
        return None
    best = min(others, key=_score)
    if not current.works or current.redirects:
        return best
    better = worth_changing(
        _gap(current.cached_ms, best.cached_ms),
        _gap(current.uncached_ms, best.uncached_ms),
        _gap(current.new_lost_pct, best.new_lost_pct),
    )
    return best if better else None
