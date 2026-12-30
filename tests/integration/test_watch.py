"""The outage watch at work, with a clock that runs by itself: an hour takes a moment."""

from __future__ import annotations

import asyncio
import json
from collections.abc import Callable
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from ispbench.campaigns.schedule import SystemdScheduler
from ispbench.cli import main
from ispbench.cli import watch as commands
from ispbench.config import Config
from ispbench.domain import Medium, Place, RunBundle, RunPrivate, Scenario
from ispbench.domain.clock import parse_utc
from ispbench.egress import Link
from ispbench.netinfo import NetContext, WifiInfo
from ispbench.storage import Database
from ispbench.watch import state as state_module
from ispbench.watch.autostart import MemoryAutostart, SystemdWatch, WindowsWatch, run_arguments
from ispbench.watch.state import Status
from ispbench.watch.watcher import SERVERS, Watcher, World
from tests.factories import make_run, make_scenario

ROUTER = "192.168.0.1"
NOON = datetime(2026, 12, 14, 12).astimezone().timestamp()

Cut = tuple[float, float, str]
"""From, to (seconds) and what goes: ``isp``, ``router`` or ``wifi`` (off the network)."""


@dataclass
class FakeWorld:
    cuts: tuple[Cut, ...] = ()
    sleeps: tuple[tuple[float, float], ...] = ()
    """The computer is asleep from one second to the other."""
    network: Callable[[float], str] = lambda _: "Rede de casa"
    """The name of the Wi-Fi at each moment; empty for the cable."""
    port: tuple[tuple[float, float], ...] = ()
    """What the port of the cable says from each second on: ``(from, Mbps)``."""
    start: float = NOON
    now: float = 0.0
    asked: int = 0
    told: list[str] = field(default_factory=list)

    def gone(self, *kinds: str) -> bool:
        return any(a <= self.now < b and kind in kinds for a, b, kind in self.cuts)

    async def echo(self, address: str) -> bool:
        self.asked += 1
        if self.gone("wifi"):
            return False
        if address == ROUTER:
            return not self.gone("router")
        assert address in SERVERS
        return not self.gone("router", "isp")

    def links(self) -> list[Link]:
        if self.gone("wifi"):
            return []
        return [Link("x0", Medium.WIFI if self.network(self.now) else Medium.ETHERNET)]

    def context(self) -> NetContext:
        if self.gone("wifi"):
            return NetContext(os="x")
        ssid = self.network(self.now)
        return NetContext(
            os="x", interface="x0", gateway_v4=ROUTER,
            iface_kind=Medium.WIFI if ssid else Medium.ETHERNET,
            wifi=WifiInfo(ssid=ssid) if ssid else None,
        )  # fmt: skip

    async def sleep(self, seconds: float) -> None:
        self.now += seconds
        for start, end in self.sleeps:
            if start <= self.now < end:
                self.now = end
        await asyncio.sleep(0)

    def ports(self) -> dict[str, float]:
        said = [speed for since, speed in self.port if since <= self.now]
        return {"eth0": said[-1]} if said else {}

    def world(self) -> World:
        return World(
            echo=self.echo, context=self.context, links=self.links,
            wall=lambda: self.start + self.now, sleep=self.sleep, ports=self.ports,
            tell=lambda title, text: self.told.append(f"{title}. {text}"),
        )  # fmt: skip


@pytest.fixture
def home(tmp_path: Path) -> tuple[Path, Scenario]:
    path = tmp_path / "a.db"
    scenario = make_scenario(title="Casa", medium=Medium.ANY)
    with Database.open(path) as db:
        db.scenarios.add(scenario)
        run = make_run(scenario.id)
        db.runs.add(RunBundle(run=run, private=RunPrivate(run_id=run.id, ssid="Rede de casa")))
    return path, scenario


def watch(fake: FakeWorld, path: Path, seconds: float, *, config: Config | None = None) -> Watcher:
    settings = config or Config()
    watcher = Watcher(
        fake.world(), db_path=path, state_path=path.with_name("w.json"), settings=lambda: settings
    )

    async def go() -> None:
        stop = asyncio.Event()

        async def until() -> None:
            while fake.now < seconds:
                await asyncio.sleep(0)
            stop.set()

        await asyncio.gather(watcher.run(stop), until())

    asyncio.run(go())
    return watcher


def seen(path: Path, scenario: Scenario) -> list[tuple[int, int, Place]]:
    """``(start, end, where)`` of each outage, in seconds from noon."""
    with Database.open(path) as db:
        return [
            (
                round(parse_utc(o.started_at).timestamp() - NOON),
                round(parse_utc(o.ended_at or "").timestamp() - NOON),
                o.place,
            )
            for o in reversed(db.outages.list(scenario.id))
        ]


def spans(path: Path, scenario: Scenario) -> list[tuple[int, int]]:
    with Database.open(path) as db:
        return [
            (
                round(parse_utc(s.started_at).timestamp() - NOON),
                round(parse_utc(s.ended_at).timestamp() - NOON),
            )
            for s in db.outages.spans(scenario.id)
        ]


def test_an_hour_with_three_outages(home: tuple[Path, Scenario]) -> None:
    path, scenario = home
    fake = FakeWorld(cuts=((600, 605, "isp"), (1200, 1290, "router"), (2000, 2060, "wifi")))
    watch(fake, path, 3600)
    found = seen(path, scenario)
    assert [place for *_, place in found] == [Place.ISP, Place.HOME, Place.HOME]
    for (start, end, _), (begin, finish, _) in zip(found, fake.cuts, strict=True):
        assert abs(start - begin) <= 1 and abs(end - finish) <= 1
    [(start, end)] = spans(path, scenario)
    assert start == 0 and end >= 3590
    # One probe a second to the internet and one to the router, and a little more when in doubt.
    assert fake.asked <= 3600 * 2 + 2 * (5 + 90 + 60) + 20


def test_long_ones_are_told_and_short_ones_are_not(home: tuple[Path, Scenario]) -> None:
    path, _ = home
    fake = FakeWorld(cuts=((100, 110, "isp"), (300, 480, "isp")))
    watch(fake, path, 900)
    assert fake.told == [
        "A internet caiu às 12:05. O roteador responde: a queda é da operadora ou da linha.",
        "A internet voltou. Ficou 3 min fora, das 12:05 às 12:08.",
    ]


def test_the_cable_that_goes_to_a_hundred(home: tuple[Path, Scenario]) -> None:
    path, scenario = home
    port = ((0.0, 1000.0), (600.0, 0.0), (604.0, 100.0), (1800.0, 0.0), (1804.0, 1000.0),
            (2400.0, 0.0), (2408.0, 1000.0))  # fmt: skip
    fake = FakeWorld(network=lambda _: "", port=port)
    watch(fake, path, 3600, config=Config(watch_scenario=scenario.id))
    with Database.open(path) as db:
        loose, slow = db.ports.list(scenario.id)
        seconds = [parse_utc(t or "").timestamp() - NOON for t in (slow.started_at, slow.ended_at)]
        assert seconds == pytest.approx([604, 1804], abs=2)
        assert (slow.before_mbps, slow.after_mbps, loose.after_mbps) == (1000, 100, 0)
        assert not db.ports.still_down()
    (told,) = fake.told  # once, and not for the plug that lost contact for a moment
    assert told.startswith("O cabo caiu para 100 Mbps. A porta de rede estava a 1 Gbps")


def test_a_drop_of_the_cable_ends_when_nobody_is_looking(home: tuple[Path, Scenario]) -> None:
    path, scenario = home
    fake = FakeWorld(network=lambda _: "", port=((0.0, 1000.0), (600.0, 100.0)))
    settings = Config(watch_scenario=scenario.id, watch_notify="none")
    watch(fake, path, 900, config=settings)
    with Database.open(path) as db:
        (slow,) = db.ports.list(scenario.id)
        assert slow.ended_at is not None and not fake.told
        assert parse_utc(slow.ended_at).timestamp() - NOON == pytest.approx(900, abs=5)


def test_nobody_is_woken_up(home: tuple[Path, Scenario]) -> None:
    path, scenario = home
    night = FakeWorld(cuts=((300, 480, "isp"),), start=NOON + 14 * 3600)
    watch(night, path, 900)
    assert night.told == []
    with Database.open(path) as db:
        assert len(db.outages.list(scenario.id)) == 1  # written down all the same


def test_one_summary_a_day(home: tuple[Path, Scenario]) -> None:
    path, _ = home
    before = FakeWorld(cuts=((300, 480, "isp"), (600, 630, "isp")), start=NOON - 5 * 3600)
    # From 7:00 on; the summary of the day before was already told.
    yesterday = datetime.fromtimestamp(before.start, UTC).astimezone().date() - timedelta(days=1)
    state_module.write(
        state_module.State(Status.OK, before.start - 60, summary_on=yesterday.isoformat()),
        path.with_name("w.json"),
    )
    watch(before, path, 4500, config=Config(watch_notify="daily"))
    assert before.told == ["2 quedas desde ontem. A internet ficou 3 min 30 s fora, ao todo."]


def test_sleeping_and_waking_up_at_home(home: tuple[Path, Scenario]) -> None:
    path, scenario = home
    fake = FakeWorld(sleeps=((1000, 20_000),), cuts=((20_000, 20_025, "wifi"),))
    watch(fake, path, 21_000)
    assert seen(path, scenario) == []
    first, second = spans(path, scenario)
    assert abs(first[1] - 1000) <= 2 and abs(second[0] - 20_000) <= 2


def test_another_network_is_not_this_scenario(home: tuple[Path, Scenario]) -> None:
    """To the café and back: the time off the network is not an outage, nor is the café watched."""
    path, scenario = home
    fake = FakeWorld(
        cuts=((600, 700, "wifi"), (1000, 1100, "isp")),
        network=lambda t: "Rede de casa" if t < 600 or t >= 3000 else "Café",
    )
    watcher = watch(fake, path, 4000)
    assert seen(path, scenario) == []
    first, second = spans(path, scenario)
    assert abs(first[1] - 600) <= 5 and second[0] >= 3000
    assert watcher.here is not None


def test_taken_away_without_another_network(home: tuple[Path, Scenario]) -> None:
    path, scenario = home
    fake = FakeWorld(cuts=((600, 9000, "wifi"),))
    watch(fake, path, 8000)
    assert seen(path, scenario) == []
    assert spans(path, scenario) == [(0, 600)]


def test_the_wifi_takes_over_from_the_cable(home: tuple[Path, Scenario]) -> None:
    path, scenario = home
    fake = FakeWorld(network=lambda t: "" if t < 500 else "Rede de casa")
    watch(fake, path, 1000)
    with Database.open(path) as db:
        assert [s.medium for s in db.outages.spans(scenario.id)] == [Medium.ETHERNET, Medium.WIFI]
    assert seen(path, scenario) == []


def test_another_house_measured_before_is_recognized(home: tuple[Path, Scenario]) -> None:
    path, scenario = home
    friend = make_scenario(title="Casa do amigo", medium=Medium.ANY)
    with Database.open(path) as db:
        db.scenarios.add(friend)
        run = make_run(friend.id)
        db.runs.add(RunBundle(run=run, private=RunPrivate(run_id=run.id, ssid="Rede do amigo")))
    fake = FakeWorld(cuts=((300, 330, "isp"),), network=lambda _: "Rede do amigo")
    watch(fake, path, 600, config=Config(watch_scenario=scenario.id))
    assert spans(path, scenario) == [] and len(seen(path, friend)) == 1


def test_killed_in_the_middle_of_an_outage(home: tuple[Path, Scenario]) -> None:
    """The power goes: the next watch closes what was left open, where the last one looked."""
    path, scenario = home
    fake = FakeWorld(cuts=((300, 9000, "isp"),))
    watcher = watch(fake, path, 400)
    with Database.open(path) as db:
        [left] = db.outages.still_down()
        db.conn.execute("UPDATE watch_span SET ended_at = started_at")
    state = state_module.read(path.with_name("w.json"))
    assert state is not None and state.status is Status.DOWN and state.place == "isp"
    state_module.write(replace(state, span_id=spans_id(path, scenario)), path.with_name("w.json"))
    again = FakeWorld(start=NOON + 5000)
    watch(again, path, 60)
    with Database.open(path) as db:
        assert db.outages.still_down() == []
        [outage] = db.outages.list(scenario.id)
        assert outage.id == left.id and outage.ended_at is not None
        assert abs(parse_utc(outage.ended_at).timestamp() - NOON - 400) <= 35
    assert watcher.outage is not None


def spans_id(path: Path, scenario: Scenario) -> str:
    with Database.open(path) as db:
        return db.outages.spans(scenario.id)[0].id


def test_the_scenario_deleted_meanwhile(home: tuple[Path, Scenario]) -> None:
    path, scenario = home
    fake = FakeWorld(cuts=((300, 330, "isp"),))

    def network(t: float) -> str:
        if t > 200:
            with Database.open(path) as db:
                if db.scenarios.get(scenario.id) is not None:
                    db.scenarios.delete(scenario.id)
        return "Rede de casa"

    fake.network = network
    watcher = watch(fake, path, 600)
    assert watcher.here is None
    state = state_module.read(path.with_name("w.json"))
    assert state is not None and state.status is Status.ELSEWHERE


# --- kept running by the system -------------------------------------------------------------------


def test_the_service_of_systemd(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    import subprocess

    calls: list[str] = []

    def run(argv: object) -> subprocess.CompletedProcess[str]:
        calls.append(" ".join(argv))  # type: ignore[arg-type]
        return subprocess.CompletedProcess([], 0, "", "")

    monkeypatch.delenv("ISPBENCH_DATA_DIR", raising=False)
    found = SystemdWatch(SystemdScheduler(tmp_path, run))
    assert not found.installed()
    found.install(run_arguments())
    text = found.path.read_text(encoding="utf-8")
    assert '"watch" "run"' in text and "Restart=on-failure" in text
    assert "WantedBy=default.target" in text
    assert calls[-1] == "systemctl --user restart ispbench-watch.service"
    assert found.installed()
    found.remove()
    assert not found.installed() and "systemctl --user disable --now" in calls[-2]


def test_the_task_of_windows() -> None:
    import xml.etree.ElementTree as ET

    xml = WindowsWatch.task_xml(
        type("W", (), {"user": "PC\\ana & leo"})(), ["C:\\Program Files\\i.exe", "--watch", "run"]
    )
    space = "{http://schemas.microsoft.com/windows/2004/02/mit/task}"
    root = ET.fromstring(xml.partition("?>")[2])  # noqa: S314 - our own text
    assert root.find(f".//{space}LogonTrigger/{space}UserId").text == "PC\\ana & leo"  # type: ignore[union-attr]
    assert root.find(f".//{space}ExecutionTimeLimit").text == "PT0S"  # type: ignore[union-attr]
    assert root.find(f".//{space}Arguments").text == "--watch run"  # type: ignore[union-attr]


def test_from_the_command_line(
    home: tuple[Path, Scenario], monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    path, _ = home
    found = MemoryAutostart()
    monkeypatch.setattr(commands, "system_autostart", lambda: found)
    db = ["--db", str(path)]
    assert main(["watch"]) == 0 and "desligado" in capsys.readouterr().out
    assert main(["watch", "on", "Casa", *db]) == 0
    assert found.arguments is not None and found.arguments[0] == "run"
    assert "--db" in found.arguments
    assert main(["watch", "list", *db]) == 0 and "ainda não viu nada" in capsys.readouterr().out
    now = datetime.now(UTC).timestamp()
    fake = FakeWorld(cuts=((600, 660, "isp"), (900, 930, "router")), start=now - 3700)
    watch(fake, path, 3600)
    assert main(["watch", "list", *db]) == 0
    out = capsys.readouterr().out
    assert "98,3" in out and "2 quedas: 1 da operadora, 1 do Wi-Fi ou do roteador" in out
    assert main(["watch", "list", "--json", *db]) == 0
    data = json.loads(capsys.readouterr().out)
    assert [o["place"] for o in data["outages"]] == ["home", "isp"]
    assert data["down_s"] == pytest.approx(90, abs=3)
    assert main(["watch", "off"]) == 0 and not found.installed()
