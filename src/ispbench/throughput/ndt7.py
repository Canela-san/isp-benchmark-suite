"""M-Lab's NDT7 speed test, optional (docs/plano/03-metodologia.md, 3.6).

An open, documented protocol used in research: a WebSocket that the server fills with data for ten
seconds (download), or that the client fills (upload). **M-Lab publishes every result with the
IP address of whoever ran it**, so this provider only runs after the person agrees to that
(``ndt7_consent`` in the configuration); the command line and the app ask first.

Protocol: https://github.com/m-lab/ndt-server/blob/main/spec/ndt7-protocol.md
"""

from __future__ import annotations

import asyncio
import os
import time
from typing import Any

import httpx
import websockets
from websockets.asyncio.client import ClientConnection

from ispbench import __version__
from ispbench.domain import Direction, ThroughputKind
from ispbench.i18n import tr
from ispbench.throughput import ByteCounter, ProviderUnavailableError, ServerInfo

LOCATE_URL = "https://locate.measurementlab.net/v2/nearest/ndt/ndt7"
SUBPROTOCOL = "net.measurementlab.ndt.v7"
_MIN_MESSAGE = 1 << 13
_MAX_MESSAGE = 1 << 24
_MAX_SCALED = 1 << 20
_MESSAGE_S = 0.025
"""An upload message is counted when it leaves, so it may not last longer than a small part of a
250 ms sample: a 1 MiB message at 25 Mbps takes 0.3 s and would read as 0, 33, 0, 33 Mbps."""
TOKEN_S = 30.0
"""The addresses M-Lab gives carry a short-lived token; past it the server answers 401."""


class _CountingConnection(ClientConnection):
    """Counts bytes as they arrive. A message only exists when its last byte does, and M-Lab's
    grow to 1 MiB: counting messages turns a steady connection into steps."""

    counter: ByteCounter | None = None

    def data_received(self, data: bytes) -> None:
        if self.counter is not None:
            self.counter.add(len(data))
        super().data_received(data)


class Ndt7Speed:
    name = "ndt7"
    kind = ThroughputKind.INTERNET
    max_streams: int | None = 1
    prepared_for_s: float | None = TOKEN_S

    def __init__(self, locate_url: str = LOCATE_URL) -> None:
        self._locate_url = locate_url
        self._urls: dict[str, str] = {}

    async def prepare(self) -> ServerInfo:
        headers = {"User-Agent": f"ispbench/{__version__}"}
        try:
            async with httpx.AsyncClient(timeout=10.0, headers=headers) as client:
                response = await client.get(self._locate_url)
                response.raise_for_status()
                if response.status_code == httpx.codes.NO_CONTENT:
                    # "Enough for today": https://www.measurementlab.net/develop/
                    raise ProviderUnavailableError(
                        tr("o M-Lab chegou ao limite de testes de hoje para esta conexão")
                    )
                data: Any = response.json()
        except (httpx.HTTPError, ValueError) as exc:
            raise ProviderUnavailableError(tr("M-Lab indisponível: {exc}").format(exc=exc)) from exc
        results = data.get("results") if isinstance(data, dict) else None
        if not results:
            raise ProviderUnavailableError(tr("o M-Lab não indicou nenhum servidor"))
        best = results[0]
        urls = best.get("urls", {})
        self._urls = {
            "download": urls.get("wss:///ndt/v7/download", ""),
            "upload": urls.get("wss:///ndt/v7/upload", ""),
        }
        if not all(self._urls.values()):
            raise ProviderUnavailableError(tr("o M-Lab não deu os endereços do teste"))
        machine = str(best.get("machine", "")) or None
        location = best.get("location") or {}
        city = location.get("city")
        country = location.get("country")
        place = ", ".join(str(p) for p in (city, country) if p) or None
        return ServerInfo(
            server_id=machine,
            server_name=f"M-Lab {machine}" if machine else "M-Lab",
            server_location=place,
            raw={"machine": machine, "city": city, "country": country},
        )

    async def transfer(
        self, direction: Direction, counter: ByteCounter, stop: asyncio.Event, streams: int
    ) -> None:
        """NDT7 is one connection by design; ``streams`` is ignored."""
        url = self._urls.get(str(direction))
        if not url:
            raise ProviderUnavailableError(tr("prepare() não foi chamado"))
        async with websockets.connect(
            url,
            subprotocols=[websockets.Subprotocol(SUBPROTOCOL)],
            max_size=_MAX_MESSAGE,
            user_agent_header=f"ispbench/{__version__}",
            open_timeout=10,
            compression=None,  # the data is random: compressing it only costs time
            create_connection=_CountingConnection,
        ) as socket:
            if direction is Direction.DOWNLOAD:
                await _download(socket, counter, stop)
            else:
                await _upload(socket, counter, stop)


async def _download(socket: ClientConnection, counter: ByteCounter, stop: asyncio.Event) -> None:
    assert isinstance(socket, _CountingConnection)  # noqa: S101 - create_connection above
    socket.counter = counter
    try:
        async for _ in socket:
            if stop.is_set():
                return
    except websockets.ConnectionClosed:
        return


async def _upload(socket: ClientConnection, counter: ByteCounter, stop: asyncio.Event) -> None:
    size = _MIN_MESSAGE
    block = os.urandom(_MAX_SCALED)
    reader = asyncio.create_task(_drain(socket))
    start = time.perf_counter()
    try:
        while not stop.is_set():
            await socket.send(block[:size])
            counter.add(size)
            # The specification grows messages as the transfer goes, up to 1 MiB; here only
            # while the connection is fast enough for the next size.
            speed = counter.total / (time.perf_counter() - start)
            if size < _MAX_SCALED and counter.total >= 16 * size and speed * _MESSAGE_S > 2 * size:
                size *= 2
            elif size > _MIN_MESSAGE and speed * _MESSAGE_S < size / 2:
                size //= 2  # the first bytes only filled the system's buffers
    except websockets.ConnectionClosed:
        return
    finally:
        reader.cancel()


async def _drain(socket: ClientConnection) -> None:
    """The server sends measurement messages during the upload; read and discard them."""
    try:
        async for _ in socket:
            pass
    except websockets.ConnectionClosed:
        return
