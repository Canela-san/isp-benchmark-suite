"""The NAT type games complain about, through STUN (RFC 8489; docs/plano/11-expansao.md, 11.3).

One UDP socket asks two STUN servers which address and port they see. The same port for both
means a NAT that keeps the mapping (cone): other players can reach you once you talk to them. A
different port for each server means a symmetric NAT, the strictest. When the address they see
is the computer's own, there is no NAT at all.

**The public address the servers return exists only in memory during the test and is never
stored** (docs/plano/04-dados.md, 4.7). Only the type leaves this module.
"""

from __future__ import annotations

import asyncio
import os
import socket
import struct
from enum import StrEnum

from ispbench.egress import tie

STUN_SERVERS = (("stun.l.google.com", 19302), ("stun.cloudflare.com", 3478))
_MAGIC = 0x2112A442
_BINDING_REQUEST = 0x0001
_BINDING_SUCCESS = 0x0101
_MAPPED_ADDRESS = 0x0001
_XOR_MAPPED_ADDRESS = 0x0020


class NatType(StrEnum):
    OPEN = "open"
    CONE = "cone"
    SYMMETRIC = "symmetric"
    BLOCKED = "blocked"
    """No STUN server answered (UDP blocked, or no internet)."""
    UNKNOWN = "unknown"


def binding_request(transaction: bytes) -> bytes:
    return struct.pack("!HHI", _BINDING_REQUEST, 0, _MAGIC) + transaction


def parse_mapped(data: bytes, transaction: bytes) -> tuple[str, int] | None:
    """The ``(address, port)`` of a Binding success response, or ``None``."""
    if len(data) < 20:
        return None
    kind, length, magic = struct.unpack_from("!HHI", data)
    if kind != _BINDING_SUCCESS or magic != _MAGIC or data[8:20] != transaction:
        return None
    offset = 20
    end = min(len(data), 20 + length)
    plain: tuple[str, int] | None = None
    while offset + 4 <= end:
        attr, size = struct.unpack_from("!HH", data, offset)
        value = data[offset + 4 : offset + 4 + size]
        offset += 4 + size + (-size % 4)
        if attr not in (_XOR_MAPPED_ADDRESS, _MAPPED_ADDRESS) or len(value) < 8:
            continue
        family = value[1]
        port = struct.unpack_from("!H", value, 2)[0]
        raw = value[4:8] if family == 1 else value[4:20]
        if attr == _XOR_MAPPED_ADDRESS:
            port ^= _MAGIC >> 16
            key = struct.pack("!I", _MAGIC) + transaction
            raw = bytes(b ^ key[i] for i, b in enumerate(raw))
            return _address(family, raw), port
        plain = (_address(family, raw), port)
    return plain


def _address(family: int, raw: bytes) -> str:
    return socket.inet_ntop(socket.AF_INET if family == 1 else socket.AF_INET6, raw)


def classify(local: str | None, mapped: list[tuple[str, int]]) -> NatType:
    if not mapped:
        return NatType.BLOCKED
    if local is not None and any(address == local for address, _ in mapped):
        return NatType.OPEN
    if len(mapped) < 2:
        return NatType.UNKNOWN
    return NatType.CONE if len({port for _, port in mapped}) == 1 else NatType.SYMMETRIC


class _Collector(asyncio.DatagramProtocol):
    def __init__(self) -> None:
        self.replies: list[bytes] = []
        self.arrived = asyncio.Event()

    def datagram_received(self, data: bytes, addr: tuple[str | int, ...]) -> None:
        self.replies.append(data)
        self.arrived.set()


async def nat_type(
    timeout: float = 2.0, servers: tuple[tuple[str, int], ...] = STUN_SERVERS
) -> NatType:
    loop = asyncio.get_running_loop()
    resolved: list[tuple[str, int]] = []
    for host, port in servers:
        try:
            infos = await loop.getaddrinfo(
                host, port, family=socket.AF_INET, type=socket.SOCK_DGRAM
            )
        except OSError:
            continue
        if infos:
            resolved.append((str(infos[0][4][0]), port))
    if not resolved:
        return NatType.BLOCKED
    transport, protocol = await loop.create_datagram_endpoint(
        _Collector,
        local_addr=("0.0.0.0", 0),  # noqa: S104 - an outgoing client socket, never a server
        family=socket.AF_INET,
    )
    try:
        local_ip = _local_address(resolved[0])
        mapped: list[tuple[str, int]] = []
        for server in resolved:
            transaction = os.urandom(12)
            answer: tuple[str, int] | None = None
            for _attempt in range(2):
                protocol.arrived.clear()
                transport.sendto(binding_request(transaction), server)
                try:
                    async with asyncio.timeout(timeout / 2):
                        while answer is None:
                            await protocol.arrived.wait()
                            protocol.arrived.clear()
                            for data in protocol.replies:
                                answer = answer or parse_mapped(data, transaction)
                except TimeoutError:
                    pass
                if answer is not None:
                    break
            if answer is not None:
                mapped.append(answer)
        return classify(local_ip, mapped)
    finally:
        transport.close()


def _local_address(server: tuple[str, int]) -> str | None:
    """The address of this computer on the way to ``server`` (no packet is sent)."""
    probe = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        tie(probe)
        probe.connect(server)
        return str(probe.getsockname()[0])
    except OSError:
        return None
    finally:
        probe.close()
