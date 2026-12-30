"""The config file the app writes, and what the screens ask of the data."""

from __future__ import annotations

import tomllib
from datetime import date, datetime
from pathlib import Path
from zoneinfo import ZoneInfo

from ispbench import config, services
from ispbench.analysis.metrics import RunMetrics
from ispbench.analysis.verdicts import Level, Verdict, builtin_thresholds
from ispbench.domain import Medium, WifiStandard
from ispbench.netinfo import NetContext, WifiInfo
from ispbench.storage import Database
from tests.factories import make_run, make_scenario

ZONE = ZoneInfo("America/Sao_Paulo")


def test_saving_keeps_what_this_version_does_not_know(tmp_path: Path) -> None:
    path = tmp_path / "config.toml"
    path.write_text(
        '[general]\nlanguage = "en"\nfuture = "x"\n\n[plugins.zoom]\nkey = [1, 2]\n',
        encoding="utf-8",
    )
    settings = config.load(path)
    assert settings.language == "en"
    config.save(settings.with_(onboarded=True, active_scenario="abc", profile="standard"), path)
    data = tomllib.loads(path.read_text(encoding="utf-8"))
    assert data["general"]["future"] == "x"
    assert data["plugins"]["zoom"]["key"] == [1, 2]
    again = config.load(path)
    assert again.onboarded
    assert again.active_scenario == "abc"
    assert again.profile == "standard"
    config.save(again.with_(active_scenario=None), path)
    assert config.load(path).active_scenario is None


def test_bad_values_fall_back(tmp_path: Path) -> None:
    path = tmp_path / "config.toml"
    path.write_text(
        '[general]\ntheme = "neon"\n[app]\nprofile = "forever"\n[export]\ntrim_route_hops = "x"\n',
        encoding="utf-8",
    )
    settings = config.load(path)
    assert settings.theme == "system"
    assert settings.profile == "quick"
    assert settings.trim_route_hops == 2


def test_how_the_plan_was_left(tmp_path: Path) -> None:
    path = tmp_path / "config.toml"
    mine = config.load(path).with_(
        map_show="names,size=1.25", plan_show="measures", plan_wheel="pan", plan_letters=False,
        plan_step=50, plan_magnet=False, plan_square=False,
    )  # fmt: skip
    config.save(mine, path)
    assert config.load(path) == mine
    path.write_text('[plan]\nwheel = "fly"\nstep = -7\n', encoding="utf-8")
    again = config.load(path)
    assert (again.plan_wheel, again.plan_step, again.plan_letters) == ("auto", -1, True)


def test_dumps_escapes_strings() -> None:
    text = config.dumps({"a": {'b"c': 'quote " and \\ back', "n": 1.5, "t": True}})
    assert tomllib.loads(text) == {"a": {'b"c': 'quote " and \\ back', "n": 1.5, "t": True}}


def test_suggested_titles() -> None:
    title = services.suggest_title(
        isp="Claro",
        plan_down_mbps=500,
        medium=Medium.WIFI,
        standard=WifiStandard.WIFI6,
        location="Sala",
    )
    assert title == "Claro · Wi-Fi 6 · Sala"
    assert services.suggest_title(isp="Claro", plan_down_mbps=500, medium=Medium.ANY) == (
        "Claro 500 Mega"
    )
    assert services.suggest_title(isp=None, plan_down_mbps=None, medium=Medium.ETHERNET) == "Cabo"
    assert (
        services.suggest_title(isp="", plan_down_mbps=None, medium=Medium.OTHER) == "Minha internet"
    )


def test_connection_sentence() -> None:
    wifi = NetContext(
        os="x", interface="wlan0", iface_kind=Medium.WIFI,
        wifi=WifiInfo(standard=WifiStandard.WIFI6, freq_mhz=5180, rssi_dbm=-58.0),
    )  # fmt: skip
    assert services.connection_sentence(wifi) == "Você está no Wi-Fi 6 (5 GHz), sinal bom."
    cable = NetContext(os="x", interface="eth0", iface_kind=Medium.ETHERNET, link_mbps=1000.0)
    assert services.connection_sentence(cable) == "Você está no cabo, a 1.000 Mbps."
    assert "Não encontrei" in services.connection_sentence(NetContext(os="x"))


def test_signal_words() -> None:
    assert services.signal_word(-50) == "excelente"
    assert services.signal_word(-60) == "bom"
    assert services.signal_word(-72) == "fraco"
    assert services.signal_word(-85) == "muito fraco"
    assert services.signal_word(None) is None


def metrics(day: int, hour: int, download: float | None, latency: float = 20.0) -> RunMetrics:
    moment = datetime(2026, 12, day, hour, tzinfo=ZONE)
    return RunMetrics(
        run_id=f"{day}-{hour}",
        scenario_id="s",
        started_at=moment.isoformat(),
        local_time=moment,
        method_version=1,
        download_mbps=download,
        latency_ms=latency,
    )


def test_daily_keeps_days_without_runs() -> None:
    days = services.daily(
        [metrics(17, 9, 100.0), metrics(17, 21, 300.0), metrics(15, 9, None)],
        days=4,
        today=date(2026, 12, 17),
    )
    assert [d.day.day for d in days] == [14, 15, 16, 17]
    assert [d.runs for d in days] == [0, 1, 0, 2]
    assert days[3].download_mbps == 200.0
    assert (days[3].download_low, days[3].download_high) == (100.0, 300.0)
    assert days[1].download_mbps is None  # a run without download is not a zero


def test_week_cells_against_the_plan() -> None:
    cells, reference = services.week_cells(
        [metrics(14, 20, 250.0), metrics(14, 20, 150.0), metrics(15, 9, 600.0)], 500.0
    )
    assert reference == 500.0
    assert cells[(0, 20)] == (0.4, 2)  # Monday 20h: median 200 of 500
    assert cells[(1, 9)] == (1.0, 1)  # above the plan counts as full


def test_summary_sentence() -> None:
    rules = builtin_thresholds().uses

    def verdict(index: int, level: Level | None) -> Verdict:
        return Verdict(rule=rules[index], level=level, results=(), runs=10, enough_data=True)

    assert services.summary_sentence([verdict(0, Level.GREAT), verdict(1, Level.GOOD)]) == (
        "Sua conexão está boa para tudo."
    )
    sentence = services.summary_sentence([verdict(0, Level.GREAT), verdict(3, Level.FAIR)])
    assert sentence == "Sua conexão está boa para quase tudo, exceto jogos online."
    assert "faltaram dados" in services.summary_sentence([verdict(0, None)])
    # What nobody measured is said, never vouched for.
    partial = services.summary_sentence([verdict(0, Level.GREAT), verdict(1, None)])
    assert "para tudo" not in partial
    assert "boa para navegação" in partial
    assert "Faltaram dados para avaliar vídeo em 4K" in partial


def test_scenario_infos_and_notes(db: Database) -> None:
    scenario = make_scenario()
    db.scenarios.add(scenario)
    from ispbench.domain import RunBundle

    run = make_run(scenario.id)
    db.runs.add(RunBundle(run=run))
    info = services.scenario_infos(db)[0]
    assert info.runs == 1
    assert info.last_at is not None
    db.runs.set_notes(run.id, "  Depois da troca  ", "chuva")
    saved = db.runs.get(run.id)
    assert saved is not None
    assert saved.title == "Depois da troca"
    assert saved.notes == "chuva"
    db.runs.set_notes(run.id, "", "")
    saved = db.runs.get(run.id)
    assert saved is not None
    assert saved.title is None
