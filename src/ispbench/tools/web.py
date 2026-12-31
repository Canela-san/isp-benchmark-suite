"""Is this site up, and where does the time go: name, connection, encryption, first byte."""

from __future__ import annotations

import asyncio
import contextlib
import ipaddress
import re
import ssl
import time
from collections.abc import Awaitable, Callable
from dataclasses import asdict, dataclass
from urllib.parse import urlsplit

import certifi

from ispbench import __version__
from ispbench.i18n import tr
from ispbench.probes import net

TIMEOUT_S = 10.0
SHARED_PORTS = {"http": 80, "https": 443}


@dataclass(frozen=True, slots=True)
class Place:
    scheme: str
    host: str
    port: int
    path: str = "/"


def parse_address(text: str) -> Place:
    """``globo.com``, ``https://site.com:8443/pagina`` or ``192.168.0.1:80``. Raises
    ``ValueError`` with a sentence for the person."""
    clean = text.strip()
    if not clean or re.search(r"\s", clean):
        raise ValueError("digite um endereço, como globo.com")
    if "://" not in clean:
        plain = clean.split("/")[0].endswith(":80")
        clean = ("http://" if plain else "https://") + clean
    try:
        parts = urlsplit(clean)
        _ = parts.port  # read here: a port out of range only shows when asked
    except ValueError:
        raise ValueError(tr("a porta vai de 1 a 65535")) from None
    if parts.scheme not in SHARED_PORTS or not parts.hostname:
        raise ValueError(tr("só endereços http e https"))
    host = parts.hostname
    port = parts.port or SHARED_PORTS[parts.scheme]
    path = (parts.path or "/") + (f"?{parts.query}" if parts.query else "")
    with contextlib.suppress(ValueError):
        ipaddress.ip_address(host)
        return Place(parts.scheme, host, port, path)
    try:
        ascii_host = host.encode("idna").decode()
    except UnicodeError:
        raise ValueError(tr("“{host}” não é um nome de site").format(host=host)) from None
    if "." not in ascii_host:
        raise ValueError(f"“{host}” não é um nome de site completo, como globo.com")
    return Place(parts.scheme, ascii_host, port, path)


@dataclass(frozen=True, slots=True)
class WebResult:
    host: str
    port: int
    address: str | None = None
    dns_ms: float | None = None
    connect_ms: float | None = None
    tls_ms: float | None = None
    first_byte_ms: float | None = None
    status: int | None = None
    failed_at: str | None = None
    """``dns``, ``connect``, ``tls`` or ``http``: the first step that did not work."""
    error: str | None = None

    @property
    def total_ms(self) -> float | None:
        parts = (self.dns_ms, self.connect_ms, self.tls_ms or 0.0, self.first_byte_ms)
        return None if None in parts else round(sum(p for p in parts if p is not None), 1)

    def as_dict(self) -> dict[str, object]:
        return asdict(self) | {"total_ms": self.total_ms}


Resolve = Callable[[str], Awaitable[list[str]]]


async def _resolve(host: str) -> list[str]:
    return await net.resolve(host) or await net.resolve(host, version=6)


def _ms(start: int) -> float:
    return round((time.perf_counter_ns() - start) / 1e6, 1)


async def check(
    place: Place, *, resolve: Resolve = _resolve, context: ssl.SSLContext | None = None
) -> WebResult:
    """Every step timed on its own. Stops at the first that fails and says which."""
    done: dict[str, object] = {"host": place.host, "port": place.port}

    def failed(step: str, reason: str) -> WebResult:
        return WebResult(**done, failed_at=step, error=reason)  # type: ignore[arg-type]

    start = time.perf_counter_ns()
    addresses = await resolve(place.host)
    if not addresses:
        return failed("dns", tr("o nome não existe ou o DNS não respondeu"))
    done |= {"dns_ms": _ms(start), "address": addresses[0]}
    writer: asyncio.StreamWriter | None = None
    try:
        async with asyncio.timeout(TIMEOUT_S):
            start = time.perf_counter_ns()
            try:
                reader, writer = await asyncio.open_connection(addresses[0], place.port)
            except ConnectionRefusedError:
                return failed("connect", tr("o servidor respondeu que não atende nessa porta"))
            except OSError as exc:
                return failed("connect", exc.strerror or str(exc))
            done["connect_ms"] = _ms(start)
            if place.scheme == "https":
                start = time.perf_counter_ns()
                try:
                    await writer.start_tls(
                        context or ssl.create_default_context(cafile=certifi.where()),
                        server_hostname=place.host,
                    )
                except ssl.SSLCertVerificationError as exc:
                    return failed(
                        "tls",
                        tr("certificado inválido: {verify_message}").format(
                            verify_message=exc.verify_message
                        ),
                    )
                except (ssl.SSLError, OSError) as exc:
                    return failed("tls", str(exc))
                done["tls_ms"] = _ms(start)
            start = time.perf_counter_ns()
            request = (
                f"GET {place.path} HTTP/1.1\r\nHost: {place.host}\r\n"
                f"User-Agent: ispbench/{__version__}\r\nAccept: */*\r\nConnection: close\r\n\r\n"
            )
            writer.write(request.encode("ascii", "ignore"))
            await writer.drain()
            line = await reader.readline()
            match = re.match(rb"HTTP/[\d.]+ (\d{3})", line)
            if match is None:
                return failed("http", tr("a resposta não é de um site"))
            done |= {"first_byte_ms": _ms(start), "status": int(match[1])}
    except TimeoutError:
        step = "connect" if "connect_ms" not in done else "tls" if writer is None else "http"
        return failed(step, tr("sem resposta em {seconds:.0f} s").format(seconds=TIMEOUT_S))
    except OSError as exc:
        return failed("http", exc.strerror or str(exc))
    finally:
        if writer is not None:
            writer.close()
    return WebResult(**done)  # type: ignore[arg-type]
