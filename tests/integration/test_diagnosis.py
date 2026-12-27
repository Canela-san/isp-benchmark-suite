"""The guided diagnosis against the simulated network: each ready-made network has one culprit
(docs/plano/11-expansao.md, 11.3, tested "com os cenários da rede simulada")."""

from __future__ import annotations

import asyncio

import pytest

from ispbench.analysis.diagnosis import VERSION, Culprit, Diagnosis, diagnose
from ispbench.analysis.metrics import run_metrics
from ispbench.domain import Medium, Profile
from ispbench.runner.core import Runner
from ispbench.runner.profiles import PROFILES
from ispbench.simnet import PRESETS, SimConfig, SimNetwork
from tests.factories import make_scenario

QUICK = PROFILES[Profile.QUICK].scaled(0.05)


async def diagnosis_of(preset: str, plan: float | None = 300.0) -> Diagnosis:
    network = SimNetwork(PRESETS[preset]())
    runner = Runner(
        network.toolkit(), QUICK, make_scenario(medium=Medium.WIFI), local_tz="America/Sao_Paulo"
    )
    bundle = await runner.run()
    found = diagnose(bundle, run_metrics(bundle), plan_down_mbps=plan)
    assert found.version == VERSION
    assert found.suggestions, "every diagnosis says what to do"
    return found


CASES = [
    # network, plan in Mbps, culprit
    ("good", 300.0, Culprit.NONE),
    ("weak-wifi", 300.0, Culprit.WIFI),
    ("isp", 300.0, Culprit.ISP),
    ("dns", 300.0, Culprit.DNS),
    ("dns-new", 300.0, Culprit.DNS),
    ("bufferbloat", 300.0, Culprit.BUFFERBLOAT),
    ("background", 300.0, Culprit.BACKGROUND),
    ("offline", 300.0, Culprit.OFFLINE),
    ("isp-down", 300.0, Culprit.NO_INTERNET),
    ("slow-cable", 500.0, Culprit.SLOW_CABLE),
    ("good", 2000.0, Culprit.BELOW_PLAN),
]


@pytest.mark.parametrize("part", [CASES[0::3], CASES[1::3], CASES[2::3]], ids=["1", "2", "3"])
def test_each_network_has_its_culprit(part: list[tuple[str, float, Culprit]]) -> None:
    """Three networks at a time: a run mostly waits, so they cost the time of one."""

    async def together() -> list[Diagnosis]:
        return await asyncio.gather(*(diagnosis_of(name, plan) for name, plan, _ in part))

    for (name, _, culprit), found in zip(part, asyncio.run(together()), strict=True):
        assert found.culprit is culprit, (name, found.title)
        if culprit is Culprit.SLOW_CABLE:
            assert found.sure  # the plan is faster than the cable could ever carry
        if culprit is Culprit.BELOW_PLAN:
            assert "abaixo do plano" in found.title
        if culprit is Culprit.ISP and not found.sure:
            assert "provavelmente" in found.title


def test_a_failed_speed_test_is_not_called_good() -> None:
    network = SimNetwork(SimConfig(speed_available=False))
    runner = Runner(network.toolkit(), QUICK, make_scenario(), local_tz="America/Sao_Paulo")
    bundle = asyncio.run(runner.run())
    found = diagnose(bundle, run_metrics(bundle))
    assert found.culprit is Culprit.NO_SPEED
    assert not found.good
