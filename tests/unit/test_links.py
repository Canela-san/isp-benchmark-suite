"""Which connections are on, and reading one of them when it is not the preferred one."""

from __future__ import annotations

import asyncio
import sys

import pytest

from ispbench import egress, netinfo
from ispbench.domain import Medium
from ispbench.egress import Link, through
from ispbench.probes import net, system_icmp

on_linux = pytest.mark.skipif(sys.platform != "linux", reason="reads Linux's own files")
on_windows = pytest.mark.skipif(sys.platform != "win32", reason="asks Windows")

KINDS = {"enp1s0": Medium.ETHERNET, "wlan0": Medium.WIFI, "docker0": Medium.OTHER}
ROUTES = [
    ("tun0", None, 50),
    ("enp1s0", "192.168.0.1", 100),
    ("wlan0", "192.168.1.1", 600),
    ("enp1s0", "192.168.0.2", 700),
    ("docker0", "172.17.0.1", 800),
]


def _hang_up(_: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
    writer.close()


@pytest.fixture
def two_cards(monkeypatch: pytest.MonkeyPatch) -> None:
    from ispbench.netinfo import linux

    monkeypatch.setattr(linux, "default_routes_v4", lambda: ROUTES)
    monkeypatch.setattr(linux, "iface_kind", lambda name: KINDS.get(name, Medium.OTHER))


@on_linux
def test_links_are_the_cards_with_a_way_out(two_cards: None) -> None:
    """Each once, the preferred first; not the VPN, that goes over them, nor a virtual bridge."""
    assert [(x.interface, x.medium) for x in netinfo.links()] == [
        ("enp1s0", Medium.ETHERNET),
        ("wlan0", Medium.WIFI),
    ]


@on_linux
def test_reading_the_card_that_is_not_the_preferred(
    two_cards: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    from ispbench.netinfo import linux

    monkeypatch.setattr(linux, "wifi_info", lambda name: None)
    monkeypatch.setattr(linux, "link_dns", lambda name: (f"dns of {name}",))
    found = netinfo.collect_all()
    assert [(c.interface, c.gateway_v4, c.dns_servers) for c in found] == [
        ("enp1s0", "192.168.0.1", ("dns of enp1s0",)),
        ("wlan0", "192.168.1.1", ("dns of wlan0",)),
    ]
    assert not any(c.vpn for c in found)  # what goes by a card goes around the VPN


@on_linux
@pytest.mark.parametrize(
    ("said", "servers"),
    [
        ("Link 3 (wlan0): 192.168.1.1 fe80::1%3 1.1.1.1#cloudflare-dns.com",
         ("192.168.1.1", "fe80::1", "1.1.1.1")),
        ("Link 3 (wlan0):", ()),
        (None, ()),
    ],
)  # fmt: skip
def test_the_dns_of_one_card(
    said: str | None, servers: tuple[str, ...], monkeypatch: pytest.MonkeyPatch
) -> None:
    from ispbench.netinfo import linux

    monkeypatch.setattr(linux, "_run", lambda *_: said)
    assert linux.link_dns("wlan0") == servers


@on_linux
@pytest.mark.parametrize(("modes", "drops"), [("00", False), ("01", True), ("21", False)])
def test_the_strict_filter_would_throw_the_answers_away(
    modes: str, drops: bool, monkeypatch: pytest.MonkeyPatch
) -> None:
    files = {f"/proc/sys/net/ipv4/conf/{name}/rp_filter": mode
             for name, mode in zip(("all", "wlan0"), modes, strict=True)}  # fmt: skip
    monkeypatch.setattr(egress.Path, "read_text", lambda self: files[str(self)])
    assert egress._drops_answers("wlan0") is drops


def test_what_stays_in_the_computer_is_left_alone() -> None:
    """With a card chosen, the computer still talks to itself."""

    async def talk() -> bool:
        server = await asyncio.start_server(_hang_up, "127.0.0.1", 0)
        async with server:
            port = server.sockets[0].getsockname()[1]
            return (await net.tcp_connect("127.0.0.1", port, timeout=2.0)).answered

    with through(Link("no-such-card", Medium.ETHERNET, 1)):
        assert egress.run(talk())


@on_windows
def test_windows_sends_by_the_chosen_card() -> None:
    """The computer's own address on each card answers, asked through that card."""
    links = netinfo.links()
    if not links:
        pytest.skip("no network here")

    async def reach(address: str) -> tuple[bool, bool]:
        server = await asyncio.start_server(_hang_up, address, 0)
        async with server:
            port = server.sockets[0].getsockname()[1]
            connected = await net.tcp_connect(address, port, timeout=2.0)
        return connected.answered, (await system_icmp().echo(address)).answered

    for link in links:
        assert link.source_v4 is not None
        assert egress.can_choose(link)
        with through(link):
            assert egress.run(reach(link.source_v4)) == (True, True)
            assert netinfo.collect().interface == link.interface
