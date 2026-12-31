"""One run, from preparation to the saved bundle (docs/plano/03-metodologia.md, 3.2).

Phases, in order: preparation (context, router, ISP edge, addresses), idle latency, download and
upload with latency under load, DNS and web, route, micro-cuts, services, and closing (context
again, background traffic, flags). A new phase goes after the others, so it does not move their
numbers. Every probe is kept. Nothing that failed becomes a zero: a lost probe is ``None``,
a failed speed test is a failed test with its reason.
"""

from __future__ import annotations

import asyncio
import contextlib
import itertools
import statistics
import time
from collections.abc import Awaitable, Callable, Coroutine, Iterator
from dataclasses import asdict, dataclass, field
from typing import Any

from ispbench import METHOD_VERSION, __version__
from ispbench.analysis.microcuts import RATE, Cut, find_cuts
from ispbench.analysis.stats import summarize_rtts
from ispbench.domain import (
    Computer,
    Direction,
    EventKind,
    LatencySeries,
    Phase,
    ProbeKind,
    ResultStatus,
    RouteTrace,
    Run,
    RunBundle,
    RunEvent,
    RunPrivate,
    RunStatus,
    Scenario,
    ThroughputKind,
    ThroughputTest,
    Trigger,
    flags,
    new_id,
)
from ispbench.domain.clock import utc_now
from ispbench.i18n import tr
from ispbench.localtz import local_zone_name
from ispbench.netinfo import Around, NetContext
from ispbench.netinfo.hardware import CpuTime, Moment
from ispbench.netinfo.radio import Radio
from ispbench.netinfo.radio import summary as radio_summary
from ispbench.netinfo.router import Router
from ispbench.probes import ProbeResult, ReplyKind
from ispbench.probes.names import less_visited
from ispbench.probes.net import next_dns_name
from ispbench.probes.route import PathReading, probe_hops, read_path, summarize_hops
from ispbench.runner.profiles import ProfileSpec
from ispbench.runner.toolkit import Toolkit
from ispbench.targets import (
    DNS_PUBLIC,
    DNS_PUBLIC_NEW,
    DNS_SYSTEM,
    DNS_SYSTEM_NEW,
    GATEWAY,
    ISP_EDGE,
    PUBLIC_DNS,
    Category,
    Target,
    dns_owner,
)
from ispbench.throughput import ProviderUnavailableError, ServerInfo, speed_test

EventSink = Callable[[dict[str, Any]], None]

PATH_PROBE_ADDRESS = "1.1.1.1"
ROUTE_TARGETS = ("cloudflare", "google", "aws-sa")
LOAD_TARGET = "cloudflare"
SECOND_TARGET = "google"
"""Another company's server: a micro-cut only counts when both were silent."""
SHOWN_EACH = 8
"""Of the many packets of that phase, how often one goes to who is watching."""
GATEWAY_TCP_PORTS = (80, 443, 53)
BACKGROUND_SHARE = 0.10
BACKGROUND_IDLE_MBPS = 5.0
COURTESY_MBPS = 2.0
"""A video call takes 2 to 4 Mbps; what a computer does by itself, much less."""
CPU_LIMIT_PCT = 90.0
OWN_CORE_LIMIT_PCT = 95.0
"""One core is all this program can use: past this, it is the program that cannot go faster."""
PROTOCOL_OVERHEAD = 1.06
"""Headers and acknowledgements on top of the payload a speed test counts."""


@dataclass(frozen=True, slots=True)
class SeriesPlan:
    target_id: str
    address: str
    probe: ProbeKind
    ip_version: int = 4
    port: int | None = None
    host: str | None = None
    path: str = "/"
    flags: tuple[str, ...] = ()
    reference: bool = False
    keep_address: bool = True
    """``False`` where it could tell the region: a service answers from a server nearby."""


@dataclass(slots=True)
class _Series:
    plan: SeriesPlan
    phase: Phase
    samples: list[tuple[int, int | None]] = field(default_factory=list)

    def summary(self) -> LatencySeries:
        # By send time only: two probes can share a millisecond (Windows has a coarse clock), and
        # a lost one has no time to compare.
        ordered = sorted(self.samples, key=lambda sample: sample[0])
        stats = summarize_rtts([rtt for _, rtt in ordered])
        plan = self.plan
        return LatencySeries(
            target_id=plan.target_id,
            address=plan.address or None if plan.keep_address else None,
            probe=plan.probe,
            ip_version=plan.ip_version,
            phase=self.phase,
            sent=stats.sent,
            received=stats.received,
            loss_pct=stats.loss_pct,
            rtt_min_ms=stats.min_ms,
            rtt_p50_ms=stats.p50_ms,
            rtt_p95_ms=stats.p95_ms,
            rtt_p99_ms=stats.p99_ms,
            rtt_max_ms=stats.max_ms,
            rtt_mean_ms=stats.mean_ms,
            rtt_stdev_ms=stats.stdev_ms,
            jitter_ms=stats.jitter_ms,
            max_loss_burst=stats.max_loss_burst,
            flags=plan.flags,
            samples=tuple(ordered),
        )


class Runner:
    def __init__(
        self,
        toolkit: Toolkit,
        spec: ProfileSpec,
        scenario: Scenario,
        *,
        trigger: Trigger = Trigger.MANUAL,
        title: str | None = None,
        notes: str = "",
        campaign_id: str | None = None,
        room: str | None = None,
        spot: tuple[float, float] | None = None,
        floor: str | None = None,
        no_speed: str | None = None,
        local_tz: str | None = None,
        sink: EventSink | None = None,
    ) -> None:
        self.kit = toolkit
        self.spec = spec
        self.scenario = scenario
        self.trigger = trigger
        self.title = title
        self.notes = notes
        self.campaign_id = campaign_id
        self.room = room
        self.spot = spot
        self.floor = floor
        self.local_tz = local_tz or local_zone_name()
        self.sink = sink
        self.run_id = new_id()
        self._t0 = 0
        self._started_at = ""
        self._ctx_start: NetContext | None = None
        self._path: PathReading | None = None
        self._series: list[_Series] = []
        self._tests: list[ThroughputTest] = []
        self._routes: list[RouteTrace] = []
        self._events: list[RunEvent] = []
        self._flags: set[str] = set()
        self._server: ServerInfo | None = None
        self._server_at = 0.0
        self._idle_plans: list[SeriesPlan] = []
        self._load_plans: list[SeriesPlan] = []
        self._micro_plans: list[SeriesPlan] = []
        self._dns_plans: list[SeriesPlan] = []
        self._new_name_plans: list[SeriesPlan] = []
        self._new_names: dict[str, Iterator[str]] = {}
        self._web_plans: list[SeriesPlan] = []
        self._route_addresses: list[tuple[str, str]] = []
        self._context: dict[str, Any] = {"no_speed": {"reason": no_speed}} if no_speed else {}
        self._background_idle: float | None = None
        self._background_load: list[float] = []
        self._computer: Computer | None = None
        self._moment: Moment | None = None
        self._router: Router | None = None
        self._router_task: asyncio.Task[None] | None = None
        self._around: Around | None = None
        self._signal: list[float] = []
        self._radio: list[tuple[str, Radio]] = []
        self._now = "prepare"
        """The phase going on."""
        self._cpu_idle: tuple[float, float] | None = None
        self._cpu_load: list[tuple[float, float]] = []
        self._errors_at_start: int | None = None
        self._tasks: set[asyncio.Task[Any]] = set()

    # --- events ---------------------------------------------------------------------------------

    def _t_ms(self) -> int:
        return (time.perf_counter_ns() - self._t0) // 1_000_000

    def _emit(self, event: str, **fields: Any) -> None:
        if self.sink is not None:
            self.sink({"event": event, "t_ms": self._t_ms(), **fields})

    def _warn(self, code: str, message: str, *, failed_phase: str | None = None) -> None:
        kind = EventKind.PHASE_FAILED if failed_phase else EventKind.WARNING
        detail: dict[str, Any] = {"code": code, "message": message}
        if failed_phase:
            detail["phase"] = failed_phase
        self._events.append(RunEvent(t_ms=self._t_ms(), kind=kind, detail=detail))
        self._emit("warning", code=code, message=message)

    # --- probes ---------------------------------------------------------------------------------

    async def _probe(self, plan: SeriesPlan) -> ProbeResult:
        timeout = self.spec.timeout_s
        try:
            match plan.probe:
                case ProbeKind.ICMP:
                    if self.kit.icmp is None:
                        return ProbeResult(ReplyKind.ERROR, error="icmp")
                    return await self.kit.icmp.echo(plan.address, timeout=timeout)
                case ProbeKind.TCP:
                    return await self.kit.tcp(plan.address, plan.port or 443, timeout)
                case ProbeKind.DNS:
                    names = self._new_names.get(plan.target_id)
                    name = next_dns_name() if names is None else next(names)
                    return await self.kit.dns(plan.address, name, timeout)
                case ProbeKind.HTTPS:
                    host = plan.host or plan.address
                    return await self.kit.https(host, plan.address, plan.path, timeout * 2)
                case ProbeKind.ECHO:
                    return ProbeResult(
                        ReplyKind.ERROR, error=tr("sem parceiro")
                    )  # see ispbench.lan
        except Exception as exc:
            return ProbeResult(ReplyKind.ERROR, error=f"{type(exc).__name__}: {exc}")

    async def _probe_series(
        self,
        series: _Series,
        *,
        interval_s: float,
        offset_s: float = 0.0,
        duration_s: float | None = None,
        count: int | None = None,
        stop: asyncio.Event | None = None,
    ) -> None:
        """Send probes on a fixed schedule. A slow probe never delays the next one: each is its
        own task, and the results are put back in the order they were sent."""
        start = time.perf_counter_ns()
        pending: list[asyncio.Task[None]] = []
        index = 0

        async def one(t_ms: int) -> None:
            result = await self._probe(series.plan)
            rtt = result.rtt_us if result.answered else None
            series.samples.append((t_ms, rtt))
            if series.phase is not Phase.MICRO or len(series.samples) % SHOWN_EACH == 1:
                self._emit(
                    "latency",
                    target=series.plan.target_id,
                    probe=str(series.plan.probe),
                    ip_version=series.plan.ip_version,
                    phase=str(series.phase),
                    rtt_ms=None if rtt is None else rtt / 1000,
                )

        while True:
            if count is not None and index >= count:
                break
            due_s = offset_s + index * interval_s
            if duration_s is not None and due_s >= duration_s:
                break
            if stop is not None and stop.is_set():
                break
            delay = start / 1e9 + due_s - time.perf_counter_ns() / 1e9
            if delay > 0:
                if stop is not None:
                    with contextlib.suppress(TimeoutError):
                        async with asyncio.timeout(delay):
                            await stop.wait()
                    if stop.is_set():
                        break
                else:
                    await asyncio.sleep(delay)
            pending.append(self._spawn(one(self._t_ms())))
            index += 1
        if pending:
            await asyncio.gather(*pending)

    def _spawn[T](self, coro: Coroutine[Any, Any, T]) -> asyncio.Task[T]:
        task = asyncio.create_task(coro)
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)
        return task

    async def _run_series(
        self,
        plans: list[SeriesPlan],
        phase: Phase,
        *,
        interval_s: float,
        duration_s: float | None = None,
        count: int | None = None,
        stop: asyncio.Event | None = None,
    ) -> list[_Series]:
        series = [_Series(plan, phase) for plan in plans]
        spread = interval_s / max(1, len(series))
        await asyncio.gather(
            *(
                self._probe_series(
                    s,
                    interval_s=interval_s,
                    offset_s=i * spread,
                    duration_s=duration_s,
                    count=count,
                    stop=stop,
                )
                for i, s in enumerate(series)
            )
        )
        self._series.extend(series)
        return series

    # --- phases ---------------------------------------------------------------------------------

    async def run(self, save: Callable[[RunBundle], None] | None = None) -> RunBundle:
        """Measure, then hand the bundle to ``save`` (even when the run is cancelled midway, so
        what was measured is kept) and return it."""
        self._t0 = time.perf_counter_ns()
        self._started_at = utc_now()
        self._emit(
            "run_started",
            run_id=self.run_id,
            scenario_id=self.scenario.id,
            profile=str(self.spec.profile),
            planned_s=round(self.spec.planned_s),
        )
        cancelled = False
        try:
            await self._phase("prepare", self._prepare())
            watch = self._spawn(self._watch_signal())
            if self.spec.route and self.spec.route_at_start:
                await self._phase("route", self._trace_routes(Phase.START))
            if self.spec.speed_s and self.spec.speed_at_end:
                await self._phase("speed", self._speed())
            idle = Phase.STABILITY if self.spec.speed_at_end else Phase.IDLE
            await self._phase(str(idle), self._idle(idle))
            if self.spec.speed_s and await self._network_is_free():
                await self._phase("speed", self._speed())
            if self.spec.dns:
                await self._phase("dns", self._dns_and_web())
            if self.spec.route:
                await self._phase("route", self._trace_routes(Phase.END))
            if self.spec.micro_s and self.kit.icmp is not None:
                await self._phase("micro", self._micro())
            if self.spec.services and self.kit.services:
                await self._phase("services", self._services())
            watch.cancel()
            if self.spec.around and self._can_look_around():
                await self._phase("surroundings", self._look_around())
                await self._read_radio()
        except asyncio.CancelledError:
            cancelled = True
            for task in list(self._tasks):
                task.cancel()
        bundle = self._finish(cancelled=cancelled)
        if save is not None:
            save(bundle)
        self._emit("finished", run_id=self.run_id, status=str(bundle.run.status))
        if cancelled:
            raise asyncio.CancelledError
        return bundle

    async def _phase(self, name: str, work: Coroutine[Any, Any, None]) -> None:
        self._emit("phase_started", phase=name)
        self._now = name
        if self.kit.on_phase is not None:
            self.kit.on_phase(name)
        try:
            await work
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            self._warn("phase_error", f"{type(exc).__name__}: {exc}", failed_phase=name)
        self._emit("phase_finished", phase=name)

    async def _read_scene(self) -> NetContext:
        """The connection and the computer, before anything is measured. The router is asked
        meanwhile: it may take a second to say who it is."""
        kit = self.kit
        context = await asyncio.to_thread(kit.context)
        self._ctx_start = context
        if kit.interface_errors is not None:
            self._errors_at_start = kit.interface_errors(context.interface)
        if kit.computer is not None:
            try:
                self._computer, self._moment = await asyncio.to_thread(kit.computer)
            except Exception as exc:  # knowing the computer is a bonus: never lose a run for it
                self._context["computer_problem"] = type(exc).__name__
        if kit.router is not None and context.gateway_v4 is not None:
            self._router_task = self._spawn(self._ask_router(kit.router, context.gateway_v4))
        self._emit("context", **context.public())
        return context

    async def _ask_router(self, ask: Callable[[str], Router | None], gateway: str) -> None:
        with contextlib.suppress(Exception):
            self._router = await asyncio.to_thread(ask, gateway)

    async def _watch_signal(self) -> None:
        """One reading says little: the Wi-Fi changes by itself, and with whoever walks past."""
        while await self._read_radio():
            await asyncio.sleep(self.spec.signal_interval_s)

    async def _read_radio(self) -> bool:
        context, read = self._ctx_start, self.kit.radio
        if read is None or context is None or context.wifi is None:
            return False
        phase = self._now
        try:
            radio = await asyncio.to_thread(read, context)
        except Exception:  # nothing is measured with it: never worth a warning
            return False
        if radio is not None:
            self._radio.append((phase, radio))
            if radio.signal_dbm is not None:
                self._signal.append(radio.signal_dbm)
                self._emit("signal", dbm=radio.signal_dbm)
        return True

    def _can_look_around(self) -> bool:
        context = self._ctx_start
        return self.kit.around is not None and context is not None and context.wifi is not None

    async def _look_around(self) -> None:
        assert self.kit.around is not None and self._ctx_start is not None  # noqa: S101
        try:
            self._around = await asyncio.to_thread(self.kit.around, self._ctx_start)
        except Exception as exc:  # everything was already measured: not worth a warning
            self._context["around_problem"] = type(exc).__name__

    def _cpu(self) -> CpuTime | None:
        return self.kit.cpu_time() if self.kit.cpu_time is not None else None

    async def _prepare(self) -> None:
        kit = self.kit
        context = await self._read_scene()
        if kit.icmp is None:
            self._flags.add(flags.ICMP_UNAVAILABLE)
            self._warn("icmp_unavailable", kit.icmp_problem or tr("ping indisponível"))

        path_task = self._spawn(self._read_path()) if kit.icmp is not None else None
        nat_task = self._spawn(self._check_nat()) if kit.nat is not None else None
        server_task = self._spawn(self._prepare_server()) if kit.speed is not None else None
        resolved = await self._resolve_targets()
        if path_task is not None:
            await path_task
        if server_task is not None:
            await server_task
        if nat_task is not None:
            await nat_task

        gateway = context.gateway_v4 or (self._path.gateway if self._path else None)
        ipv6_works = await self._check_ipv6(resolved, context)
        await self._plan_series(resolved, gateway, ipv6_works)
        self._context["path"] = self._path_context()
        self._context["ipv6"] = {
            "route": context.gateway_v6 is not None,
            "works": ipv6_works,
        }

    async def _read_path(self) -> None:
        assert self.kit.icmp is not None  # noqa: S101 - guarded by the caller
        hops, _ = await probe_hops(
            self.kit.icmp,
            PATH_PROBE_ADDRESS,
            max_hops=self.spec.path_hops,
            rounds=1,
            timeout=self.spec.timeout_s,
        )
        self._path = read_path(hops)

    async def _check_nat(self) -> None:
        assert self.kit.nat is not None  # noqa: S101 - guarded by the caller
        try:
            kind = await self.kit.nat()
        except Exception as exc:
            self._context["nat"] = {"type": "unknown", "problem": type(exc).__name__}
            return
        self._context["nat"] = {"type": kind}

    def _path_context(self) -> dict[str, Any]:
        if self._path is None:
            return {"read": False}
        return {
            "read": True,
            "isp_edge_hop": self._path.isp_edge_hop,
            "cgnat": self._path.cgnat,
            "double_nat": self._path.double_nat,
            "hop_classes": list(self._path.hop_classes),
        }

    async def _prepare_server(self) -> None:
        assert self.kit.speed is not None  # noqa: S101 - guarded by the caller
        try:
            self._server = await self.kit.speed.prepare()
            self._server_at = time.monotonic()
        except ProviderUnavailableError as exc:
            self._warn("speed_provider", str(exc))

    async def _refresh_server(self) -> None:
        """Before each transfer: prepare again if the first answer expired, or never came."""
        assert self.kit.speed is not None  # noqa: S101 - guarded by the caller
        lasts = self.kit.speed.prepared_for_s
        expired = lasts is not None and time.monotonic() - self._server_at > lasts
        if self._server is None or expired:
            await self._prepare_server()

    async def _resolve_targets(self) -> dict[tuple[str, int], list[str]]:
        targets = list(self.kit.catalog.enabled)
        jobs: list[tuple[str, int, Awaitable[list[str]]]] = []
        for target in targets:
            for host in target.hosts:
                jobs.append((target.id, 4, self.kit.resolve(host, 4)))
            for host in target.hosts_v6:
                jobs.append((target.id, 6, self.kit.resolve(host, 6)))
        results = await asyncio.gather(*(job for _, _, job in jobs))
        resolved: dict[tuple[str, int], list[str]] = {}
        for (target_id, version, _), addresses in zip(jobs, results, strict=True):
            resolved.setdefault((target_id, version), []).extend(addresses)
        missing = sorted({t.id for t in targets if not resolved.get((t.id, 4))})
        if missing and self.kit.resolve_public is not None:
            # A bad DNS is a finding of its own (the DNS phase): it must not cost the targets.
            lost = [t for t in targets if t.id in missing]
            hosts = [(t.id, host) for t in lost for host in t.hosts]
            answers = await asyncio.gather(*(self.kit.resolve_public(h, 4) for _, h in hosts))
            for (target_id, _), addresses in zip(hosts, answers, strict=True):
                resolved.setdefault((target_id, 4), []).extend(addresses)
            found = [name for name in missing if resolved.get((name, 4))]
            if found:
                self._context["system_dns_missed"] = found
                self._warn(
                    "dns_missed",
                    tr("o DNS em uso não achou: {names}").format(names=", ".join(found)),
                )
            missing = [name for name in missing if name not in found]
        if missing:
            self._context["unresolved_targets"] = missing
            self._warn(
                "unresolved", tr("sem endereço para: {names}").format(names=", ".join(missing))
            )
        return resolved

    async def _check_ipv6(
        self, resolved: dict[tuple[str, int], list[str]], context: NetContext
    ) -> bool:
        addresses = resolved.get(("cloudflare", 6)) or resolved.get(("google", 6)) or []
        if not addresses or context.gateway_v6 is None:
            return False
        plan = SeriesPlan("cloudflare", addresses[0], ProbeKind.ICMP, 6)
        if self.kit.icmp is None:
            plan = SeriesPlan("cloudflare", addresses[0], ProbeKind.TCP, 6, port=443)
        for _ in range(3):
            if (await self._probe(plan)).answered:
                return True
        return False

    async def _first_answering(self, addresses: list[str]) -> str:
        """For targets with several hosts (the Steam relays), the first one that answers."""
        if self.kit.icmp is None or len(addresses) < 2:
            return addresses[0]
        for address in addresses:
            if (await self.kit.icmp.echo(address, timeout=self.spec.timeout_s)).answered:
                return address
        return addresses[0]

    async def _gateway_port(self, gateway: str) -> int | None:
        for port in GATEWAY_TCP_PORTS:
            if (await self.kit.tcp(gateway, port, self.spec.timeout_s)).answered:
                return port
        return None

    async def _plan_series(
        self, resolved: dict[tuple[str, int], list[str]], gateway: str | None, ipv6_works: bool
    ) -> None:
        icmp = self.kit.icmp is not None
        idle: list[SeriesPlan] = []
        load: list[SeriesPlan] = []
        if gateway is not None:
            plan: SeriesPlan | None
            if icmp:
                plan = SeriesPlan(GATEWAY, gateway, ProbeKind.ICMP)
            else:
                port = await self._gateway_port(gateway)
                plan = SeriesPlan(GATEWAY, gateway, ProbeKind.TCP, port=port) if port else None
                if plan is None:
                    self._warn("gateway_silent", tr("o roteador não respondeu por TCP"))
            if plan is not None:
                idle.append(plan)
                load.append(plan)
        else:
            self._warn("no_gateway", tr("roteador não encontrado"))
        if icmp and self._path is not None and self._path.isp_edge is not None:
            idle.append(
                SeriesPlan(ISP_EDGE, self._path.isp_edge, ProbeKind.ICMP, flags=(flags.ISP_EDGE,))
            )

        for target in self.kit.catalog.enabled:
            if target.category is Category.WEB:
                addresses = resolved.get((target.id, 4), [])
                if addresses:
                    self._web_plans.append(
                        SeriesPlan(
                            target.id, addresses[0], ProbeKind.HTTPS, host=target.hosts[0],
                            path=target.https_path,
                        )
                    )  # fmt: skip
                continue
            addresses = resolved.get((target.id, 4), [])
            if not addresses:
                continue
            address = await self._first_answering(addresses)
            plans = self._target_plans(target, address, 4, icmp)
            idle.extend(plans)
            if target.id in ROUTE_TARGETS:
                self._route_addresses.append((target.id, address))
            if target.id == LOAD_TARGET and plans:
                load.append(plans[0])
            if ipv6_works and target.is_reference:
                v6 = resolved.get((target.id, 6), [])
                if v6:
                    idle.extend(self._target_plans(target, v6[0], 6, icmp)[:1])
        self._idle_plans = idle
        self._load_plans = load
        self._micro_plans = [
            p
            for p in idle
            if p.probe is ProbeKind.ICMP
            and p.ip_version == 4
            and p.target_id in (GATEWAY, LOAD_TARGET, SECOND_TARGET)
        ]
        system_dns = self._ctx_start.dns_in_use if self._ctx_start else None
        asked = [(DNS_PUBLIC, DNS_PUBLIC_NEW, PUBLIC_DNS)]
        if system_dns is not None:
            asked.insert(0, (DNS_SYSTEM, DNS_SYSTEM_NEW, system_dns))
        drawn = less_visited(self.spec.dns_new_names, len(asked))
        for (known, new, server), names in zip(asked, drawn, strict=True):
            version = 6 if ":" in server else 4
            self._dns_plans.append(SeriesPlan(known, server, ProbeKind.DNS, version))
            self._new_name_plans.append(SeriesPlan(new, server, ProbeKind.DNS, version))
            self._new_names[new] = itertools.cycle(names)
        self._context["targets"] = sorted({p.target_id for p in idle})

    def _target_plans(
        self, target: Target, address: str, version: int, icmp: bool
    ) -> list[SeriesPlan]:
        plans: list[SeriesPlan] = []
        reference = target.is_reference
        wants_icmp = ProbeKind.ICMP in target.probes
        if wants_icmp and icmp:
            plans.append(
                SeriesPlan(target.id, address, ProbeKind.ICMP, version, reference=reference)
            )
        if ProbeKind.TCP in target.probes or (wants_icmp and not icmp and target.tcp_port):
            plans.append(
                SeriesPlan(
                    target.id, address, ProbeKind.TCP, version, port=target.tcp_port,
                    reference=reference,
                )
            )  # fmt: skip
        return plans

    async def _idle(self, phase: Phase) -> None:
        interface = self._ctx_start.interface if self._ctx_start else None
        before = self.kit.interface_bytes(interface)
        cpu = self._cpu()
        start = time.perf_counter()
        await self._run_series(
            self._idle_plans,
            phase,
            interval_s=self.spec.probe_interval_s,
            duration_s=self.spec.idle_s,
        )
        after = self.kit.interface_bytes(interface)
        elapsed = time.perf_counter() - start
        if cpu is not None and (now := self._cpu()) is not None:
            self._cpu_idle = now.use_since(cpu)
        if before is not None and after is not None and elapsed > 0:
            self._background_idle = round(max(0, after - before) * 8 / elapsed / 1e6, 3)

    async def _traffic(self) -> float | None:
        """What this computer is moving through the connection now, in Mbps."""
        interface = self._ctx_start.interface if self._ctx_start else None
        before, start = self.kit.interface_bytes(interface), time.perf_counter()
        await asyncio.sleep(self.spec.look_s)
        after, elapsed = self.kit.interface_bytes(interface), time.perf_counter() - start
        if before is None or after is None or elapsed <= 0:
            return None
        return max(0, after - before) * 8 / elapsed / 1e6

    async def _network_is_free(self) -> bool:
        """A scheduled speed test waits for a download or a video call to end. It never goes in
        silence: how long it waited, or that it gave up, stays with the run."""
        spec, start = self.spec, time.perf_counter()
        if spec.patience_s <= 0 or self.kit.speed is None:
            return True
        while True:
            mbps = await self._traffic()
            waited = time.perf_counter() - start
            if mbps is None or mbps < COURTESY_MBPS:
                if waited > spec.look_s * 2:
                    self._context["speed_waited_s"] = round(waited)
                return True
            self._emit("waiting", mbps=round(mbps, 1), waited_s=round(waited))
            if waited + spec.retry_s + spec.look_s > spec.patience_s:
                self._flags.add(flags.BACKGROUND_TRAFFIC)
                self._context["no_speed"] = {
                    "reason": "busy",
                    "mbps": round(mbps, 1),
                    "waited_s": round(waited),
                }
                return False
            await asyncio.sleep(spec.retry_s)

    async def _speed(self) -> None:
        provider = self.kit.speed
        assert self.spec.speed_s is not None  # noqa: S101 - guarded by the caller
        if provider is None:
            return
        for direction in (Direction.DOWNLOAD, Direction.UPLOAD):
            self._emit("phase_started", phase=str(direction))
            await self._refresh_server()
            if self._server is None:
                self._tests.append(
                    ThroughputTest(
                        kind=getattr(provider, "kind", ThroughputKind.INTERNET),
                        provider=provider.name,
                        direction=direction,
                        status=ResultStatus.FAILED,
                        error=tr("o provedor do teste de velocidade não respondeu"),
                    )
                )
                self._emit("phase_finished", phase=str(direction))
                continue
            await self._speed_direction(direction)
            self._emit("phase_finished", phase=str(direction))

    async def _speed_direction(self, direction: Direction) -> None:
        self._now = str(direction)
        assert self.kit.speed is not None and self._server is not None  # noqa: S101
        assert self.spec.speed_s is not None  # noqa: S101
        interface = self._ctx_start.interface if self._ctx_start else None
        stop = asyncio.Event()
        probes = self._spawn(
            self._run_series(
                self._load_plans,
                Phase(str(direction)),
                interval_s=self.spec.loaded_interval_s,
                stop=stop,
            )
        )
        before = self.kit.interface_bytes(interface)
        cpu = self._cpu()

        def sample(direction: Direction, mbps: float, t_ms: int) -> None:
            self._emit("throughput", direction=str(direction), mbps=mbps)

        try:
            test = await speed_test(
                self.kit.speed,
                self._server,
                direction,
                duration_s=self.spec.speed_s,
                streams=self.spec.streams,
                run_start_ns=self._t0,
                warmup_s=self.spec.warmup_s,
                interval_s=self.spec.sample_interval_s,
                on_sample=sample,
            )
        finally:
            stop.set()
            await probes
        after = self.kit.interface_bytes(interface)
        if cpu is not None and (now := self._cpu()) is not None:
            use = now.use_since(cpu)
            if use is not None:
                self._cpu_load.append(use)
                if use[0] >= CPU_LIMIT_PCT or use[1] >= OWN_CORE_LIMIT_PCT:
                    self._flags.add(flags.CPU_BUSY)
        self._tests.append(test)
        if test.status is not ResultStatus.OK:
            self._warn("speed_failed", test.error or "falhou")
        elif before is not None and after is not None and test.duration_s:
            extra = max(0.0, (after - before) - (test.bytes or 0) * PROTOCOL_OVERHEAD)
            background = extra * 8 / test.duration_s / 1e6
            self._background_load.append(round(background, 3))
            if test.mbps_p50 and background > BACKGROUND_SHARE * test.mbps_p50:
                self._flags.add(flags.BACKGROUND_TRAFFIC)

    async def _dns_and_web(self) -> None:
        jobs = [
            self._run_series(
                self._dns_plans,
                Phase.IDLE,
                interval_s=self.spec.dns_interval_s,
                count=self.spec.dns_queries,
            ),
            self._run_series(
                self._new_name_plans,
                Phase.IDLE,
                interval_s=self.spec.dns_new_interval_s,
                count=self.spec.dns_new_names,
            ),
        ]
        if self._web_plans:
            jobs.append(
                self._run_series(
                    self._web_plans,
                    Phase.IDLE,
                    interval_s=self.spec.dns_interval_s * 2,
                    count=self.spec.https_requests,
                )
            )
        await asyncio.gather(*jobs)

    async def _trace_routes(self, phase: Phase) -> None:
        icmp = self.kit.icmp
        if icmp is None:
            self._warn("route_skipped", tr("a rota precisa de ping, que não está disponível"))
            return

        async def one(target_id: str, address: str) -> RouteTrace:
            hops, reached = await probe_hops(
                icmp,
                address,
                rounds=self.spec.route_rounds,
                timeout=self.spec.timeout_s,
                gap_s=self.spec.route_gap_s,
            )
            return RouteTrace(
                target_id=target_id,
                address=address,
                phase=phase,
                tool="icmp",
                probes_per_hop=self.spec.route_rounds,
                reached=reached,
                hops=summarize_hops(hops),
            )

        traces = await asyncio.gather(*(one(t, a) for t, a in self._route_addresses))
        self._routes.extend(traces)

    async def _micro(self) -> None:
        """Twenty-five packets a second to the router and to two servers of the internet at once:
        where a cut of a tenth of a second was, and on which side. One that only one of the servers
        had is of that server, or it is refusing so many pings."""
        spec = self.spec
        series = await self._run_series(
            self._micro_plans,
            Phase.MICRO,
            interval_s=spec.micro_interval_s,
            duration_s=spec.micro_s,
        )

        def cuts(target: str) -> list[Cut] | None:
            found = next((s for s in series if s.plan.target_id == target), None)
            if found is None or all(rtt is None for _, rtt in found.samples):
                return None
            samples: list[tuple[float, int | None]] = [
                *sorted(found.samples, key=lambda sample: sample[0])
            ]
            if spec.scale != 1:  # the clock runs fast and the packets do not: as if they had gone
                start = samples[0][0]
                samples = [(start + n * 1000 / RATE, rtt) for n, (_, rtt) in enumerate(samples)]
            return find_cuts(samples)

        home = cuts(GATEWAY) or []
        other = cuts(SECOND_TARGET)
        for cut in cuts(LOAD_TARGET) or []:
            if other is not None and not any(cut.meets(c) for c in other):
                continue
            inside = any(cut.meets(c) for c in home)
            self._note_cut(cut, LOAD_TARGET, home=inside)
        for cut in home:
            self._note_cut(cut, GATEWAY, home=True)

    def _note_cut(self, cut: Cut, target: str, *, home: bool) -> None:
        self._events.append(
            RunEvent(
                t_ms=cut.at_ms,
                kind=EventKind.MICRO_CUT,
                duration_ms=cut.ms,
                detail={"target": target, "home": home},
            )
        )

    async def _services(self) -> None:
        """How long each service takes to pick up, found the way a browser finds it: by the DNS in
        use, which may send people to a server near or far."""
        services = self.kit.services
        addresses = await asyncio.gather(*(self.kit.resolve(s.host, 4) for s in services))
        plans = [
            SeriesPlan(service.id, found[0], ProbeKind.TCP, port=443, keep_address=False)
            for service, found in zip(services, addresses, strict=True)
            if found
        ]
        self._context["services"] = {s.id: s.name for s in services}
        await self._run_series(
            plans, Phase.SERVICES, interval_s=self.spec.service_gap_s, count=self.spec.services
        )

    # --- closing --------------------------------------------------------------------------------

    def _finish(self, *, cancelled: bool) -> RunBundle:
        ctx_start = self._ctx_start
        try:
            ctx_end: NetContext | None = self.kit.context()
        except Exception:
            ctx_end = None
        series = [s.summary() for s in self._series if s.samples]
        series = _flag_rate_limits(series)
        events = list(self._events)
        events.extend(self._outages(series))
        if any(e.kind is EventKind.OUTAGE for e in events):
            self._flags.add(flags.OUTAGE)
        if ctx_start is not None and ctx_end is not None:
            before, after = ctx_start.signature(), ctx_end.signature()
            changed = sorted(k for k in before if before[k] != after[k])
            if changed:
                self._flags.add(flags.CONTEXT_CHANGED)
                detail: dict[str, Any] = {"changed": changed}
                for key in ("interface", "band_ghz", "vpn"):
                    if key in changed:
                        detail[key] = {"before": before[key], "after": after[key]}
                events.append(
                    RunEvent(t_ms=self._t_ms(), kind=EventKind.CONTEXT_CHANGED, detail=detail)
                )
        ctx = ctx_start or ctx_end
        if ctx is not None:
            band = ctx.wifi.band_ghz if ctx.wifi else None
            self._flags |= flags.mismatches(self.scenario, ctx.iface_kind, band)
            if ctx.vpn:
                self._flags.add(flags.VPN)
        if ctx_start is not None and ctx_end is not None:
            port, now = ctx_start.link_mbps, ctx_end.link_mbps
            if port and now and now < port and ctx_end.interface == ctx_start.interface:
                self._flags.add(flags.PORT_SLOWED)
                self._context["port_end_mbps"] = now
        if self._background_idle is not None and self._background_idle > BACKGROUND_IDLE_MBPS:
            self._flags.add(flags.BACKGROUND_TRAFFIC)
        if any(t.status is ResultStatus.FAILED for t in self._tests):
            self._flags.add(flags.SPEED_TEST_FAILED)
        references = [
            s
            for s in series
            if s.target_id in _reference_ids(self.kit) and s.phase in (Phase.IDLE, Phase.STABILITY)
        ]
        answered = any(s.received for s in references)
        speed_ok = any(t.status is ResultStatus.OK for t in self._tests)
        if cancelled:
            status = RunStatus.CANCELLED
        elif not answered and not speed_ok:
            status = RunStatus.FAILED
            self._flags.add(flags.NO_NETWORK)
        elif (
            self._flags & {flags.SPEED_TEST_FAILED}
            or any(e.kind is EventKind.PHASE_FAILED for e in events)
            or "unresolved_targets" in self._context
        ):
            status = RunStatus.PARTIAL
        else:
            status = RunStatus.OK
        context = dict(self._context)
        context["catalog_version"] = self.kit.catalog.version
        context["icmp"] = {
            "backend": getattr(self.kit.icmp, "name", None),
            "problem": self.kit.icmp_problem,
        }
        if ctx is not None:
            context["netinfo"] = ctx.public()
        context["background"] = {
            "idle_mbps": self._background_idle,
            "load_mbps": self._background_load,
        }
        context["profile"] = {
            "idle_s": self.spec.idle_s,
            "speed_s": self.spec.speed_s,
            "streams": self.spec.streams,
        }
        if ctx is not None and ctx.dns_servers:
            context["dns_servers"] = len(ctx.dns_servers)
            context["dns"] = dns_owner(ctx.dns_in_use, ctx.gateway_v4)
        if ctx is not None and ctx.adapter is not None:
            context["adapter"] = {**ctx.adapter.public(), **self._card_errors(ctx)}
        if self._moment is not None:
            context["computer"] = {**self._moment.public(), **self._cpu_context()}
        if self._router is not None:
            context["router"] = asdict(self._router)
        if self._around is not None:
            context["around"] = asdict(self._around)
        if radio := radio_summary(self._radio):
            context["radio"] = radio
        if self._signal:
            context["signal"] = {
                "median_dbm": round(statistics.median(self._signal), 1),
                "min_dbm": min(self._signal),
                "max_dbm": max(self._signal),
                "readings": len(self._signal),
            }
        wifi = ctx.wifi if ctx is not None else None
        server = self._server
        run = Run(
            id=self.run_id,
            scenario_id=self.scenario.id,
            campaign_id=self.campaign_id,
            title=self.title,
            notes=self.notes,
            profile=self.spec.profile,
            trigger=self.trigger,
            status=status,
            started_at=self._started_at,
            ended_at=utc_now(),
            local_tz=self.local_tz,
            app_version=__version__,
            method_version=METHOD_VERSION,
            os=ctx.os if ctx else None,
            iface_kind=ctx.iface_kind if ctx else None,
            link_mbps=ctx.link_mbps if ctx else None,
            wifi_standard=wifi.standard if wifi else None,
            wifi_freq_mhz=wifi.freq_mhz if wifi else None,
            wifi_channel=wifi.channel if wifi else None,
            wifi_width_mhz=wifi.width_mhz if wifi else None,
            wifi_rssi_dbm=wifi.rssi_dbm if wifi else None,
            wifi_tx_mbps=wifi.tx_mbps if wifi else None,
            wifi_rx_mbps=wifi.rx_mbps if wifi else None,
            isp_asn=server.isp_asn if server else None,
            isp_name_seen=server.isp_name if server else None,
            background_mbps=self._background_idle,
            computer_id=self._computer.id if self._computer else None,
            adapter_key=ctx.adapter.key if ctx and ctx.adapter else None,
            adapter_name=ctx.adapter.name if ctx and ctx.adapter else None,
            router_name=self._router.name if self._router else None,
            room=self.room,
            spot=self.spot if self.scenario.plan_id else None,
            plan_id=self.scenario.plan_id if self.spot else None,
            floor=self.floor if self.spot and self.scenario.plan_id else None,
            flags=tuple(sorted(self._flags)),
            context=context,
        )
        mac = self.kit.router_mac(ctx.gateway_v4) if ctx and self.kit.router_mac else None
        private = RunPrivate(
            run_id=run.id,
            ssid=wifi.ssid if wifi else None,
            bssid=wifi.bssid if wifi else None,
            gateway_mac=mac,
        )
        known = private.ssid or private.bssid or private.gateway_mac
        return RunBundle(
            run=run,
            private=private if known else None,
            latency=tuple(series),
            throughput=tuple(self._tests),
            routes=tuple(self._routes),
            events=tuple(sorted(events, key=lambda e: e.t_ms)),
            computer=self._computer,
        )

    def _card_errors(self, ctx: NetContext) -> dict[str, int]:
        """Damaged packets during the run. Next to none is normal; many are a bad cable or card."""
        if self.kit.interface_errors is None or self._errors_at_start is None:
            return {}
        now = self.kit.interface_errors(ctx.interface)
        return {} if now is None else {"errors": max(0, now - self._errors_at_start)}

    def _cpu_context(self) -> dict[str, float]:
        """How busy the processor was: the whole computer, and one core for this program."""
        found: dict[str, float] = {}
        if self._cpu_idle is not None:
            found["cpu_idle_pct"], found["own_idle_pct"] = self._cpu_idle
        if self._cpu_load:
            found["cpu_load_pct"] = max(whole for whole, _ in self._cpu_load)
            found["own_load_pct"] = max(own for _, own in self._cpu_load)
        return found

    def _internet_was_dead(self, series: list[LatencySeries]) -> bool:
        """On a network, and nothing past the router ever answered, by any means: the outage is
        the whole run. (Silent references alone may be a firewall.)"""
        if self._ctx_start is None or not self._ctx_start.connected:
            return False
        # The router can answer names it remembers, or any name with a page of its own.
        local = (GATEWAY, DNS_SYSTEM, DNS_SYSTEM_NEW)
        outside = any(s.received for s in series if s.target_id not in local)
        return not outside and not any(t.status is ResultStatus.OK for t in self._tests)

    def _outages(self, series: list[LatencySeries]) -> list[RunEvent]:
        references = _reference_ids(self.kit)
        usable = [
            s
            for s in series
            if s.target_id in references
            and s.phase in (Phase.IDLE, Phase.STABILITY)
            and flags.ICMP_UNREACHABLE not in s.flags
            and flags.ICMP_RATE_LIMIT_SUSPECTED not in s.flags
        ]
        if not any(s.received for s in usable) and not self._internet_was_dead(series):
            return []
        probes = sorted((t, rtt is not None) for s in usable for t, rtt in s.samples)
        threshold_ms = self.spec.outage_s * 1000
        interval_ms = self.spec.probe_interval_s * 1000
        events = []
        for start, end in find_outages(probes, threshold_ms, interval_ms):
            events.append(RunEvent(t_ms=start, kind=EventKind.OUTAGE, duration_ms=end - start))
        return events


def find_outages(
    probes: list[tuple[int, bool]], threshold_ms: float, interval_ms: float
) -> list[tuple[int, int]]:
    """Stretches where every probe to the reference targets went unanswered for ``threshold_ms``
    or more. ``probes`` is ``(t_ms, answered)`` in time order. The outage ends at the next reply
    (or one interval after the last lost probe)."""
    outages: list[tuple[int, int]] = []
    first_lost: int | None = None
    last_lost = 0
    for t_ms, answered in probes:
        if answered:
            if first_lost is not None and last_lost - first_lost >= threshold_ms:
                outages.append((first_lost, t_ms))
            first_lost = None
        else:
            if first_lost is None:
                first_lost = t_ms
            last_lost = t_ms
    if first_lost is not None and last_lost - first_lost >= threshold_ms:
        outages.append((first_lost, last_lost + round(interval_ms)))
    return outages


def _reference_ids(kit: Toolkit) -> set[str]:
    return {t.id for t in kit.catalog.references}


def _flag_rate_limits(series: list[LatencySeries]) -> list[LatencySeries]:
    """ICMP loss that the TCP probes to the same target do not show is the target limiting ping,
    not the connection losing packets (docs/plano/03-metodologia.md, 3.10)."""
    from dataclasses import replace

    tcp_loss: dict[tuple[str, int, Phase], float] = {
        (s.target_id, s.ip_version, s.phase): s.loss_pct
        for s in series
        if s.probe is ProbeKind.TCP and s.sent
    }
    flagged = []
    for s in series:
        twin = tcp_loss.get((s.target_id, s.ip_version, s.phase))
        if s.probe is ProbeKind.ICMP and twin is not None and twin < 1.0 and s.loss_pct >= 5.0:
            flag = flags.ICMP_UNREACHABLE if s.received == 0 else flags.ICMP_RATE_LIMIT_SUSPECTED
            s = replace(s, flags=tuple(sorted({*s.flags, flag})))
        flagged.append(s)
    return flagged
