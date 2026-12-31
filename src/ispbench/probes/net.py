"""Probes that need no special permission: TCP connect, DNS query and HTTPS first byte.

- **TCP**: time to open a connection, about one round trip. Works with targets that ignore ping.
  A refused connection is an answer too: the target replied, only with a reset.
- **DNS**: time for a resolver to answer a query for a popular name (usually already in its cache,
  so it measures the resolver, not the whole DNS).
- **HTTPS**: time from opening the connection to the first byte of the reply, TLS included. It is
  what a person feels as "the page takes a while to start".
"""

from __future__ import annotations

import asyncio
import errno
import ipaddress
import itertools
import socket
import ssl
import time
from functools import cache

import certifi
import dns.asyncquery
import dns.exception
import dns.message
import dns.rcode
import dns.rdatatype

from ispbench import __version__
from ispbench.i18n import tr
from ispbench.probes.base import TIMED_OUT, TIMEOUT_S, ProbeResult, ReplyKind

_UNREACHABLE_ERRNOS = {errno.ENETUNREACH, errno.EHOSTUNREACH}

DNS_NAMES = (
    "google.com",
    "youtube.com",
    "wikipedia.org",
    "whatsapp.com",
    "instagram.com",
    "globo.com",
    "uol.com.br",
    "mercadolivre.com.br",
    "netflix.com",
    "gov.br",
)
"""Popular names: the answer comes from the resolver's cache, so the time is the resolver's."""
_names = itertools.cycle(DNS_NAMES)


def next_dns_name() -> str:
    return next(_names)


def _elapsed_us(start: int) -> int:
    return (time.perf_counter_ns() - start) // 1000


async def tcp_connect(address: str, port: int, *, timeout: float = TIMEOUT_S) -> ProbeResult:
    family = socket.AF_INET6 if ipaddress.ip_address(address).version == 6 else socket.AF_INET
    sock = socket.socket(family, socket.SOCK_STREAM)
    sock.setblocking(False)
    loop = asyncio.get_running_loop()
    start = time.perf_counter_ns()
    try:
        async with asyncio.timeout(timeout):
            await loop.sock_connect(sock, (address, port))
    except ConnectionRefusedError:
        return ProbeResult(ReplyKind.REPLY, _elapsed_us(start), responder=address)
    except TimeoutError:
        return TIMED_OUT
    except OSError as exc:
        kind = ReplyKind.UNREACHABLE if exc.errno in _UNREACHABLE_ERRNOS else ReplyKind.ERROR
        return ProbeResult(kind, error=exc.strerror or str(exc))
    else:
        return ProbeResult(ReplyKind.REPLY, _elapsed_us(start), responder=address)
    finally:
        sock.close()


async def dns_query(server: str, name: str, *, timeout: float = TIMEOUT_S) -> ProbeResult:
    query = dns.message.make_query(name, dns.rdatatype.A)
    start = time.perf_counter_ns()
    try:
        response = await dns.asyncquery.udp(query, server, timeout=timeout)
    except dns.exception.Timeout:
        return TIMED_OUT
    except OSError as exc:
        kind = ReplyKind.UNREACHABLE if exc.errno in _UNREACHABLE_ERRNOS else ReplyKind.ERROR
        return ProbeResult(kind, error=exc.strerror or str(exc))
    except dns.exception.DNSException as exc:
        return ProbeResult(ReplyKind.ERROR, error=str(exc))
    elapsed = _elapsed_us(start)
    if response.rcode() in (dns.rcode.NOERROR, dns.rcode.NXDOMAIN):
        return ProbeResult(ReplyKind.REPLY, elapsed, responder=server)
    return ProbeResult(ReplyKind.ERROR, elapsed, error=dns.rcode.to_text(response.rcode()))


async def resolve_at(
    server: str, host: str, *, version: int = 4, timeout: float = TIMEOUT_S
) -> list[str]:
    """Addresses of ``host`` according to one server, going around the system's own."""
    kind = dns.rdatatype.AAAA if version == 6 else dns.rdatatype.A
    query = dns.message.make_query(host, kind)
    try:
        response = await dns.asyncquery.udp(query, server, timeout=timeout)
    except dns.exception.DNSException, OSError:
        return []
    return [item.address for rrset in response.answer if rrset.rdtype == kind for item in rrset]


@cache
def _tls_context() -> ssl.SSLContext:
    # certifi's list of authorities: the same on every system and inside the packages.
    return ssl.create_default_context(cafile=certifi.where())


async def https_first_byte(
    host: str, address: str, path: str = "/", *, timeout: float = TIMEOUT_S * 2
) -> ProbeResult:
    """Open a new TLS connection to ``address`` (already resolved), ask for ``path`` and wait for
    the first line of the answer. DNS time is left out on purpose: it has its own probe."""
    request = (
        f"GET {path} HTTP/1.1\r\nHost: {host}\r\nUser-Agent: ispbench/{__version__}\r\n"
        "Accept: */*\r\nConnection: close\r\n\r\n"
    ).encode("ascii")
    writer: asyncio.StreamWriter | None = None
    start = time.perf_counter_ns()
    try:
        async with asyncio.timeout(timeout):
            reader, writer = await asyncio.open_connection(
                address, 443, ssl=_tls_context(), server_hostname=host
            )
            writer.write(request)
            await writer.drain()
            status_line = await reader.readline()
    except TimeoutError:
        return TIMED_OUT
    except ssl.SSLError as exc:
        return ProbeResult(ReplyKind.ERROR, error=f"TLS: {exc.reason or exc}")
    except OSError as exc:
        kind = ReplyKind.UNREACHABLE if exc.errno in _UNREACHABLE_ERRNOS else ReplyKind.ERROR
        return ProbeResult(kind, error=exc.strerror or str(exc))
    finally:
        if writer is not None:
            writer.close()
    elapsed = _elapsed_us(start)
    if not status_line.startswith(b"HTTP/"):
        return ProbeResult(ReplyKind.ERROR, elapsed, error=tr("resposta sem HTTP"))
    return ProbeResult(ReplyKind.REPLY, elapsed, responder=address)


async def resolve(host: str, *, version: int = 4, timeout: float = 5.0) -> list[str]:
    """Addresses of ``host`` for one IP version, through the system resolver. Literal addresses
    come back as they are."""
    try:
        literal = ipaddress.ip_address(host)
    except ValueError:
        pass
    else:
        return [str(literal)] if literal.version == version else []
    family = socket.AF_INET6 if version == 6 else socket.AF_INET
    loop = asyncio.get_running_loop()
    try:
        async with asyncio.timeout(timeout):
            infos = await loop.getaddrinfo(host, None, family=family, type=socket.SOCK_STREAM)
    except TimeoutError, OSError:
        return []
    seen: list[str] = []
    for *_, sockaddr in infos:
        address = str(sockaddr[0])
        if address not in seen:
            seen.append(address)
    return seen
