"""Which DNS answers faster on this connection, and whether the ISP's plays fair.

- **cached**: popular names, already in the server's memory: what happens most of the time.
- **uncached**: names nobody asked before, which the server has to go and look up.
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

from ispbench.probes.net import DNS_NAMES

PUBLIC = (("Cloudflare", "1.1.1.1"), ("Google", "8.8.8.8"), ("Quad9", "9.9.9.9"))
UNCACHED_ZONES = ("wikipedia.org", "globo.com", "uol.com.br", "github.com", "mozilla.org")
ROUNDS = 2
TIMEOUT_S = 2.0
NOTICEABLE_MS = 10.0
"""Under this, changing the DNS makes no difference a person can feel."""
NOTICEABLE_NEW_MS = 50.0
"""The same for names nobody asked lately, which a page may need a dozen of."""
MAX_LOST = 0.1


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

    def as_dict(self) -> dict[str, object]:
        return asdict(self)


async def check_server(name: str, address: str, *, system: bool, asker: Ask = ask) -> ServerResult:
    """One question at a time, like a browser waiting for a page: parallel questions would measure
    the queue."""
    cached: list[float] = []
    uncached: list[float] = []
    lost = asked = 0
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
        for zone in UNCACHED_ZONES:
            answer = await asker(address, f"ispbench-{secrets.token_hex(5)}.{zone}", TIMEOUT_S)
            asked += 1
            if answer.ms is None:
                lost += 1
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
        lost=lost,
        asked=asked,
        redirects=redirects,
    )


async def compare(
    system_servers: Sequence[str],
    *,
    asker: Ask = ask,
    on_result: Callable[[ServerResult], object] | None = None,
) -> list[ServerResult]:
    """The computer's own servers and the public ones, all at once: each has its own queue."""
    known = {address: name for name, address in PUBLIC}
    jobs = []
    for address in dict.fromkeys(system_servers):
        jobs.append(
            check_server(known.pop(address, "Do sistema"), address, system=True, asker=asker)
        )
    for address, name in known.items():
        jobs.append(check_server(name, address, system=False, asker=asker))
    results = []
    for job in asyncio.as_completed(jobs):
        result = await job
        results.append(result)
        if on_result is not None:
            on_result(result)
    return sorted(results, key=lambda r: (r.cached_ms is None, r.cached_ms or 0.0))


def _score(r: ServerResult) -> float:
    """Mostly the time of known names, with new ones weighing about as often as they happen."""
    return (r.cached_ms or 0.0) + (r.uncached_ms or 0.0) / 4


def best_change(results: Sequence[ServerResult]) -> ServerResult | None:
    """The public server worth changing to, if any: one that a person would feel, on the names
    everybody uses or on the ones being opened for the first time."""

    def healthy(r: ServerResult) -> bool:
        return r.cached_ms is not None and not r.redirects and r.lost <= MAX_LOST * r.asked

    mine = [r for r in results if r.system]
    others = [r for r in results if not r.system and healthy(r)]
    if not mine or not others:
        return None
    best = min(others, key=_score)
    working = [r for r in mine if healthy(r)]
    if not working:
        return best
    current = min(working, key=_score)
    known = (current.cached_ms or 0.0) - (best.cached_ms or 0.0)
    new = (current.uncached_ms or 0.0) - (best.uncached_ms or 0.0)
    if known >= NOTICEABLE_MS or (new >= NOTICEABLE_NEW_MS and known > -NOTICEABLE_MS):
        return best
    return None
