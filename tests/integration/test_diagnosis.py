"""The guided diagnosis against the simulated network: each ready-made network has one culprit
(docs/plano/11-expansao.md, 11.3, tested "com os cenários da rede simulada")."""

from __future__ import annotations

import asyncio

import pytest

from ispbench.analysis.diagnosis import VERSION, Culprit, diagnose
from ispbench.analysis.metrics import run_metrics
from ispbench.domain import Medium, Profile
from ispbench.runner.core import Runner
from ispbench.runner.profiles import PROFILES
from ispbench.simnet import PRESETS, SimNetwork
from tests.factories import make_scenario

QUICK = PROFILES[Profile.QUICK].scaled(0.05)


def diagnosis_of(preset: str, plan: float | None = 300.0) -> tuple[Culprit, bool, str]:
    network = SimNetwork(PRESETS[preset]())
    runner = Runner(
        network.toolkit(), QUICK, make_scenario(medium=Medium.WIFI), local_tz="America/Sao_Paulo"
    )
    bundle = asyncio.run(runner.run())
    result = diagnose(bundle, run_metrics(bundle), plan_down_mbps=plan)
    assert result.version == VERSION
    assert result.suggestions, "every diagnosis says what to do"
    return result.culprit, result.sure, result.title


@pytest.mark.parametrize(
    ("preset", "culprit"),
    [
        ("good", Culprit.NONE),
        ("weak-wifi", Culprit.WIFI),
        ("isp", Culprit.ISP),
        ("dns", Culprit.DNS),
        ("bufferbloat", Culprit.BUFFERBLOAT),
        ("background", Culprit.BACKGROUND),
        ("offline", Culprit.OFFLINE),
    ],
)
def test_each_network_has_its_culprit(preset: str, culprit: Culprit) -> None:
    found, _, title = diagnosis_of(preset)
    assert found is culprit, title


def test_a_slow_cable_is_named() -> None:
    found, sure, _ = diagnosis_of("slow-cable", plan=500.0)
    assert found is Culprit.SLOW_CABLE
    assert sure  # the plan is faster than the cable could ever carry


def test_weak_evidence_says_probably() -> None:
    found, sure, title = diagnosis_of("isp")
    assert found is Culprit.ISP
    if not sure:
        assert "provavelmente" in title


def test_speed_below_the_plan() -> None:
    found, _, title = diagnosis_of("good", plan=2000.0)
    assert found is Culprit.BELOW_PLAN
    assert "abaixo do plano" in title
