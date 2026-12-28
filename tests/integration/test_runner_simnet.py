"""Whole runs against the simulated network: no internet, no privileges, a few seconds each."""

from __future__ import annotations

import asyncio
import time
from dataclasses import replace
from typing import Any

import pytest

from ispbench.analysis.dns_advice import Problem, dns_advice
from ispbench.analysis.metrics import run_metrics
from ispbench.domain import (
    Direction,
    EventKind,
    Medium,
    Phase,
    ProbeKind,
    Profile,
    ResultStatus,
    RunBundle,
    RunStatus,
    Scenario,
)
from ispbench.domain import flags as run_flags
from ispbench.probes import ProbeResult, ReplyKind
from ispbench.runner.core import Runner
from ispbench.runner.profiles import PROFILES, ProfileSpec
from ispbench.simnet import PRESETS, SimConfig, SimNetwork, SimSpeed
from ispbench.storage import Database
from ispbench.targets import (
    DEFAULT_SERVICES,
    DNS_PUBLIC_NEW,
    DNS_SYSTEM_NEW,
    GATEWAY,
    ISP_EDGE,
    Service,
)
from ispbench.throughput import ProviderUnavailableError, ServerInfo
from tests.factories import make_scenario

QUICK = PROFILES[Profile.QUICK].scaled(0.05)
STANDARD = PROFILES[Profile.STANDARD].scaled(0.02)


def measure(
    config: SimConfig | None = None,
    spec: ProfileSpec = QUICK,
    scenario: Scenario | None = None,
    events: list[dict[str, Any]] | None = None,
    **toolkit_changes: Any,
) -> RunBundle:
    network = SimNetwork(config)
    toolkit = network.toolkit()
    for name, value in toolkit_changes.items():
        setattr(toolkit, name, value)
    sink = events.append if events is not None else None
    runner = Runner(
        toolkit,
        spec,
        scenario or make_scenario(medium=Medium.WIFI, wifi_band_ghz=6.0),
        local_tz="America/Sao_Paulo",
        sink=sink,
    )
    return asyncio.run(runner.run())


def no_missing_value_is_zero(bundle: RunBundle) -> None:
    for series in bundle.latency:
        if series.received == 0:
            assert series.rtt_p50_ms is None, series.target_id
            assert series.loss_pct == 100.0
        for _t, rtt in series.samples:
            assert rtt is None or rtt > 0
    for test in bundle.throughput:
        if test.status is ResultStatus.FAILED:
            assert test.mbps_p50 is None
            assert test.error


def test_standard_run_is_complete(tmp_path: Any) -> None:
    events: list[dict[str, Any]] = []
    bundle = measure(spec=STANDARD, events=events)
    run = bundle.run
    assert run.status is RunStatus.OK, run.flags
    assert run.profile is Profile.STANDARD
    phases = {(s.target_id, s.phase) for s in bundle.latency}
    for target in (GATEWAY, ISP_EDGE, "cloudflare", "google", "quad9", "valve-gru"):
        assert (target, Phase.IDLE) in phases, target
    assert (GATEWAY, Phase.DOWNLOAD) in phases
    assert ("cloudflare", Phase.UPLOAD) in phases
    assert any(s.probe is ProbeKind.DNS for s in bundle.latency)
    assert any(s.probe is ProbeKind.HTTPS for s in bundle.latency)
    assert any(s.ip_version == 6 for s in bundle.latency)
    down = next(t for t in bundle.throughput if t.direction is Direction.DOWNLOAD)
    up = next(t for t in bundle.throughput if t.direction is Direction.UPLOAD)
    assert down.mbps_p50 == pytest.approx(300, rel=0.25)
    assert up.mbps_p50 == pytest.approx(30, rel=0.25)
    assert down.samples
    assert bundle.routes and all(r.reached for r in bundle.routes)
    assert run.context["nat"] == {"type": "cone"}
    assert run.context["path"]["isp_edge_hop"] is not None
    assert run.context["ipv6"] == {"route": True, "works": True}
    no_missing_value_is_zero(bundle)
    # The network name stays in the private table, never in the context that can be exported.
    assert bundle.private is not None and bundle.private.ssid == "Rede simulada"
    assert "Rede simulada" not in repr(run.context)
    kinds = [e["event"] for e in events]
    assert kinds[0] == "run_started" and kinds[-1] == "finished"
    assert "throughput" in kinds and "latency" in kinds
    metrics = run_metrics(bundle)
    assert metrics.bufferbloat_ms is not None and metrics.bufferbloat_ms > 20
    with Database.open(tmp_path / "runs.db") as db:
        db.scenarios.add(make_scenario(id=run.scenario_id))
        db.runs.add(bundle)
        stored = db.runs.bundle(run.id, private=True)
    assert stored == bundle


def test_the_dns_is_asked_for_less_visited_sites_too() -> None:
    events: list[dict[str, Any]] = []
    bundle = measure(PRESETS["dns-new"](), events=events)
    m = run_metrics(bundle)
    assert m.dns_system_ms is not None and m.dns_system_ms < 10
    assert m.dns_system_new_ms is not None and m.dns_system_new_ms > 150
    assert m.dns_public_new_ms is not None and m.dns_public_new_ms < 30
    assert m.dns_system_new_loss_pct and m.dns_public_new_loss_pct == 0
    asked = {s.target_id: s.sent for s in bundle.latency if s.probe is ProbeKind.DNS}
    assert asked[DNS_SYSTEM_NEW] == asked[DNS_PUBLIC_NEW] == 10
    advice = dns_advice([m])
    assert advice is not None and advice.problem is Problem.NEW
    assert dns_advice([run_metrics(measure())]) is None


def test_a_bad_dns_does_not_cost_a_target() -> None:
    """Seen on a real connection: the DNS left one name without an answer, and every run there came
    out incomplete."""
    network = SimNetwork()

    async def forgetful(host: str, version: int) -> list[str]:
        return [] if "us-east-1" in host else await network.resolve(host, version)

    bundle = measure(resolve=forgetful, resolve_public=network.resolve)
    assert bundle.run.status is RunStatus.OK
    assert bundle.run.context["system_dns_missed"] == ["aws-us"]
    assert run_metrics(bundle).international_ms is not None
    alone = measure(resolve=forgetful)
    assert alone.run.status is RunStatus.PARTIAL
    assert alone.run.context["unresolved_targets"] == ["aws-us"]


def test_lossy_link_records_losses_not_zeros() -> None:
    from ispbench.simnet import SimLink

    config = SimConfig(default=SimLink(18.0, 2.0, loss=0.3))
    bundle = measure(config)
    cloudflare = next(
        s for s in bundle.latency if s.target_id == "cloudflare" and s.phase is Phase.IDLE
    )
    assert 0 < cloudflare.loss_pct < 100
    assert any(rtt is None for _t, rtt in cloudflare.samples)
    no_missing_value_is_zero(bundle)


def test_without_icmp_the_run_uses_tcp_and_says_so() -> None:
    bundle = measure(icmp=None, icmp_problem="no_permission")
    assert run_flags.ICMP_UNAVAILABLE in bundle.run.flags
    assert all(str(s.probe) != "icmp" for s in bundle.latency)
    assert any(s.target_id == "cloudflare" and s.received for s in bundle.latency)
    assert bundle.run.status in (RunStatus.OK, RunStatus.PARTIAL)


def test_speed_test_failure_is_failed_not_zero() -> None:
    bundle = measure(SimConfig(speed_available=False))
    assert run_flags.SPEED_TEST_FAILED in bundle.run.flags
    assert bundle.run.status is RunStatus.PARTIAL
    assert all(t.status is ResultStatus.FAILED for t in bundle.throughput)
    assert run_metrics(bundle).download_mbps is None
    no_missing_value_is_zero(bundle)


def test_outage_is_detected() -> None:
    spec = PROFILES[Profile.QUICK].scaled(0.15)
    bundle = measure(SimConfig(outages=((0.3, 1.2),)), spec=spec)
    outages = [e for e in bundle.events if e.kind is EventKind.OUTAGE]
    assert outages, bundle.events
    assert outages[0].duration_ms is not None and outages[0].duration_ms >= 750
    assert run_flags.OUTAGE in bundle.run.flags


def test_offline_run_fails_with_no_network() -> None:
    bundle = measure(SimConfig(online=False))
    assert bundle.run.status is RunStatus.FAILED
    assert run_flags.NO_NETWORK in bundle.run.flags
    no_missing_value_is_zero(bundle)


def test_band_and_medium_mismatch_are_flagged() -> None:
    bundle = measure(scenario=make_scenario(medium=Medium.WIFI, wifi_band_ghz=5.0))
    assert run_flags.BAND_MISMATCH in bundle.run.flags
    cable = measure(scenario=make_scenario(medium=Medium.ETHERNET))
    assert run_flags.MEDIUM_MISMATCH in cable.run.flags


def test_cancelled_run_is_saved() -> None:
    saved: list[RunBundle] = []

    async def scenario() -> None:
        runner = Runner(
            SimNetwork().toolkit(),
            PROFILES[Profile.QUICK].scaled(0.5),
            make_scenario(),
            local_tz="America/Sao_Paulo",
        )
        task = asyncio.create_task(runner.run(saved.append))
        await asyncio.sleep(1.0)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task

    asyncio.run(scenario())
    assert len(saved) == 1
    assert saved[0].run.status is RunStatus.CANCELLED


class ExpiringSpeed(SimSpeed):
    """Like M-Lab: the address it gives stops working a little later."""

    prepared_for_s = 0.1

    def __init__(self, network: SimNetwork) -> None:
        super().__init__(network)
        self.asked: list[float] = []

    async def prepare(self) -> ServerInfo:
        self.asked.append(time.monotonic())
        return await super().prepare()

    async def transfer(self, *args: Any) -> None:
        if time.monotonic() - self.asked[-1] > self.prepared_for_s:
            raise ProviderUnavailableError("HTTP 401")
        await super().transfer(*args)


def test_an_expired_speed_server_is_asked_again() -> None:
    """The standard profile measures latency for minutes before the speed test: by then M-Lab
    answered 401 and the run ended without a speed (seen in a real run)."""
    network = SimNetwork(SimConfig())
    toolkit = network.toolkit()
    speed = ExpiringSpeed(network)
    toolkit.speed = speed
    runner = Runner(toolkit, QUICK, make_scenario(), local_tz="America/Sao_Paulo")
    bundle = asyncio.run(runner.run())
    assert len(speed.asked) >= 2
    assert [t.status for t in bundle.throughput] == [ResultStatus.OK, ResultStatus.OK]
    assert bundle.run.status is RunStatus.OK


def test_a_dead_internet_is_one_long_outage() -> None:
    """It counted as no outage at all, in the history and in the report for the ISP."""
    metrics = run_metrics(measure(SimConfig(isp_down=True)))
    assert metrics.outages == 1
    assert metrics.outage_s >= 0.8 * QUICK.idle_s
    away = run_metrics(measure(SimConfig(online=False)))
    assert away.outages == 0  # without a network, nothing is known about the internet


def test_no_speed_means_no_bufferbloat_grade() -> None:
    """Probes "under load" without a load measured an idle connection, and graded it A."""
    bundle = measure(SimConfig(speed_available=False))
    metrics = run_metrics(bundle)
    assert metrics.download_mbps is None
    assert metrics.bufferbloat_ms is None
    assert metrics.bufferbloat_grade is None


# --- the scene of the run -------------------------------------------------------------------------


def test_a_run_keeps_the_scene_it_was_measured_in(tmp_path: Any) -> None:
    events: list[dict[str, Any]] = []
    bundle = measure(events=events)
    run = bundle.run
    assert bundle.computer is not None and run.computer_id == bundle.computer.id
    assert (run.adapter_key, run.adapter_name) == ("pci:8086:51f0", "Intel Wi-Fi 6E AX211")
    assert run.router_name == "Simulada AX3000"
    assert bundle.private is not None and bundle.private.gateway_mac == "02:00:00:00:00:02"
    context = run.context
    assert context["dns"] == "router"
    assert context["around"]["networks"] == 9
    assert context["adapter"]["driver"] == "iwlwifi" and context["adapter"]["errors"] == 0
    assert context["computer"]["power"] == "balanced"
    assert context["computer"]["cpu_load_pct"] == pytest.approx(12, abs=1)
    assert run_flags.CPU_BUSY not in run.flags
    # What identifies the person's own network never goes in what can be exported.
    assert "02:00:00:00:00" not in repr(run.context)
    assert "surroundings" in [e.get("phase") for e in events]
    with Database.open(tmp_path / "runs.db") as db:
        db.scenarios.add(make_scenario(id=run.scenario_id))
        db.runs.add(bundle)
        assert db.runs.bundle(run.id, private=True) == bundle
        assert db.computers.get(bundle.computer.id) == bundle.computer


def test_a_busy_processor_is_said() -> None:
    assert run_flags.CPU_BUSY in measure(SimConfig(cpu_pct=99.0)).run.flags


def test_on_a_cable_nobody_scans_the_wifi() -> None:
    events: list[dict[str, Any]] = []
    cable = make_scenario(medium=Medium.ETHERNET)
    bundle = measure(SimConfig(medium=Medium.ETHERNET), scenario=cable, events=events)
    assert "around" not in bundle.run.context
    assert "surroundings" not in [e.get("phase") for e in events]


def test_a_scene_that_cannot_be_read_never_costs_the_run() -> None:
    def broken(*_: object) -> Any:
        raise OSError("nada")

    bundle = measure(computer=broken, router=broken, around=broken, router_mac=lambda _: None)
    assert bundle.run.status is RunStatus.OK
    assert bundle.computer is None and bundle.run.computer_id is None
    assert bundle.run.router_name is None


# --- micro-cuts, services and the radio -----------------------------------------------------------


@pytest.mark.parametrize(("preset", "home"), [("weak-wifi", True), ("isp", False)])
def test_micro_cuts_say_on_which_side_they_were(preset: str, home: bool) -> None:
    m = run_metrics(measure(PRESETS[preset]()))
    assert m.micro_s == pytest.approx(10, abs=0.1)
    assert m.micro_cuts == 2 and m.micro_home_cuts == (2 if home else 0)
    assert m.micro_longest_ms is not None and m.micro_longest_ms > 300
    assert m.micro_per_min == pytest.approx(12, abs=0.2)


def test_a_steady_line_has_no_micro_cuts() -> None:
    short = QUICK.scaled(0.3)
    bundle = measure(spec=short)
    m = run_metrics(bundle)
    assert m.micro_cuts == 0 and m.micro_longest_ms is None and m.micro_per_min == 0
    # The other numbers do not see these packets: they would weigh more than all the rest.
    assert {s.phase for s in bundle.latency if s.target_id == "google"} >= {Phase.MICRO, Phase.IDLE}
    assert m.loss_pct == run_metrics(measure(spec=replace(short, micro_s=0))).loss_pct


def test_a_server_that_refuses_many_pings_is_not_the_isp() -> None:
    """Only one of the two servers went silent: nothing of the connection fell."""
    network = SimNetwork(SimConfig(cuts=((50, 20, False),)))
    toolkit = network.toolkit()
    spared = toolkit.catalog.get("google").hosts[0]
    echo = toolkit.icmp.echo  # type: ignore[union-attr]

    class Limited:
        name = "limited"

        async def echo(self, address: str, **more: Any) -> Any:
            if address == spared:
                return ProbeResult(ReplyKind.REPLY, 9000, responder=address)
            return await echo(address, **more)

    toolkit.icmp = Limited()  # type: ignore[assignment]
    runner = Runner(toolkit, QUICK, make_scenario(medium=Medium.WIFI), local_tz="UTC")
    assert run_metrics(asyncio.run(runner.run())).micro_cuts == 0


def test_the_services_are_timed_without_keeping_who_answered() -> None:
    mine = (*DEFAULT_SERVICES[:2], Service("Trabalho", "exemplo.com.br"))
    bundle = measure(services=mine)
    m = run_metrics(bundle)
    assert [name for name, _ in m.services] == ["YouTube", "Netflix", "Trabalho"]
    assert all(ms is not None and ms > 1 for _, ms in m.services)
    asked = [s for s in bundle.latency if s.phase is Phase.SERVICES]
    assert all(s.address is None and s.sent == QUICK.services for s in asked)
    assert "exemplo.com.br" not in repr(bundle)
    assert run_metrics(measure(services=())).services == ()


def test_what_the_radio_says_during_the_run() -> None:
    m = run_metrics(measure(PRESETS["weak-wifi"]()))
    assert m.wifi_busy_pct == pytest.approx(61, abs=1)
    assert m.wifi_noise_dbm == -88 and m.wifi_retry_pct == pytest.approx(17, abs=1)
    cable = run_metrics(measure(PRESETS["slow-cable"]()))
    assert cable.wifi_busy_pct is None and cable.wifi_retry_pct is None


def test_the_port_that_slows_down_is_noticed() -> None:
    network = SimNetwork(SimConfig(medium=Medium.ETHERNET, link_mbps=1000))
    toolkit = network.toolkit()
    read, times = toolkit.context, iter((1000.0, *[100.0] * 9))
    toolkit.context = lambda: replace(read(), link_mbps=next(times))
    runner = Runner(toolkit, QUICK, make_scenario(medium=Medium.ETHERNET), local_tz="UTC")
    run = asyncio.run(runner.run()).run
    assert run_flags.PORT_SLOWED in run.flags and run.context["port_end_mbps"] == 100
