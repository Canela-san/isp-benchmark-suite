"""Cloudflare's speed test (speed.cloudflare.com), the default provider (docs/adr/0004).

The test talks to the nearest Cloudflare point of presence, which barely changes between runs.
Its endpoints have no official documentation: ``__down`` returns as many bytes as asked, ``__up``
accepts a body and discards it, and ``meta`` says which point answered and which network (ASN)
the connection comes from. The ``meta`` answer also has the public IP and an estimated location;
those fields are dropped here, before anything is stored (docs/plano/04-dados.md, 4.7).
"""

from __future__ import annotations

import asyncio
import os
from collections.abc import AsyncIterator

import httpx

from ispbench import __version__
from ispbench.domain import Direction, ThroughputKind
from ispbench.i18n import tr
from ispbench.throughput import ByteCounter, ProviderUnavailableError, ServerInfo

BASE_URL = "https://speed.cloudflare.com"
CHUNK_BYTES = 25_000_000
"""Bytes per request; each stream repeats requests until the time is up."""
_UPLOAD_PIECE = 64 * 1024
_KEPT_META = ("asn", "asOrganization")


def _colo(value: object) -> str | None:
    """The airport code of the point of presence. ``meta`` used to give it as text and now gives
    an object that also has the data center's coordinates and city; only the code is kept."""
    if isinstance(value, dict):
        value = value.get("iata")
    return str(value).upper() if isinstance(value, str) and value else None


class CloudflareSpeed:
    name = "cloudflare"
    kind = ThroughputKind.INTERNET
    max_streams: int | None = None
    prepared_for_s: float | None = None

    def __init__(
        self, base_url: str = BASE_URL, *, transport: httpx.AsyncBaseTransport | None = None
    ):
        self._base = base_url.rstrip("/")
        self._transport = transport
        self._headers = {
            "User-Agent": f"ispbench/{__version__}",
            "Referer": f"{self._base}/",
        }

    def _client(self, streams: int) -> httpx.AsyncClient:
        return httpx.AsyncClient(
            http2=False,
            headers=self._headers,
            limits=httpx.Limits(max_connections=streams, max_keepalive_connections=streams),
            timeout=httpx.Timeout(10.0, read=15.0, write=15.0),
            transport=self._transport,
        )

    async def prepare(self) -> ServerInfo:
        async with self._client(1) as client:
            try:
                response = await client.get(f"{self._base}/meta")
                response.raise_for_status()
                meta = response.json()
            except (httpx.HTTPError, ValueError) as exc:
                raise ProviderUnavailableError(
                    tr("Cloudflare indisponível: {exc}").format(exc=exc)
                ) from exc
        if not isinstance(meta, dict):
            raise ProviderUnavailableError(tr("resposta inesperada da Cloudflare"))
        colo = _colo(meta.get("colo"))
        kept: dict[str, object] = {key: meta[key] for key in _KEPT_META if key in meta}
        kept["colo"] = colo
        asn = kept.get("asn")
        return ServerInfo(
            server_id=colo,
            server_name=f"Cloudflare {colo}" if colo else "Cloudflare",
            server_location=colo,
            isp_asn=int(asn) if isinstance(asn, int | str) and str(asn).isdigit() else None,
            isp_name=str(kept["asOrganization"]) if kept.get("asOrganization") else None,
            raw=kept,
        )

    async def transfer(
        self, direction: Direction, counter: ByteCounter, stop: asyncio.Event, streams: int
    ) -> None:
        async with self._client(streams) as client:
            worker = self._download if direction is Direction.DOWNLOAD else self._upload
            async with asyncio.TaskGroup() as group:
                for _ in range(streams):
                    group.create_task(worker(client, counter, stop))

    async def _download(
        self, client: httpx.AsyncClient, counter: ByteCounter, stop: asyncio.Event
    ) -> None:
        url = f"{self._base}/__down"
        while not stop.is_set():
            try:
                async with client.stream("GET", url, params={"bytes": CHUNK_BYTES}) as response:
                    response.raise_for_status()
                    async for chunk in response.aiter_raw(_UPLOAD_PIECE):
                        counter.add(len(chunk))
                        if stop.is_set():
                            return
            except httpx.HTTPError as exc:
                counter.errors.append(f"download: {exc}")
                if counter.total == 0:
                    return
                await asyncio.sleep(0.1)

    async def _upload(
        self, client: httpx.AsyncClient, counter: ByteCounter, stop: asyncio.Event
    ) -> None:
        url = f"{self._base}/__up"
        block = os.urandom(_UPLOAD_PIECE)

        async def body() -> AsyncIterator[bytes]:
            sent = 0
            while sent < CHUNK_BYTES and not stop.is_set():
                yield block
                sent += len(block)
                counter.add(len(block))

        while not stop.is_set():
            try:
                response = await client.post(
                    url,
                    content=body(),
                    headers={"Content-Type": "application/octet-stream"},
                )
                if response.status_code >= 400:
                    counter.errors.append(f"upload: HTTP {response.status_code}")
                    return
            except httpx.HTTPError as exc:
                counter.errors.append(f"upload: {exc}")
                if counter.total == 0:
                    return
                await asyncio.sleep(0.1)
