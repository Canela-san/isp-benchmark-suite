"""Which connection a measurement goes through, when the computer has more than one."""

from __future__ import annotations

from collections.abc import Sequence

from ispbench.domain import Medium, Scenario
from ispbench.egress import Link, can_choose
from ispbench.i18n import tr

AUTO = "auto"
"""The one the scenario is about, or else the one the system prefers."""
ALL = "all"
"""Every one that is connected, one after the other."""

_WORDS = {
    "cabo": Medium.ETHERNET,
    "cable": Medium.ETHERNET,
    "ethernet": Medium.ETHERNET,
    "wifi": Medium.WIFI,
    "wi-fi": Medium.WIFI,
    "celular": Medium.CELLULAR,
    "cellular": Medium.CELLULAR,
}


class NoSuchConnectionError(Exception):
    """The chosen connection cannot be used now. The message is for the person."""


def pick(links: Sequence[Link], scenario: Scenario, via: str = AUTO) -> list[Link | None]:
    """The connections to measure, in order. ``None`` is the one the system picks by itself: with
    a single connection nothing has to be forced, and a VPN stays in the way as it always was."""
    wanted = via.strip().casefold()
    declared = scenario.medium if scenario.only_one_medium else None
    if wanted == ALL:
        if declared is not None and any(link.medium is not declared for link in links):
            raise NoSuchConnectionError(
                tr(
                    "este cenário é de uma conexão só. Para guardar várias nele: ispbench scenario "
                    "edit CENÁRIO --medium any"
                )
            )
        usable = [link for link in links if can_choose(link)]
        return list(usable) if len(usable) > 1 else [None]
    if wanted in ("", AUTO):
        if len(links) < 2 or declared is None or links[0].medium is declared:
            return [None]
        other = next((x for x in links if x.medium is declared and can_choose(x)), None)
        return [other]
    medium = _WORDS.get(wanted)
    found = next((x for x in links if x.interface.casefold() == wanted or x.medium is medium), None)
    if found is None:
        here = ", ".join(x.interface for x in links) or tr("nenhuma")
        raise NoSuchConnectionError(
            tr("não há conexão “{via}” ligada agora. Ligadas: {here}").format(via=via, here=here)
        )
    if len(links) == 1:
        return [None]
    if not can_choose(found):
        raise NoSuchConnectionError(
            tr("este sistema não deixa escolher a conexão {interface}").format(
                interface=found.interface
            )
        )
    return [found]


__all__ = ["ALL", "AUTO", "NoSuchConnectionError", "pick"]
