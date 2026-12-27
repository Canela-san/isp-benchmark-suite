"""Everything a run touches in the outside world, in one place.

The runner only talks to a ``Toolkit``. ``system_toolkit()`` builds the real one; the simulated
network (``ispbench.simnet``) builds another, so a whole run is tested without internet.
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from dataclasses import dataclass

from ispbench.netinfo import NetContext
from ispbench.probes import IcmpBackend, IcmpUnavailableError, ProbeResult, system_icmp
from ispbench.targets import PUBLIC_DNS, Catalog, builtin_catalog
from ispbench.throughput import ThroughputProvider

TcpProbe = Callable[[str, int, float], Awaitable[ProbeResult]]
"""``(address, port, timeout)``."""
DnsProbe = Callable[[str, str, float], Awaitable[ProbeResult]]
"""``(server, name, timeout)``."""
HttpsProbe = Callable[[str, str, str, float], Awaitable[ProbeResult]]
"""``(host, address, path, timeout)``."""
Resolver = Callable[[str, int], Awaitable[list[str]]]
"""``(host, ip_version)``."""
NatCheck = Callable[[], Awaitable[str]]
"""The NAT type seen by STUN servers: open, cone, symmetric, blocked or unknown."""


@dataclass(slots=True)
class Toolkit:
    icmp: IcmpBackend | None
    icmp_problem: str | None
    tcp: TcpProbe
    dns: DnsProbe
    https: HttpsProbe
    resolve: Resolver
    context: Callable[[], NetContext]
    interface_bytes: Callable[[str | None], int | None]
    speed: ThroughputProvider | None
    catalog: Catalog
    nat: NatCheck | None = None
    resolve_public: Resolver | None = None
    """The same question to a public DNS, for when the system's leaves it without an answer."""


def speed_provider(name: str) -> ThroughputProvider | None:
    if name == "none":
        return None
    if name == "cloudflare":
        from ispbench.throughput.cloudflare import CloudflareSpeed

        return CloudflareSpeed()
    if name == "ndt7":
        from ispbench.throughput.ndt7 import Ndt7Speed

        return Ndt7Speed()
    raise ValueError(f"provedor desconhecido: {name}")


def system_toolkit(*, provider: str = "cloudflare") -> Toolkit:
    from ispbench import netinfo
    from ispbench.probes import net

    try:
        icmp: IcmpBackend | None = system_icmp()
        problem = None
    except IcmpUnavailableError as exc:
        icmp, problem = None, str(exc)

    async def tcp(address: str, port: int, timeout: float) -> ProbeResult:
        return await net.tcp_connect(address, port, timeout=timeout)

    async def dns(server: str, name: str, timeout: float) -> ProbeResult:
        return await net.dns_query(server, name, timeout=timeout)

    async def https(host: str, address: str, path: str, timeout: float) -> ProbeResult:
        return await net.https_first_byte(host, address, path, timeout=timeout)

    async def resolve(host: str, version: int) -> list[str]:
        return await net.resolve(host, version=version)

    async def resolve_public(host: str, version: int) -> list[str]:
        return await net.resolve_at(PUBLIC_DNS, host, version=version)

    async def nat() -> str:
        from ispbench.probes.stun import nat_type

        return str(await nat_type())

    return Toolkit(
        icmp=icmp,
        icmp_problem=problem,
        tcp=tcp,
        dns=dns,
        https=https,
        resolve=resolve,
        context=netinfo.collect,
        interface_bytes=netinfo.interface_bytes,
        speed=speed_provider(provider),
        catalog=builtin_catalog(),
        nat=nat,
        resolve_public=resolve_public,
    )
