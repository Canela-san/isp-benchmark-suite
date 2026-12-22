"""Two computers of the same home, here on the loopback: the pairing, the limits and a whole run."""

from __future__ import annotations

import asyncio
import json
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager
from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest

from ispbench.analysis.compare import compare
from ispbench.analysis.metrics import run_metrics
from ispbench.cli import main
from ispbench.domain import Direction, Medium, Profile, ResultStatus, RunStatus, ThroughputKind
from ispbench.lan import protocol
from ispbench.lan.client import LanSpeed, Partner, PartnerEcho, connect, discover
from ispbench.lan.measure import LanRunner
from ispbench.lan.protocol import LanError, WrongCodeError
from ispbench.lan.server import MAX_WRONG_CODES, LanServer, is_local
from ispbench.runner.profiles import PROFILES
from ispbench.services import measured
from ispbench.simnet import SimConfig, SimNetwork
from ispbench.storage import Database
from ispbench.targets import PARTNER, Catalog
from tests.factories import make_scenario

HOME = "127.0.0.1"


@asynccontextmanager
async def serving(**options: Any) -> AsyncIterator[tuple[LanServer, Partner, list[dict[str, Any]]]]:
    events: list[dict[str, Any]] = []
    server = LanServer(
        host=HOME, port=0, discovery_port=0, medium="ethernet", sink=events.append, **options
    )
    task = asyncio.create_task(server.run())
    while not events:
        await asyncio.sleep(0.005)
    try:
        yield server, Partner(HOME, server.port, medium="ethernet"), events
    finally:
        server.stopped.set()
        await task


def run(work: Callable[[], Awaitable[Any]]) -> Any:
    async def limited() -> Any:
        async with asyncio.timeout(20):
            return await work()

    return asyncio.run(limited())


def test_a_wrong_code_is_refused_and_too_many_turn_it_off() -> None:
    async def work() -> list[dict[str, Any]]:
        async with serving(code="482913") as (server, partner, events):
            for _ in range(MAX_WRONG_CODES):
                with pytest.raises(WrongCodeError, match="código"):
                    async with connect(partner, "000000", "echo"):
                        pass
            assert server.stopped.is_set()
            return events

    events = run(work)
    assert [e["event"] for e in events].count("wrong_code") == MAX_WRONG_CODES
    assert events[-1] == {"event": "stopped", "reason": "wrong_codes"}


def test_the_code_never_travels() -> None:
    """What a third computer could see: the greeting and the proofs."""

    async def work() -> bytes:
        seen = bytearray()

        async def spy(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
            await protocol.send(writer, {"app": "ispbench", "protocol": 1, "nonce": "ab"})
            seen.extend(await reader.readline())
            writer.close()

        async with await asyncio.start_server(spy, HOME, 0) as server:
            port = server.sockets[0].getsockname()[1]
            with pytest.raises(LanError):
                async with connect(Partner(HOME, port), "482913", "echo"):
                    pass
        return bytes(seen)

    sent = run(work)
    assert b"482913" not in sent and b"proof" in sent


def test_a_server_that_does_not_know_the_code_is_not_trusted() -> None:
    async def work() -> None:
        async def impostor(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
            await protocol.send(writer, {"app": "ispbench", "protocol": 1, "nonce": "ab"})
            await reader.readline()
            await protocol.send(writer, {"ok": True, "proof": "0" * 64})
            writer.close()

        async with await asyncio.start_server(impostor, HOME, 0) as server:
            port = server.sockets[0].getsockname()[1]
            with pytest.raises(WrongCodeError, match="não provou"):
                async with connect(Partner(HOME, port), "482913", "echo"):
                    pass

    run(work)


@pytest.mark.parametrize("greeting", [b"HTTP/1.1 400 Bad Request\r\n", b"[]\n", b"x" * 9000, b""])
def test_other_programs_on_the_port_are_told_apart(greeting: bytes) -> None:
    async def work() -> None:
        async def other(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
            writer.write(greeting)
            writer.close()

        async with await asyncio.start_server(other, HOME, 0) as server:
            port = server.sockets[0].getsockname()[1]
            with pytest.raises(LanError):
                async with connect(Partner(HOME, port), "482913", "echo"):
                    pass

    run(work)


def test_only_the_home_network() -> None:
    for address in ("192.168.0.10", "10.0.0.3", "127.0.0.1", "fe80::1%eth0", "::ffff:10.0.0.3"):
        assert is_local(address), address
    for address in ("8.8.8.8", "2001:4860:4860::8888", "::ffff:8.8.8.8"):
        assert not is_local(address), address
    with pytest.raises(LanError, match="internet"):

        async def work() -> None:
            async with connect(Partner("8.8.8.8"), "482913", "echo"):
                pass

        run(work)


def test_partners_are_found_and_the_forgotten_turn_off() -> None:
    async def work() -> tuple[list[Partner], list[dict[str, Any]]]:
        async with serving(idle_s=0.2) as (server, _, events):
            assert server._discovery is not None
            port = server._discovery.get_extra_info("sockname")[1]
            found = await discover(0.2, [HOME], port)
            async with asyncio.timeout(5):
                await server.stopped.wait()
            return found, events

    found, events = run(work)
    assert [(p.address, p.medium) for p in found] == [(HOME, "ethernet")]
    assert found[0].port > 0 and found[0].name
    assert events[-1] == {"event": "stopped", "reason": "idle"}


def test_a_whole_run_against_the_partner(tmp_path: Path) -> None:
    async def work() -> Any:
        async with serving() as (server, partner, events):
            echo = PartnerEcho(partner, server.code)
            await echo.open()
            kit = SimNetwork(SimConfig(medium=Medium.WIFI)).toolkit()
            kit.speed = LanSpeed(partner, server.code)
            kit.catalog = Catalog(version=1, targets=())
            spec = replace(
                PROFILES[Profile.LAN].scaled(0.06), speed_s=0.8, warmup_s=0.1, sample_interval_s=0.1
            )
            runner = LanRunner(kit, spec, make_scenario(), echo=echo, local_tz="America/Sao_Paulo")
            bundle = await runner.run()
            await echo.close()
            return bundle, events

    bundle, events = run(work)
    assert bundle.run.status is RunStatus.OK
    assert bundle.run.profile is Profile.LAN
    assert "no_network" not in bundle.run.flags
    for direction in Direction:
        test = next(t for t in bundle.throughput if t.direction is direction)
        assert (test.kind, test.status) == (ThroughputKind.LAN, ResultStatus.OK), test.error
        assert test.mbps_p50 is not None and test.mbps_p50 > 50
    found = run_metrics(bundle)
    assert found.lan_download_mbps is not None and found.lan_upload_mbps is not None
    assert found.download_mbps is None and found.latency_ms is None  # not the internet's
    assert found.partner_ms is not None and found.partner_ms < 50
    assert found.outages == 0
    # Nothing that names the other computer is kept.
    kept = json.dumps([repr(t) for t in bundle.throughput]) + repr(bundle.latency)
    assert HOME not in kept
    series = [s for s in bundle.latency if s.target_id == PARTNER]
    assert {str(s.phase) for s in series} == {"idle", "download", "upload"}
    assert events[1]["event"] == "client"

    with Database.open(tmp_path / "a.db") as db:
        scenario = make_scenario(id=bundle.run.scenario_id)
        db.scenarios.add(scenario)
        db.runs.add(bundle)
        assert measured(db) == []  # not in the verdicts about the internet
        assert len(measured(db, lan=True)) == 1


def test_a_partner_that_leaves_is_a_failed_test(tmp_path: Path) -> None:
    async def work() -> Any:
        async with serving() as (server, partner, _):
            echo = PartnerEcho(partner, server.code)
            await echo.open()
            kit = SimNetwork().toolkit()
            kit.speed = LanSpeed(partner, server.code)
            kit.catalog = Catalog(version=1, targets=())
            await server.close()
            spec = PROFILES[Profile.LAN].scaled(0.02)
            bundle = await LanRunner(kit, spec, make_scenario(), echo=echo).run()
            await echo.close()
            return bundle

    bundle = run(work)
    assert bundle.run.status is RunStatus.FAILED
    assert "no_network" not in bundle.run.flags
    assert all(t.status is ResultStatus.FAILED and t.error for t in bundle.throughput)


def test_the_comparison_leads_with_the_home_network() -> None:
    from dataclasses import replace

    from tests.unit.test_stats_and_analysis import series

    a = [replace(m, lan_download_mbps=400.0 + i) for i, m in enumerate(series(6))]
    b = [replace(m, lan_download_mbps=900.0 + i) for i, m in enumerate(series(6))]
    result = compare(a, b)
    assert result.metrics[0].metric == "lan_download_mbps"
    assert str(result.metrics[0].outcome) == "b_better"
    assert all(m.metric != "lan_download_mbps" for m in compare(a, series(6)).metrics)


@pytest.mark.parametrize(
    ("options", "message"),
    [
        (["--code", "123"], "6 números"),
        (["--code", "482913", "--partner", "127.0.0.1:1"], "não consegui falar"),
        (["--code", "482913", "--partner", "casa:abc"], "não é um endereço"),
    ],
)
def test_mistakes_are_explained(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], options: list[str], message: str
) -> None:
    db = str(tmp_path / "a.db")
    fast = ["--simulate", "--time-scale", "0.01", "--progress", "none", "--db", db]
    assert main(["run", "--profile", "lan", *options, *fast]) == 5
    assert message in " ".join(capsys.readouterr().err.split())
