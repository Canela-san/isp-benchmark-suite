"""Whether the ISP gets in the way, with a made-up internet."""

from __future__ import annotations

import asyncio
from datetime import date, timedelta

import pytest

from ispbench.analysis.paths import Trip, block, way
from ispbench.tools import interference as look

FIRST = date(2026, 12, 1)


def dns(*, invents: bool = False, caught: bool = False, public: bool = True) -> look.Ask:
    async def ask(server: str, name: str, kind: str) -> tuple[int | None, list[str]]:
        del kind
        if server == look.NOBODY:
            return (0, ["203.0.113.1"]) if caught else (None, [])
        if server == look.PUBLIC_DNS and not public:
            return None, []
        if name.startswith("ispbench-"):
            return (0, ["203.0.113.1"]) if invents else (3, [])
        return 0, ["203.0.113.9"]

    return ask


@pytest.mark.parametrize(("asker", "titles"), [
    (dns(), ["O DNS é honesto", "Dá para usar outro DNS"]),
    (dns(invents=True), ["O DNS inventa endereços", "Dá para usar outro DNS"]),
    (dns(caught=True), ["Alguém responde pelos outros DNS", "O DNS é honesto"]),
    (dns(public=False), ["Outros DNS não respondem", "O DNS é honesto"]),
])  # fmt: skip
def test_the_dns(asker: look.Ask, titles: list[str]) -> None:
    found = asyncio.run(look.check_dns("192.0.2.1", asker))
    assert [f.title for f in look.findings({"dns": found})] == titles


def test_a_dns_that_does_not_answer_is_not_judged() -> None:
    async def silence(*_: str) -> tuple[int | None, list[str]]:
        return None, []

    assert asyncio.run(look.check_dns("192.0.2.1", silence))["invents"] is None
    assert asyncio.run(look.check_dns(None, dns()))["invents"] is None


def test_ipv6_and_the_ports() -> None:
    def connects(*closed: int):  # type: ignore[no-untyped-def]
        async def connect(address: str, port: int) -> bool | None:
            return port not in closed and not (address == look.V6 and 6 in closed)

        return connect

    async def resolve(host: str) -> list[str]:
        return [] if host == "github.com" else ["203.0.113.5"]

    assert asyncio.run(look.check_ipv6(False, connects())) == "none"
    assert asyncio.run(look.check_ipv6(True, connects())) == "works"
    assert asyncio.run(look.check_ipv6(True, connects(6))) == "broken"
    ports = asyncio.run(look.check_ports(resolve, connects(25, 993)))
    assert ports == {"25": False, "587": True, "993": False, "22": None, "853": True, "443": True}
    found = {f.key: f for f in look.findings({"ports": ports, "ipv6": "broken"})}
    assert "993" in found["ports"].text and "(25)" not in found["ports"].text
    assert found["ports"].level == "bad" and found["port25"].level == "note"
    assert found["ipv6"].level == "bad"
    fine = {f.key: f.level for f in look.findings({"ports": {"25": False, "443": True}})}
    assert fine["ports"] == "ok" and fine["port25"] == "note"  # as almost every home of Brazil


def test_the_networks_on_the_way() -> None:
    asked: list[str] = []

    async def ask(_: str, name: str, kind: str) -> tuple[int | None, list[str]]:
        assert kind == "TXT"
        asked.append(name)
        known = {
            "1.0.1.8.origin.asn.cymru.com": "64500 | 8.1.0.0/16 | BR | lacnic |",
            "2.0.1.8.origin.asn.cymru.com": "64500 | 8.1.0.0/16 | BR | lacnic |",
            "8.8.8.8.origin.asn.cymru.com": "15169 | 8.8.8.0/24 | US | arin | 2023-12-28",
            "AS64500.asn.cymru.com": "64500 | BR | lacnic | 2010-01-01 | OP - Operadora A, BR",
            "AS15169.asn.cymru.com": "15169 | US | arin | 2000-03-30 | GOOGLE - Google LLC, US",
        }  # fmt: skip
        return (0, [known[name]]) if name in known else (3, [])

    hops = asyncio.run(look.networks(
        ["192.168.0.1", "10.1.1.1", "8.1.0.1", "8.1.0.2", "8.9.9.9", "8.8.8.8"], "x", ask
    ))  # fmt: skip
    assert hops == [look.Hop(64500, "Operadora A", "BR"), look.Hop(15169, "Google LLC", "US")]
    assert not any("168.192" in name or name.startswith("1.1.1.10") for name in asked)
    data = look.as_data({}, "none", {}, [("São Paulo", hops)])
    assert look.ways(data) == [("São Paulo", hops)] and "8.1.0" not in str(data)
    assert look.tidy("CLOUDFLARENET - Cloudflare, Inc., US") == "Cloudflare, Inc."


# --- the way over the days ------------------------------------------------------------------------


def trips(*routers: set[str], ms: float = 12.0, target: str = "valve-gru") -> list[Trip]:
    return [
        Trip(FIRST + timedelta(days=n), target, frozenset(r), ms) for n, r in enumerate(routers)
    ]


def test_when_the_way_changed() -> None:
    old, new = {"a", "b", "c"}, {"a", "x", "y", "z"}
    found = way("valve-gru", trips(old, old, old, old, new, new, new, new))
    assert found.changes == (date(2026, 12, 5),) and not found.around
    # Networks spread the load: some routers always differ.
    spread = [old | {f"d{n % 3}"} for n in range(10)]
    assert way("valve-gru", trips(*spread)).changes == ()
    # A single odd day is not a new way.
    assert way("valve-gru", trips(old, old, old, new, old, old, old)).changes == ()


def test_the_long_way_around() -> None:
    same = [{"a"}] * 3
    assert way("valve-gru", trips(*same, ms=130.0)).around
    assert not way("aws-us", trips(*same, ms=130.0)).around  # it is far away
    assert way("valve-gru", []).best_ms is None


def test_only_public_networks_are_looked_at() -> None:
    assert block("192.168.1.1") is None and block("100.64.3.2") is None
    assert (
        block("8.8.8.8") == "8.8.8.0/24" and block("2606:4700:4700::1111") == "2606:4700:4700::/48"
    )


def test_the_places_looked_for_are_of_the_catalog() -> None:
    from ispbench.cli.tools import WAYS
    from ispbench.targets import builtin_catalog

    assert all(builtin_catalog().get(target_id).hosts for _, target_id in WAYS)
