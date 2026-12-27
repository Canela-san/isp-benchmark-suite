from __future__ import annotations

import asyncio
import os
import socket
import struct
import sys

import dns.asyncquery
import dns.exception
import dns.message
import dns.rrset
import pytest

from ispbench.domain import WifiStandard
from ispbench.netinfo import is_vpn_name
from ispbench.netinfo.wifi import (
    band_of,
    channel_of,
    merge_iw_info,
    parse_iw_link,
    parse_power_save,
    standard_from_modulation,
)
from ispbench.probes import IcmpUnavailableError, ReplyKind, net, system_icmp
from ispbench.probes.base import ProbeResult
from ispbench.probes.net import tcp_connect
from ispbench.probes.route import HopReplies, address_class, read_path
from ispbench.probes.stun import NatType, binding_request, classify, parse_mapped
from ispbench.runner.core import find_outages

IW_LINK = """\
Connected to AA:BB:CC:DD:EE:FF (on wlp2s0)
	SSID: Casa
	freq: 6135.0
	RX: 123456 bytes (789 packets)
	TX: 23456 bytes (234 packets)
	signal: -54 dBm
	rx bitrate: 1441.1 MBit/s 160MHz HE-MCS 7 HE-NSS 2 HE-GI 0 HE-DCM 0
	tx bitrate: 1729.4 MBit/s 160MHz HE-MCS 8 HE-NSS 2 HE-GI 0 HE-DCM 0
"""


# --- Wi-Fi -------------------------------------------------------------------------------------


def test_parse_iw_link_on_6_ghz() -> None:
    info = parse_iw_link(IW_LINK)
    assert info is not None
    assert info.standard is WifiStandard.WIFI6E
    assert info.freq_mhz == 6135
    assert info.channel == 37
    assert info.width_mhz == 160
    assert info.rssi_dbm == -54
    assert info.rx_mbps == pytest.approx(1441.1)
    assert info.ssid == "Casa"
    assert info.bssid == "aa:bb:cc:dd:ee:ff"
    assert info.band_ghz == 6


def test_parse_iw_link_not_connected() -> None:
    assert parse_iw_link("Not connected.") is None


def test_wifi_standards_and_bands() -> None:
    assert standard_from_modulation("EHT", 5500) is WifiStandard.WIFI7
    assert standard_from_modulation("HE", 5500) is WifiStandard.WIFI6
    assert standard_from_modulation("HE", 6135) is WifiStandard.WIFI6E
    assert standard_from_modulation("VHT", 5220) is WifiStandard.WIFI5
    assert standard_from_modulation("HT", 2437) is WifiStandard.WIFI4
    assert standard_from_modulation(None, 2437) is None
    assert band_of(2437) == 2.4
    assert band_of(5220) == 5
    assert channel_of(2437) == 6
    assert channel_of(5220) == 44


def test_merge_iw_info_and_power_save() -> None:
    info = parse_iw_link(IW_LINK.replace("160MHz ", ""))
    assert info is not None and info.width_mhz is None
    merged = merge_iw_info(info, "\tchannel 37 (6135 MHz), width: 160 MHz, center1: 6185 MHz")
    assert merged.width_mhz == 160
    assert parse_power_save("Power save: on") is True
    assert parse_power_save("Power save: off") is False


def test_vpn_names() -> None:
    assert is_vpn_name("wg0")
    assert is_vpn_name("tun0")
    assert not is_vpn_name("wlp2s0")
    assert not is_vpn_name("eth0")


# --- path reading ------------------------------------------------------------------------------


def _hop(number: int, responder: str | None, rtt_ms: float = 5.0) -> HopReplies:
    if responder is None:
        return HopReplies(number, (ProbeResult(ReplyKind.TIMEOUT),))
    result = ProbeResult(ReplyKind.TTL_EXCEEDED, round(rtt_ms * 1000), responder)
    return HopReplies(number, (result,))


def test_address_classes() -> None:
    assert address_class("192.168.0.1") == "private"
    assert address_class("100.64.3.1") == "cgnat"
    assert address_class("200.200.0.1") == "public"
    assert address_class(None) == "none"


def test_read_path_finds_the_isp_edge_and_cgnat() -> None:
    hops = [
        _hop(1, "192.168.0.1", 2),
        _hop(2, "100.64.0.1", 6),
        _hop(3, "200.200.0.1", 8),
        _hop(4, "200.200.1.1", 9),
    ]
    path = read_path(hops)
    assert path.gateway == "192.168.0.1"
    assert path.isp_edge == "200.200.0.1"
    assert path.isp_edge_hop == 3
    assert path.cgnat
    assert path.double_nat == "no"


def test_read_path_double_nat() -> None:
    likely = read_path([_hop(1, "192.168.0.1", 2.0), _hop(2, "192.168.1.1", 2.8)])
    assert likely.double_nat == "likely"
    possible = read_path([_hop(1, "192.168.0.1", 2.0), _hop(2, "10.20.0.1", 9.0)])
    assert possible.double_nat == "possible"
    silent = read_path([_hop(1, "192.168.0.1"), _hop(2, None), _hop(3, "200.200.0.1")])
    assert silent.double_nat == "no"
    assert silent.isp_edge_hop == 3


# --- outages -----------------------------------------------------------------------------------


def test_find_outages() -> None:
    probes = [(t, True) for t in range(0, 5000, 1000)]
    probes += [(t, False) for t in range(5000, 12000, 1000)]
    probes += [(t, True) for t in range(12000, 15000, 1000)]
    assert find_outages(probes, threshold_ms=5000, interval_ms=1000) == [(5000, 12000)]
    short = [(0, True), (1000, False), (2000, False), (3000, True)]
    assert find_outages(short, threshold_ms=5000, interval_ms=1000) == []
    ends_lost = [(0, True)] + [(t, False) for t in range(1000, 8000, 1000)]
    assert find_outages(ends_lost, threshold_ms=5000, interval_ms=1000) == [(1000, 8000)]


# --- STUN --------------------------------------------------------------------------------------


def _stun_response(transaction: bytes, address: str, port: int) -> bytes:
    magic = 0x2112A442
    key = struct.pack("!I", magic) + transaction
    raw = socket.inet_aton(address)
    xored = bytes(b ^ key[i] for i, b in enumerate(raw))
    value = struct.pack("!BBH", 0, 1, port ^ (magic >> 16)) + xored
    attribute = struct.pack("!HH", 0x0020, len(value)) + value
    return struct.pack("!HHI", 0x0101, len(attribute), magic) + transaction + attribute


def test_stun_parsing_and_nat_types() -> None:
    transaction = os.urandom(12)
    assert len(binding_request(transaction)) == 20
    reply = _stun_response(transaction, "198.51.100.7", 40001)
    assert parse_mapped(reply, transaction) == ("198.51.100.7", 40001)
    assert parse_mapped(reply, os.urandom(12)) is None
    assert parse_mapped(b"short", transaction) is None
    cone = [("198.51.100.7", 40001), ("198.51.100.7", 40001)]
    symmetric = [("198.51.100.7", 40001), ("198.51.100.7", 40002)]
    assert classify("192.168.0.10", cone) is NatType.CONE
    assert classify("192.168.0.10", symmetric) is NatType.SYMMETRIC
    assert classify("198.51.100.7", cone) is NatType.OPEN
    assert classify("192.168.0.10", []) is NatType.BLOCKED
    assert classify("192.168.0.10", cone[:1]) is NatType.UNKNOWN


def test_stun_against_a_local_server() -> None:
    from ispbench.probes.stun import nat_type

    async def scenario() -> NatType:
        loop = asyncio.get_running_loop()

        class Server(asyncio.DatagramProtocol):
            def connection_made(self, transport: asyncio.BaseTransport) -> None:
                assert isinstance(transport, asyncio.DatagramTransport)
                self.transport = transport

            def datagram_received(self, data: bytes, addr: tuple[str | int, ...]) -> None:
                transaction = data[8:20]
                self.transport.sendto(_stun_response(transaction, "198.51.100.7", 40001), addr)

        servers = []
        for _ in range(2):
            transport, _protocol = await loop.create_datagram_endpoint(
                Server, local_addr=("127.0.0.1", 0)
            )
            servers.append(transport)
        try:
            ports = [t.get_extra_info("sockname")[1] for t in servers]
            return await nat_type(timeout=2.0, servers=tuple(("127.0.0.1", p) for p in ports))
        finally:
            for transport in servers:
                transport.close()

    assert asyncio.run(scenario()) is NatType.CONE


# --- real probes on this machine (loopback only) -----------------------------------------------


def test_a_name_can_be_asked_to_one_server(monkeypatch: pytest.MonkeyPatch) -> None:
    async def answer(query: dns.message.Message, server: str, **_: object) -> dns.message.Message:
        if server != "192.0.2.53":
            raise dns.exception.Timeout
        name = query.question[0].name
        response = dns.message.make_response(query)
        response.answer = [
            dns.rrset.from_text(name, 60, "IN", "CNAME", "real.example."),
            dns.rrset.from_text("real.example.", 60, "IN", "A", "192.0.2.7", "192.0.2.8"),
        ]
        return response

    monkeypatch.setattr("dns.asyncquery.udp", answer)
    found = asyncio.run(net.resolve_at("192.0.2.53", "site.example"))
    assert sorted(found) == ["192.0.2.7", "192.0.2.8"]
    assert asyncio.run(net.resolve_at("192.0.2.1", "site.example")) == []


def test_tcp_connect_reply_and_refusal() -> None:
    async def scenario() -> tuple[ProbeResult, ProbeResult]:
        server = await asyncio.start_server(lambda r, w: w.close(), "127.0.0.1", 0)
        port = server.sockets[0].getsockname()[1]
        async with server:
            open_port = await tcp_connect("127.0.0.1", port, timeout=2.0)
        closed = await tcp_connect("127.0.0.1", port, timeout=closed_timeout)
        return open_port, closed

    # A refused connection still proves the host answered: it counts as a reply. Windows retries
    # a refused connection for about 2 s before giving up; a shorter limit there makes the time
    # run out first every time, instead of racing the retries.
    closed_timeout = 0.5 if sys.platform == "win32" else 2.0
    open_port, closed = asyncio.run(scenario())
    assert open_port.kind is ReplyKind.REPLY and open_port.rtt_us is not None
    expected = ReplyKind.TIMEOUT if sys.platform == "win32" else ReplyKind.REPLY
    assert closed.kind is expected


def test_system_icmp_on_loopback() -> None:
    try:
        icmp = system_icmp()
    except IcmpUnavailableError as exc:
        pytest.skip(f"ICMP sem privilégio nesta máquina: {exc}")

    async def scenario() -> list[ProbeResult]:
        return list(
            await asyncio.gather(*(icmp.echo("127.0.0.1", timeout=2.0, ttl=64) for _ in range(5)))
        )

    replies = asyncio.run(scenario())
    assert all(r.kind is ReplyKind.REPLY for r in replies)
    assert all(r.rtt_us is not None and r.rtt_us >= 0 for r in replies)
