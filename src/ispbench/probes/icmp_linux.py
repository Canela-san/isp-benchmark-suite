"""ICMP without privileges on Linux: datagram ICMP sockets.

The kernel lets ordinary users send echo requests through ``SOCK_DGRAM`` sockets when their group
is inside ``net.ipv4.ping_group_range``, which systemd opens to everyone on Debian and Ubuntu. It
fills in the identifier and the checksum and only hands each socket its own replies.

- Replies carry a kernel receive timestamp (``SO_TIMESTAMPNS``), so a busy event loop (during a
  speed test, for instance) does not inflate the round trip.
- With ``IP_RECVERR``, "TTL exceeded" and "unreachable" messages from routers arrive on the socket's
  error queue: that is how the route is traced without raw sockets, like ``tracepath`` does.
"""

from __future__ import annotations

import asyncio
import errno
import ipaddress
import itertools
import os
import socket
import struct
import sys
import time

from ispbench.egress import tie
from ispbench.i18n import tr
from ispbench.probes.base import (
    TIMED_OUT,
    TIMEOUT_S,
    IcmpUnavailableError,
    ProbeResult,
    ReplyKind,
)

# Imported only on Linux (probes/icmp.py); the assert also tells mypy to skip this file elsewhere.
assert sys.platform == "linux"  # noqa: S101

SO_TIMESTAMPNS = 35
"""``SO_TIMESTAMPNS_OLD``: struct timespec of 64-bit fields on amd64 and arm64."""
_SO_EE_ORIGIN_ICMP = 2
_SO_EE_ORIGIN_ICMP6 = 3
_EXTENDED_ERR = struct.Struct("=IBBBBII")  # struct sock_extended_err
_TIMESPEC = struct.Struct("=qq")
_ECHO_HEADER = struct.Struct("!BBHHH")
_PAYLOAD = b"ispbench" + bytes(48)  # 56 bytes, the size ping uses

_ICMP_ECHO_REPLY = 0
_ICMP_TIME_EXCEEDED = 11
_ICMP6_ECHO_REPLY = 129
_ICMP6_TIME_EXCEEDED = 3


def _check_permission() -> None:
    try:
        probe = socket.socket(socket.AF_INET, socket.SOCK_DGRAM, socket.IPPROTO_ICMP)
    except PermissionError as exc:
        raise IcmpUnavailableError(
            tr("o sistema não deixa programas comuns enviarem ping (net.ipv4.ping_group_range)")
        ) from exc
    except OSError as exc:
        raise IcmpUnavailableError(tr("socket ICMP indisponível: {exc}").format(exc=exc)) from exc
    probe.close()


class LinuxIcmp:
    name = "linux-dgram"

    def __init__(self) -> None:
        _check_permission()
        self._sequence = itertools.count(int.from_bytes(os.urandom(2)))

    async def echo(
        self, address: str, *, timeout: float = TIMEOUT_S, ttl: int | None = None
    ) -> ProbeResult:
        ip = ipaddress.ip_address(address)
        v6 = ip.version == 6
        try:
            sock = socket.socket(
                socket.AF_INET6 if v6 else socket.AF_INET,
                socket.SOCK_DGRAM,
                socket.IPPROTO_ICMPV6 if v6 else socket.IPPROTO_ICMP,
            )
        except OSError as exc:
            return ProbeResult(ReplyKind.ERROR, error=f"socket: {exc.strerror or exc}")
        loop = asyncio.get_running_loop()
        try:
            sock.setblocking(False)
            tie(sock)
            if v6:
                sock.setsockopt(socket.IPPROTO_IPV6, socket.IPV6_RECVERR, 1)
                if ttl is not None:
                    sock.setsockopt(socket.IPPROTO_IPV6, socket.IPV6_UNICAST_HOPS, ttl)
            else:
                sock.setsockopt(socket.IPPROTO_IP, socket.IP_RECVERR, 1)
                if ttl is not None:
                    sock.setsockopt(socket.IPPROTO_IP, socket.IP_TTL, ttl)
            sock.setsockopt(socket.SOL_SOCKET, SO_TIMESTAMPNS, 1)
            sequence = next(self._sequence) & 0xFFFF
            packet = _ECHO_HEADER.pack(128 if v6 else 8, 0, 0, 0, sequence) + _PAYLOAD
            done: asyncio.Future[ProbeResult] = loop.create_future()
            sent_wall = 0
            sent_mono = 0

            def finish(result: ProbeResult) -> None:
                if not done.done():
                    done.set_result(result)

            def rtt(ancillary: list[tuple[int, int, bytes]]) -> int:
                received_mono = time.perf_counter_ns()
                for level, kind, data in ancillary:
                    if level == socket.SOL_SOCKET and kind == SO_TIMESTAMPNS:
                        seconds, nanos = _TIMESPEC.unpack_from(data)
                        elapsed = int(seconds) * 1_000_000_000 + int(nanos) - sent_wall
                        # Kernel time is wall-clock time: guard against a clock step.
                        if 0 <= elapsed <= received_mono - sent_mono + 1_000_000:
                            return elapsed // 1000
                return (received_mono - sent_mono) // 1000

            def readable() -> None:
                # Errors first: a router's "TTL exceeded" or "unreachable".
                try:
                    data, ancillary, _flags, _ = sock.recvmsg(2048, 1024, socket.MSG_ERRQUEUE)
                except BlockingIOError, InterruptedError:
                    pass
                except OSError as exc:
                    finish(ProbeResult(ReplyKind.ERROR, error=exc.strerror or str(exc)))
                    return
                else:
                    result = _from_error_queue(data, ancillary, sequence, v6, rtt(ancillary))
                    if result is not None:
                        finish(result)
                        return
                try:
                    data, ancillary, _flags, source = sock.recvmsg(2048, 1024)
                except BlockingIOError, InterruptedError:
                    return
                except OSError as exc:
                    # The error itself is on the error queue; the next call reads it.
                    if exc.errno not in (errno.EHOSTUNREACH, errno.ENETUNREACH, errno.ECONNREFUSED):
                        finish(ProbeResult(ReplyKind.ERROR, error=exc.strerror or str(exc)))
                    return
                if len(data) < _ECHO_HEADER.size:
                    return
                kind, _code, _sum, _ident, seq = _ECHO_HEADER.unpack_from(data)
                expected = _ICMP6_ECHO_REPLY if v6 else _ICMP_ECHO_REPLY
                if kind == expected and seq == sequence:
                    finish(ProbeResult(ReplyKind.REPLY, rtt(ancillary), responder=source[0]))

            loop.add_reader(sock.fileno(), readable)
            try:
                sent_wall = time.time_ns()
                sent_mono = time.perf_counter_ns()
                try:
                    sock.sendto(packet, (address, 0))
                except OSError as exc:
                    if exc.errno in (errno.ENETUNREACH, errno.EHOSTUNREACH):
                        return ProbeResult(ReplyKind.UNREACHABLE, error=exc.strerror)
                    return ProbeResult(ReplyKind.ERROR, error=exc.strerror or str(exc))
                try:
                    return await asyncio.wait_for(done, timeout)
                except TimeoutError:
                    return TIMED_OUT
            finally:
                loop.remove_reader(sock.fileno())
        finally:
            sock.close()


def _from_error_queue(
    data: bytes,
    ancillary: list[tuple[int, int, bytes]],
    sequence: int,
    v6: bool,
    rtt_us: int,
) -> ProbeResult | None:
    """Read ``struct sock_extended_err`` and the address of the router that sent it."""
    if len(data) >= _ECHO_HEADER.size and _ECHO_HEADER.unpack_from(data)[4] != sequence:
        return None
    for level, kind, payload in ancillary:
        if (level, kind) not in (
            (socket.IPPROTO_IP, socket.IP_RECVERR),
            (socket.IPPROTO_IPV6, socket.IPV6_RECVERR),
        ):
            continue
        if len(payload) < _EXTENDED_ERR.size:
            continue
        err_no, origin, icmp_type, _code, _pad, _info, _data = _EXTENDED_ERR.unpack_from(payload)
        offender = _offender(payload[_EXTENDED_ERR.size :], v6)
        if origin not in (_SO_EE_ORIGIN_ICMP, _SO_EE_ORIGIN_ICMP6):
            return ProbeResult(ReplyKind.ERROR, error=os.strerror(err_no))
        exceeded = _ICMP6_TIME_EXCEEDED if v6 else _ICMP_TIME_EXCEEDED
        if icmp_type == exceeded:
            return ProbeResult(ReplyKind.TTL_EXCEEDED, rtt_us, responder=offender)
        return ProbeResult(
            ReplyKind.UNREACHABLE, rtt_us, responder=offender, error=os.strerror(err_no)
        )
    return None


def _offender(raw: bytes, v6: bool) -> str | None:
    """The ``sockaddr_in`` / ``sockaddr_in6`` that follows the extended error."""
    try:
        if v6 and len(raw) >= 24:
            return socket.inet_ntop(socket.AF_INET6, raw[8:24])
        if not v6 and len(raw) >= 8:
            return socket.inet_ntop(socket.AF_INET, raw[4:8])
    except ValueError:
        return None
    return None
