"""A simulated network: a whole run without internet (docs/plano/08-engenharia.md, 8.3).

Latency, jitter, loss, outages, bufferbloat, Wi-Fi and speed are configurable, and the random
draws come from a fixed seed, so the same configuration gives the same numbers. The integration
tests use it; so can screenshots and demos (``ispbench run --simulate``).

Addresses are made up and never leave the process: no packet is sent.
"""

from __future__ import annotations

import asyncio
import hashlib
import random
import time
from collections import defaultdict
from collections.abc import Callable
from dataclasses import dataclass, field

from ispbench.domain import Computer, Direction, Medium, ThroughputKind, WifiStandard
from ispbench.domain.clock import utc_now
from ispbench.egress import Link, current
from ispbench.netinfo import Adapter, Around, Heard, NetContext, WifiInfo
from ispbench.netinfo.hardware import CpuTime, Moment, digest
from ispbench.netinfo.radio import Radio
from ispbench.netinfo.router import Router
from ispbench.probes import TIMED_OUT, ProbeResult, ReplyKind
from ispbench.probes.names import LESS_VISITED
from ispbench.runner.toolkit import Toolkit
from ispbench.targets import DEFAULT_SERVICES, Catalog, builtin_catalog
from ispbench.throughput import ByteCounter, ProviderUnavailableError, ServerInfo

GATEWAY = "192.168.0.1"
ISP_EDGE = "200.200.0.1"
TARGET_HOPS = 6


@dataclass(frozen=True, slots=True)
class SimLink:
    base_ms: float
    jitter_ms: float = 1.0
    loss: float = 0.0
    icmp: bool = True
    tcp: bool = True


@dataclass(slots=True)
class SimConfig:
    seed: int = 1
    gateway: SimLink = field(default_factory=lambda: SimLink(2.0, 0.4))
    isp_edge: SimLink = field(default_factory=lambda: SimLink(8.0, 1.0))
    default: SimLink = field(default_factory=lambda: SimLink(18.0, 2.0))
    links: dict[str, SimLink] = field(default_factory=dict)
    """Per address (literal IPs of the catalog, or the made-up ones of ``address_of``)."""
    bufferbloat_ms: float = 40.0
    download_mbps: float = 300.0
    upload_mbps: float = 30.0
    background_mbps: float = 0.0
    background_until_s: float | None = None
    """When the other traffic stops, after the network was made; ``None`` for never."""
    metered: bool = False
    on_battery: bool = False
    outages: tuple[tuple[float, float], ...] = ()
    """``(start_s, end_s)`` after the first probe, when nothing past the router answers."""
    medium: Medium = Medium.WIFI
    wifi: WifiInfo | None = field(
        default_factory=lambda: WifiInfo(
            standard=WifiStandard.WIFI6E,
            freq_mhz=6135,
            channel=37,
            width_mhz=160,
            rssi_dbm=-54.0,
            tx_mbps=1729.0,
            rx_mbps=1441.0,
            streams=2,
            ssid="Rede simulada",
            bssid="02:00:00:00:00:01",
        )
    )
    ipv6: bool = True
    speed_available: bool = True
    icmp_available: bool = True
    online: bool = True
    """``False``: the computer is on no network at all."""
    isp_down: bool = False
    """On the router, with nothing past it: no names, no answers, no speed test."""
    dns_ms: dict[str, float] = field(default_factory=lambda: {GATEWAY: 14.0, "1.1.1.1": 6.0})
    dns_new_ms: dict[str, float] = field(default_factory=lambda: {GATEWAY: 38.0, "1.1.1.1": 24.0})
    """For the sites few people open."""
    dns_new_loss: dict[str, float] = field(default_factory=dict)
    cgnat: bool = False
    nat: str = "cone"
    adapter: Adapter = field(
        default_factory=lambda: Adapter(
            key="pci:8086:51f0", maker="Intel", model="Wi-Fi 6E AX211", bus="pci",
            driver="iwlwifi", firmware="89.0", mtu=1500,
        )
    )  # fmt: skip
    computer: str = "Notebook Simulado 14"
    """The model; another one is another computer."""
    router: Router | None = field(default_factory=lambda: Router("Simulada", "AX3000"))
    router_mac: str = "02:00:00:00:00:02"
    dns_servers: tuple[str, ...] = (GATEWAY,)
    around: Around | None = field(default_factory=lambda: Around(9, 1, 3, -71.0))
    cpu_pct: float = 12.0
    noise_dbm: float = -95.0
    busy_pct: float = 18.0
    """How much of the time the neighbours take the channel."""
    retry_pct: float = 3.0
    cuts: tuple[tuple[int, int, bool], ...] = ()
    """Micro-cuts: from which packet, how many, and whether the router is silent too."""
    link_mbps: float = 1000.0
    """Negotiated speed of the cable, when the medium is Ethernet."""
    interface: str = "sim0"
    also: tuple[SimConfig, ...] = ()
    """Other connections on at the same time, each one with its own ``interface``."""


def _weak_wifi() -> SimConfig:
    shaky = SimLink(16.0, 14.0, loss=0.04)
    return SimConfig(
        gateway=shaky,
        isp_edge=SimLink(24.0, 14.0, loss=0.04),
        default=SimLink(34.0, 14.0, loss=0.04),
        download_mbps=38.0,
        upload_mbps=9.0,
        noise_dbm=-88.0,
        busy_pct=61.0,
        retry_pct=17.0,
        cuts=((60, 6, True), (150, 9, True), (330, 4, True)),
        wifi=WifiInfo(
            standard=WifiStandard.WIFI5,
            freq_mhz=2437,
            channel=6,
            width_mhz=20,
            rssi_dbm=-80.0,
            tx_mbps=58.0,
            rx_mbps=52.0,
            ssid="Rede simulada",
            bssid="02:00:00:00:00:01",
        ),
    )


def _cable_and_wifi() -> SimConfig:
    """A notebook with the cable plugged in and the Wi-Fi on."""
    card = Adapter(
        key="pci:10ec:8168", maker="Realtek", model="RTL8111 Gigabit Ethernet", bus="pci",
        driver="r8169", mtu=1500, duplex="full",
    )  # fmt: skip
    wifi = SimConfig(
        interface="sim1",
        gateway=SimLink(3.5, 1.6),
        isp_edge=SimLink(10.0, 2.0),
        default=SimLink(20.0, 3.0, loss=0.002),
        bufferbloat_ms=26.0,
        download_mbps=312.0,
        upload_mbps=46.0,
        wifi=WifiInfo(
            standard=WifiStandard.WIFI6,
            freq_mhz=5180,
            channel=36,
            width_mhz=80,
            rssi_dbm=-58.0,
            tx_mbps=864.0,
            rx_mbps=816.0,
            streams=2,
            ssid="Rede simulada",
            bssid="02:00:00:00:00:01",
        ),
    )
    return SimConfig(
        medium=Medium.ETHERNET,
        gateway=SimLink(0.5, 0.1),
        isp_edge=SimLink(7.0, 0.8),
        default=SimLink(16.0, 1.2),
        bufferbloat_ms=8.0,
        download_mbps=498.0,
        upload_mbps=49.0,
        adapter=card,
        also=(wifi,),
    )


PRESETS: dict[str, Callable[[], SimConfig]] = {
    "good": lambda: SimConfig(bufferbloat_ms=3.0, download_mbps=480.0, upload_mbps=48.0),
    "weak-wifi": _weak_wifi,
    "isp": lambda: SimConfig(
        isp_edge=SimLink(42.0, 16.0, loss=0.03),
        default=SimLink(58.0, 16.0, loss=0.03),
        download_mbps=120.0,
        cuts=((90, 5, False), (200, 14, False)),
    ),
    "dns": lambda: SimConfig(
        bufferbloat_ms=3.0,
        dns_ms={GATEWAY: 260.0, "1.1.1.1": 8.0},
        dns_new_ms={GATEWAY: 410.0, "1.1.1.1": 26.0},
    ),
    "dns-new": lambda: SimConfig(
        bufferbloat_ms=3.0,
        download_mbps=480.0,
        upload_mbps=48.0,
        dns_ms={GATEWAY: 4.0, "1.1.1.1": 11.0},
        dns_new_ms={GATEWAY: 190.0, "1.1.1.1": 14.0},
        dns_new_loss={GATEWAY: 0.35},
    ),
    "bufferbloat": lambda: SimConfig(bufferbloat_ms=190.0),
    "background": lambda: SimConfig(bufferbloat_ms=3.0, background_mbps=60.0),
    "phone": lambda: SimConfig(
        bufferbloat_ms=60.0, download_mbps=42.0, upload_mbps=12.0, metered=True, on_battery=True
    ),
    "slow-cable": lambda: SimConfig(
        medium=Medium.ETHERNET, link_mbps=100.0, download_mbps=94.0, bufferbloat_ms=3.0
    ),
    "cable-and-wifi": _cable_and_wifi,
    "offline": lambda: SimConfig(online=False),
    "isp-down": lambda: SimConfig(isp_down=True),
}
"""Ready-made networks for demos and for the tests of the guided diagnosis."""


def address_of(host: str, version: int = 4) -> str:
    """The made-up address of a host name."""
    digest = hashlib.sha256(host.encode()).digest()
    if version == 6:
        return f"2001:db8::{digest[0]:x}{digest[1]:02x}"
    return f"203.0.113.{digest[0] % 250 + 1}"


def simulated_air() -> list[Heard]:
    """A home with neighbors on both sides: the 2.4 GHz is full, and the 5 GHz shares the usual
    first channels with a loud one."""
    near = ((2412, -58), (2412, -71), (2437, -49), (2437, -66), (2437, -74), (2437, -80),
            (2442, -83), (2462, -86), (5180, -61), (5180, -78), (5200, -72), (5260, -88),
            (5745, -84))  # fmt: skip
    return [
        Heard(2437, -46, mine=True),
        Heard(5180, -52, mine=True, connected=True),
        *(Heard(freq, float(signal)) for freq, signal in near),
    ]


class SimNetwork:
    name = "simulated"
    """Also the ICMP backend of the simulation."""

    def __init__(self, config: SimConfig | None = None) -> None:
        self._config = config or SimConfig()
        self._t0: float | None = None
        self._loading = 0
        self._looks = 0
        self._phase = ""
        self._sent: dict[str, int] = defaultdict(int)
        self._counts: dict[tuple[str, str], int] = defaultdict(int)
        self._bytes = 0
        self._born = self._bytes_t = time.perf_counter()

    @property
    def config(self) -> SimConfig:
        """Of the connection in use: the chosen one, or the first."""
        link = current()
        for config in self._config.also:
            if link is not None and config.interface == link.interface:
                return config
        return self._config

    def links(self) -> list[Link]:
        return [
            Link(c.interface, c.medium, index, simulated=True)
            for index, c in enumerate((self._config, *self._config.also), start=1)
            if c.online
        ]

    # --- time and randomness --------------------------------------------------------------------

    def _now(self) -> float:
        if self._t0 is None:
            self._t0 = time.perf_counter()
        return time.perf_counter() - self._t0

    def _rng(self, kind: str, address: str) -> random.Random:
        key = (kind, address)
        self._counts[key] += 1
        seed = f"{self.config.seed}|{kind}|{address}|{self._counts[key]}"
        return random.Random(hashlib.sha256(seed.encode()).digest())  # noqa: S311 - simulation

    def _in_outage(self) -> bool:
        if self.config.isp_down:
            return True
        now = self._now()
        return any(start <= now < end for start, end in self.config.outages)

    def _link(self, address: str) -> SimLink:
        if address == GATEWAY:
            return self.config.gateway
        if address == ISP_EDGE:
            return self.config.isp_edge
        return self.config.links.get(address, self.config.default)

    def _reply(self, kind: str, address: str, *, extra_ms: float = 0.0) -> ProbeResult:
        config = self.config
        rng = self._rng(kind, address)
        link = self._link(address)
        local = address == GATEWAY
        if not config.online or (not local and self._in_outage()):
            return TIMED_OUT
        if (kind == "icmp" and not link.icmp) or (kind == "tcp" and not link.tcp):
            return TIMED_OUT
        if rng.random() < link.loss:
            return TIMED_OUT
        rtt = link.base_ms + abs(rng.gauss(0, link.jitter_ms)) + extra_ms
        if self._loading:
            rtt += config.bufferbloat_ms * (0.1 if local else 1.0)
        return ProbeResult(ReplyKind.REPLY, round(rtt * 1000), responder=address)

    def on_phase(self, name: str) -> None:
        self._phase = name
        self._sent.clear()

    def _cut(self, address: str) -> bool:
        number = self._sent[address]
        self._sent[address] += 1
        return any(
            first <= number < first + count and (home or address != GATEWAY)
            for first, count, home in self.config.cuts
        )

    # --- probes ---------------------------------------------------------------------------------

    async def echo(
        self, address: str, *, timeout: float = 2.0, ttl: int | None = None
    ) -> ProbeResult:
        await asyncio.sleep(0)
        if self._phase == "micro" and self._cut(address):
            return TIMED_OUT
        distance = 1 if address == GATEWAY else 3 if address == ISP_EDGE else TARGET_HOPS
        if ttl is not None and ttl < distance:
            if not self.config.online:
                return TIMED_OUT
            if ttl == 1:
                hop = GATEWAY
            elif ttl == 2:
                if not self.config.cgnat:
                    return TIMED_OUT  # a silent hop, like most access equipment
                hop = "100.64.0.1"
            elif ttl == 3:
                hop = ISP_EDGE
            else:
                hop = f"200.200.{ttl}.1"
            result = self._reply("icmp-hop", hop)
            if not result.answered:
                return result
            return ProbeResult(ReplyKind.TTL_EXCEEDED, result.rtt_us, responder=hop)
        return self._reply("icmp", address)

    async def tcp(self, address: str, port: int, timeout: float) -> ProbeResult:
        await asyncio.sleep(0)
        return self._reply("tcp", address, extra_ms=0.3)

    async def dns(self, server: str, name: str, timeout: float) -> ProbeResult:
        await asyncio.sleep(0)
        new = name in LESS_VISITED
        base = (self.config.dns_new_ms if new else self.config.dns_ms).get(server)
        if base is None:
            return TIMED_OUT
        if not self.config.online or self.config.isp_down:
            return TIMED_OUT
        rng = self._rng("dns-new" if new else "dns", server)
        if new and rng.random() < self.config.dns_new_loss.get(server, 0.0):
            return TIMED_OUT
        return ProbeResult(
            ReplyKind.REPLY, round((base + abs(rng.gauss(0, 1.5))) * 1000), responder=server
        )

    async def https(self, host: str, address: str, path: str, timeout: float) -> ProbeResult:
        await asyncio.sleep(0)
        result = self._reply("https", address)
        if not result.answered or result.rtt_us is None:
            return result
        return ProbeResult(ReplyKind.REPLY, result.rtt_us * 3 + 25_000, responder=address)

    async def resolve(self, host: str, version: int) -> list[str]:
        await asyncio.sleep(0)
        if not self.config.online:
            return []
        try:
            import ipaddress

            literal = ipaddress.ip_address(host)
        except ValueError:
            if self.config.isp_down or (version == 6 and not self.config.ipv6):
                return []
            return [address_of(host, version)]
        return [str(literal)] if literal.version == version else []

    # --- context and counters -------------------------------------------------------------------

    def context(self) -> NetContext:
        config = self.config
        if not config.online:
            return NetContext(os="Simulado", problems=("no_default_route",))
        return NetContext(
            os="Simulado",
            interface=config.interface,
            iface_kind=config.medium,
            link_mbps=config.link_mbps if config.medium is Medium.ETHERNET else None,
            gateway_v4=GATEWAY,
            gateway_v6="fe80::1" if config.ipv6 else None,
            wifi=config.wifi if config.medium is Medium.WIFI else None,
            adapter=config.adapter,
            dns_servers=config.dns_servers,
            on_battery=config.on_battery,
        )

    def computer(self) -> tuple[Computer, Moment]:
        now = utc_now()
        return (
            Computer(
                id=digest(self.config.computer), maker="Exemplo", model=self.config.computer,
                form="laptop", cpu="Intel Core Ultra 7 155H", cores=16, memory_gb=16,
                system="Sistema Simulado 1", created_at=now, updated_at=now,
            ),
            Moment(system="Sistema Simulado 1", power="balanced", battery_pct=88,
                   memory_used_pct=41),
        )  # fmt: skip

    def cpu_time(self) -> CpuTime:
        now = time.perf_counter()
        return CpuTime(now * self.config.cpu_pct / 100, now, now * 0.05, now)

    def radio(self, _: NetContext) -> Radio | None:
        config, wifi = self.config, self.config.wifi
        if config.medium is not Medium.WIFI or wifi is None or wifi.rssi_dbm is None:
            return None
        self._looks += 1
        rng = self._rng("signal", "wifi")
        slower = 0.8 if self._loading else 1.0  # a busy radio settles for less
        return Radio(
            signal_dbm=wifi.rssi_dbm + rng.randint(-2, 2),
            rx_mbps=None if wifi.rx_mbps is None else wifi.rx_mbps * slower,
            tx_mbps=None if wifi.tx_mbps is None else wifi.tx_mbps * slower,
            tx_packets=5000 + self._looks * 1000,
            tx_retries=200
            + round(self._looks * 1000 * config.retry_pct / (100 - config.retry_pct)),
            noise_dbm=config.noise_dbm,
            active_ms=self._looks * 1000,
            busy_ms=round(self._looks * 10 * config.busy_pct),
        )

    def interface_bytes(self, interface: str | None) -> int | None:
        if interface is None:
            return None
        now = time.perf_counter()
        until = self.config.background_until_s
        busy_until = now if until is None else min(now, self._born + until)
        busy_s = max(0.0, busy_until - self._bytes_t)
        self._bytes += round(self.config.background_mbps * 1e6 / 8 * busy_s)
        self._bytes_t = now
        return self._bytes

    def add_bytes(self, count: int) -> None:
        self._bytes += count

    def toolkit(self, catalog: Catalog | None = None) -> Toolkit:
        return Toolkit(
            icmp=self if self.config.icmp_available else None,
            icmp_problem=None if self.config.icmp_available else "simulado: ping bloqueado",
            tcp=self.tcp,
            dns=self.dns,
            https=self.https,
            resolve=self.resolve,
            context=self.context,
            interface_bytes=self.interface_bytes,
            speed=SimSpeed(self),
            catalog=catalog or builtin_catalog(),
            nat=self.nat,
            computer=self.computer,
            router=lambda _: self.config.router,
            router_mac=lambda address: self.config.router_mac if address else None,
            around=lambda _: self.config.around,
            cpu_time=self.cpu_time,
            interface_errors=lambda _: 0,
            radio=self.radio,
            services=DEFAULT_SERVICES,
            on_phase=self.on_phase,
            metered=lambda _: self.config.metered,
            links=self.links,
        )

    async def nat(self) -> str:
        await asyncio.sleep(0)
        return self.config.nat if self.config.online else "blocked"


class SimSpeed:
    name = "simulated"
    kind = ThroughputKind.INTERNET
    max_streams: int | None = None
    prepared_for_s: float | None = None

    def __init__(self, network: SimNetwork) -> None:
        self.network = network

    async def prepare(self) -> ServerInfo:
        await asyncio.sleep(0)
        config = self.network.config
        if not config.speed_available or not config.online or config.isp_down:
            raise ProviderUnavailableError("simulado: provedor fora do ar")
        return ServerInfo(
            server_id="SIM",
            server_name="Servidor simulado",
            server_location="SIM",
            isp_asn=64500,
            isp_name="Operadora Simulada",
            raw={"colo": "SIM"},
        )

    async def transfer(
        self, direction: Direction, counter: ByteCounter, stop: asyncio.Event, streams: int
    ) -> None:
        config = self.network.config
        rate = config.download_mbps if direction is Direction.DOWNLOAD else config.upload_mbps
        self.network._loading += 1
        try:
            last = time.perf_counter()
            while not stop.is_set():
                await asyncio.sleep(0.002)
                now = time.perf_counter()
                if self.network._in_outage():
                    last = now
                    continue
                count = round(rate * 1e6 / 8 * (now - last))
                counter.add(count)
                self.network.add_bytes(count)
                last = now
        finally:
            self.network._loading -= 1
