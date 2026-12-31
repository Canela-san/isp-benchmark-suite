"""ICMP without privileges on Windows: ``IcmpSendEcho2`` and ``Icmp6SendEcho2`` (iphlpapi).

The same API ``ping.exe`` uses. The calls block, so each one runs on a thread of a pool of its own:
a few lost probes waiting their 2 s cannot delay the others. The time is measured around the call
and checked against the round trip Windows reports (in whole milliseconds), which wins when the
thread was slow to wake up.
"""

from __future__ import annotations

import asyncio
import ctypes
import ipaddress
import socket
import struct
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from ctypes import wintypes

from ispbench.egress import Link, current
from ispbench.i18n import tr
from ispbench.probes.base import (
    TIMED_OUT,
    TIMEOUT_S,
    IcmpUnavailableError,
    ProbeResult,
    ReplyKind,
)

# Imported only on Windows (probes/icmp.py); the assert also tells mypy to skip this file elsewhere.
assert sys.platform == "win32"  # noqa: S101

IP_SUCCESS = 0
IP_DEST_NET_UNREACHABLE = 11002
IP_DEST_HOST_UNREACHABLE = 11003
IP_DEST_PROT_UNREACHABLE = 11004
IP_DEST_PORT_UNREACHABLE = 11005
IP_REQ_TIMED_OUT = 11010
IP_TTL_EXPIRED_TRANSIT = 11013
IP_TTL_EXPIRED_REASSEM = 11014
_UNREACHABLE = {
    IP_DEST_NET_UNREACHABLE,
    IP_DEST_HOST_UNREACHABLE,
    IP_DEST_PROT_UNREACHABLE,
    IP_DEST_PORT_UNREACHABLE,
}
_AF_INET6 = 23
_PAYLOAD = b"ispbench" + bytes(24)  # 32 bytes, the size ping.exe uses
_REPLY_SIZE = 4096
_INVALID_HANDLE = ctypes.c_void_p(-1).value


class IP_OPTION_INFORMATION(ctypes.Structure):  # noqa: N801 - Windows name
    _fields_ = (
        ("Ttl", ctypes.c_ubyte),
        ("Tos", ctypes.c_ubyte),
        ("Flags", ctypes.c_ubyte),
        ("OptionsSize", ctypes.c_ubyte),
        ("OptionsData", ctypes.c_void_p),
    )


class ICMP_ECHO_REPLY(ctypes.Structure):  # noqa: N801 - Windows name
    _fields_ = (
        ("Address", ctypes.c_uint32),
        ("Status", ctypes.c_ulong),
        ("RoundTripTime", ctypes.c_ulong),
        ("DataSize", ctypes.c_ushort),
        ("Reserved", ctypes.c_ushort),
        ("Data", ctypes.c_void_p),
        ("Options", IP_OPTION_INFORMATION),
    )


class SOCKADDR_IN6(ctypes.Structure):  # noqa: N801 - Windows name
    _fields_ = (
        ("sin6_family", ctypes.c_short),
        ("sin6_port", ctypes.c_ushort),
        ("sin6_flowinfo", ctypes.c_ulong),
        ("sin6_addr", ctypes.c_ubyte * 16),
        ("sin6_scope_id", ctypes.c_ulong),
    )


class WindowsIcmp:
    name = "windows-icmpsendecho2"

    def __init__(self) -> None:
        try:
            lib = ctypes.WinDLL("iphlpapi", use_last_error=True)
        except OSError as exc:
            raise IcmpUnavailableError(tr("iphlpapi indisponível: {exc}").format(exc=exc)) from exc
        lib.IcmpCreateFile.restype = wintypes.HANDLE
        lib.IcmpCreateFile.argtypes = ()
        lib.Icmp6CreateFile.restype = wintypes.HANDLE
        lib.Icmp6CreateFile.argtypes = ()
        lib.IcmpCloseHandle.restype = wintypes.BOOL
        lib.IcmpCloseHandle.argtypes = (wintypes.HANDLE,)
        lib.IcmpSendEcho2.restype = wintypes.DWORD
        lib.IcmpSendEcho2.argtypes = (
            wintypes.HANDLE,  # IcmpHandle
            wintypes.HANDLE,  # Event
            ctypes.c_void_p,  # ApcRoutine
            ctypes.c_void_p,  # ApcContext
            ctypes.c_uint32,  # DestinationAddress (IPAddr, network order)
            ctypes.c_void_p,  # RequestData
            wintypes.WORD,  # RequestSize
            ctypes.POINTER(IP_OPTION_INFORMATION),  # RequestOptions
            ctypes.c_void_p,  # ReplyBuffer
            wintypes.DWORD,  # ReplySize
            wintypes.DWORD,  # Timeout (ms)
        )
        lib.IcmpSendEcho2Ex.restype = wintypes.DWORD
        lib.IcmpSendEcho2Ex.argtypes = (
            wintypes.HANDLE,
            wintypes.HANDLE,
            ctypes.c_void_p,
            ctypes.c_void_p,
            ctypes.c_uint32,  # SourceAddress: the card it leaves by
            ctypes.c_uint32,  # DestinationAddress
            ctypes.c_void_p,
            wintypes.WORD,
            ctypes.POINTER(IP_OPTION_INFORMATION),
            ctypes.c_void_p,
            wintypes.DWORD,
            wintypes.DWORD,
        )
        lib.Icmp6SendEcho2.restype = wintypes.DWORD
        lib.Icmp6SendEcho2.argtypes = (
            wintypes.HANDLE,
            wintypes.HANDLE,
            ctypes.c_void_p,
            ctypes.c_void_p,
            ctypes.POINTER(SOCKADDR_IN6),  # SourceAddress
            ctypes.POINTER(SOCKADDR_IN6),  # DestinationAddress
            ctypes.c_void_p,
            wintypes.WORD,
            ctypes.POINTER(IP_OPTION_INFORMATION),
            ctypes.c_void_p,
            wintypes.DWORD,
            wintypes.DWORD,
        )
        self._lib = lib
        handle = lib.IcmpCreateFile()
        if not handle or handle == _INVALID_HANDLE:
            raise IcmpUnavailableError("IcmpCreateFile falhou")
        lib.IcmpCloseHandle(handle)
        self._pool = ThreadPoolExecutor(max_workers=64, thread_name_prefix="icmp")

    async def echo(
        self, address: str, *, timeout: float = TIMEOUT_S, ttl: int | None = None
    ) -> ProbeResult:
        loop = asyncio.get_running_loop()
        return await loop.run_in_executor(self._pool, self._echo, address, timeout, ttl, current())

    def _echo(
        self, address: str, timeout: float, ttl: int | None, link: Link | None = None
    ) -> ProbeResult:
        ip = ipaddress.ip_address(address)
        v6 = ip.version == 6
        lib = self._lib
        handle = lib.Icmp6CreateFile() if v6 else lib.IcmpCreateFile()
        if not handle or handle == _INVALID_HANDLE:
            return ProbeResult(ReplyKind.ERROR, error=f"IcmpCreateFile: {ctypes.get_last_error()}")
        options = IP_OPTION_INFORMATION(Ttl=ttl or 128)
        request = ctypes.create_string_buffer(_PAYLOAD, len(_PAYLOAD))
        reply = ctypes.create_string_buffer(_REPLY_SIZE)
        timeout_ms = max(1, round(timeout * 1000))
        try:
            start = time.perf_counter_ns()
            if v6:
                source = SOCKADDR_IN6(sin6_family=_AF_INET6)
                if link is not None and link.source_v6:
                    own = ipaddress.ip_address(link.source_v6)
                    ctypes.memmove(source.sin6_addr, own.packed, 16)
                target = SOCKADDR_IN6(sin6_family=_AF_INET6)
                ctypes.memmove(target.sin6_addr, ip.packed, 16)
                count = lib.Icmp6SendEcho2(
                    handle, None, None, None, ctypes.byref(source), ctypes.byref(target),
                    request, len(_PAYLOAD), ctypes.byref(options), reply, _REPLY_SIZE, timeout_ms,
                )  # fmt: skip
            else:
                destination = struct.unpack("<I", ip.packed)[0]
                rest = (
                    destination, request, len(_PAYLOAD), ctypes.byref(options), reply, _REPLY_SIZE,
                    timeout_ms,
                )  # fmt: skip
                if link is not None and link.source_v4:
                    origin = struct.unpack("<I", socket.inet_aton(link.source_v4))[0]
                    count = lib.IcmpSendEcho2Ex(handle, None, None, None, origin, *rest)
                else:
                    count = lib.IcmpSendEcho2(handle, None, None, None, *rest)
            elapsed_us = (time.perf_counter_ns() - start) // 1000
            last_error = ctypes.get_last_error() if count == 0 else 0
        finally:
            lib.IcmpCloseHandle(handle)
        status, responder, os_rtt_ms = _parse_v6(reply.raw) if v6 else _parse_v4(reply.raw)
        if count == 0 and last_error:
            status = last_error if status == IP_SUCCESS else status
        rtt_us = elapsed_us
        if os_rtt_ms is not None and elapsed_us > os_rtt_ms * 1000 + 1500:
            rtt_us = os_rtt_ms * 1000  # the thread woke up late; trust Windows' own count
        if status == IP_SUCCESS and count:
            return ProbeResult(ReplyKind.REPLY, rtt_us, responder=responder)
        if status in (IP_TTL_EXPIRED_TRANSIT, IP_TTL_EXPIRED_REASSEM):
            return ProbeResult(ReplyKind.TTL_EXCEEDED, rtt_us, responder=responder)
        if status in _UNREACHABLE:
            return ProbeResult(ReplyKind.UNREACHABLE, rtt_us, responder=responder)
        if status == IP_REQ_TIMED_OUT or count == 0:
            return TIMED_OUT
        return ProbeResult(ReplyKind.ERROR, error=f"status {status}")


def _parse_v4(raw: bytes) -> tuple[int, str | None, int | None]:
    echo = ICMP_ECHO_REPLY.from_buffer_copy(raw[: ctypes.sizeof(ICMP_ECHO_REPLY)])
    responder = socket.inet_ntoa(struct.pack("<I", echo.Address)) if echo.Address else None
    return int(echo.Status), responder, int(echo.RoundTripTime)


def _parse_v6(raw: bytes) -> tuple[int, str | None, int | None]:
    # ICMPV6_ECHO_REPLY is packed: IPV6_ADDRESS_EX (port 2, flowinfo 4, address 16, scope 4),
    # then Status and RoundTripTime (4 bytes each).
    address = raw[6:22]
    status, rtt = struct.unpack_from("<II", raw, 26)
    responder = None if not any(address) else socket.inet_ntop(socket.AF_INET6, address)
    return status, responder, rtt
