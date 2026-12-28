"""The guided comparison of two scenarios at home: rounds A, B, A, B... so the time of day weighs
the same on both, each on the connection its scenario says (docs/plano/03-metodologia.md, 3.7)."""

from __future__ import annotations

from ispbench.domain import Medium, Scenario
from ispbench.i18n import tr
from ispbench.labels import medium_text
from ispbench.netinfo import NetContext
from ispbench.services import band_text, connection_sentence

ROUNDS_EACH = 5
"""The least for a firm comparison: on the local network, ``analysis.compare.MIN_DAYS`` counts
runs."""


def rounds(first: Scenario, second: Scenario | None, each: int = ROUNDS_EACH) -> list[Scenario]:
    return [first] if second is None else [first, second] * each


def signature(scenario: Scenario) -> tuple[object, ...]:
    """What the computer can check by itself about where it is."""
    return (scenario.medium, scenario.wifi_band_ghz, scenario.wifi_standard)


def tells_apart(first: Scenario, second: Scenario) -> bool:
    """Whether the change from one to the other is visible to the computer. Two rooms on the same
    Wi-Fi are not: then the person says when it is done."""
    if not (first.only_one_medium and second.only_one_medium):
        return False  # one of them takes any connection: seeing one proves nothing
    return signature(first) != signature(second)


def connection_name(scenario: Scenario) -> str:
    """``Wi-Fi 6E (6 GHz)``, ``Cabo de rede``."""
    text = medium_text(scenario.medium, scenario.wifi_standard)
    if scenario.medium is Medium.WIFI and scenario.wifi_band_ghz:
        text += f" ({band_text(scenario.wifi_band_ghz)})"
    return text


def mismatch(scenario: Scenario, context: NetContext) -> str | None:
    """Why this is not the connection of the scenario, or ``None`` when it is (or cannot be
    told). A round measured on the wrong band is worse than none."""
    if not context.connected:
        return tr("Este computador está sem rede.")
    here = connection_sentence(context)
    kinds = (Medium.ETHERNET, Medium.WIFI, Medium.CELLULAR)
    both_known = scenario.medium in kinds and context.iface_kind in kinds
    if both_known and scenario.medium is not context.iface_kind:
        return here
    if scenario.medium is not Medium.WIFI or context.wifi is None:
        return None
    band, standard = context.wifi.band_ghz, context.wifi.standard
    if scenario.wifi_band_ghz and band and scenario.wifi_band_ghz != band:
        return here
    if scenario.wifi_standard and standard and scenario.wifi_standard is not standard:
        return here
    return None
