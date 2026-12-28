"""Everything a run touches in the outside world, in one place.

The runner only talks to a ``Toolkit``. ``system_toolkit()`` builds the real one; the simulated
network (``ispbench.simnet``) builds another, so a whole run is tested without internet.
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from dataclasses import dataclass

from ispbench.domain import Computer
from ispbench.egress import Link
from ispbench.netinfo import Around, NetContext
from ispbench.netinfo.hardware import CpuTime, Moment
from ispbench.netinfo.radio import Radio
from ispbench.netinfo.router import Router
from ispbench.probes import IcmpBackend, IcmpUnavailableError, ProbeResult, system_icmp
from ispbench.targets import PUBLIC_DNS, Catalog, Service, builtin_catalog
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
    computer: Callable[[], tuple[Computer, Moment]] | None = None
    router: Callable[[str], Router | None] | None = None
    """``(gateway address)``: which router it is, if it says."""
    router_mac: Callable[[str | None], str | None] | None = None
    around: Callable[[NetContext], Around | None] | None = None
    """How crowded the Wi-Fi is. It scans, so it is only asked when nothing is being measured."""
    cpu_time: Callable[[], CpuTime] | None = None
    interface_errors: Callable[[str | None], int | None] | None = None
    radio: Callable[[NetContext], Radio | None] | None = None
    """What the Wi-Fi card says of its work now: cheap enough to ask while measuring."""
    services: tuple[Service, ...] = ()
    """Whose connection time to measure."""
    on_phase: Callable[[str], None] | None = None
    """Told of each phase as it starts: the simulation has troubles that belong to one of them."""
    metered: Callable[[NetContext], bool | None] | None = None
    """Whether the system says this connection is limited, like the one of a phone."""
    links: Callable[[], list[Link]] = list
    """The connections this computer could use now, the preferred one first."""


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


def system_toolkit(*, provider: str = "cloudflare", services: tuple[Service, ...] = ()) -> Toolkit:
    from ispbench import netinfo
    from ispbench.netinfo import hardware
    from ispbench.netinfo.router import find_router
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
        computer=hardware.read_computer,
        router=find_router,
        router_mac=netinfo.neighbor_mac,
        around=netinfo.look_around,
        cpu_time=hardware.cpu_time,
        interface_errors=hardware.interface_errors,
        radio=netinfo.radio,
        services=services,
        metered=netinfo.metered,
        links=netinfo.links,
    )
