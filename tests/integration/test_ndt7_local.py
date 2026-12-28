"""NDT7 against a local fake of M-Lab: the real one publishes the IP of whoever tests, so the
tests never talk to it."""

from __future__ import annotations

import asyncio
import json
import time
from http import HTTPStatus

import pytest
from websockets.asyncio.server import ServerConnection, serve
from websockets.datastructures import Headers
from websockets.exceptions import ConnectionClosed
from websockets.http11 import Request, Response
from websockets.typing import Subprotocol

from ispbench.domain import Direction, ResultStatus, ThroughputTest
from ispbench.throughput import ProviderUnavailableError, ServerInfo, speed_test
from ispbench.throughput.ndt7 import SUBPROTOCOL, Ndt7Speed

BLOCK = bytes(64 * 1024)


async def _handler(connection: ServerConnection) -> None:
    assert connection.request is not None
    if connection.request.path.endswith("/download"):
        try:
            while True:
                await connection.send(BLOCK)
                await asyncio.sleep(0)
        except ConnectionClosed:
            return
    try:
        async for _message in connection:
            pass
    except ConnectionClosed:
        return


def _locate(port: int):  # type: ignore[no-untyped-def]
    def process_request(connection: ServerConnection, request: Request) -> Response | None:
        if not request.path.startswith("/v2/nearest"):
            return None
        base = f"ws://127.0.0.1:{port}/ndt/v7"
        body = {
            "results": [
                {
                    "machine": "mlab-test",
                    "location": {"city": "Teste", "country": "BR"},
                    "urls": {
                        "wss:///ndt/v7/download": f"{base}/download",
                        "wss:///ndt/v7/upload": f"{base}/upload",
                    },
                }
            ]
        }
        return connection.respond(HTTPStatus.OK, json.dumps(body))

    return process_request


def test_ndt7_download_and_upload() -> None:
    async def scenario() -> tuple[ThroughputTest, ThroughputTest, str | None]:
        holder: dict[str, int] = {}

        def process_request(connection: ServerConnection, request: Request) -> Response | None:
            return _locate(holder["port"])(connection, request)  # type: ignore[no-any-return]

        async with serve(
            _handler,
            "127.0.0.1",
            0,
            subprotocols=[Subprotocol(SUBPROTOCOL)],
            process_request=process_request,
            max_size=None,
        ) as server:
            holder["port"] = next(iter(server.sockets)).getsockname()[1]
            provider = Ndt7Speed(locate_url=f"http://127.0.0.1:{holder['port']}/v2/nearest/ndt")
            info = await provider.prepare()
            results = []
            for direction in (Direction.DOWNLOAD, Direction.UPLOAD):
                results.append(
                    await speed_test(
                        provider,
                        info,
                        direction,
                        duration_s=0.8,
                        streams=4,
                        run_start_ns=time.perf_counter_ns(),
                        warmup_s=0.1,
                        interval_s=0.05,
                    )
                )
            return results[0], results[1], info.server_location

    down, up, place = asyncio.run(scenario())
    assert place == "Teste, BR"
    for test in (down, up):
        assert test.status is ResultStatus.OK, test.error
        assert test.mbps_p50 is not None and test.mbps_p50 > 1
        assert test.streams == 1  # NDT7 is one connection by design
        assert test.server_name == "M-Lab mlab-test"


async def _slow_link(target: int, bytes_per_s: float) -> asyncio.Server:
    """A TCP proxy that lets the bytes through at a steady pace, like a real slow connection."""

    async def forward(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        try:
            while data := await reader.read(16 * 1024):
                writer.write(data)
                await writer.drain()
                await asyncio.sleep(len(data) / bytes_per_s)
        except ConnectionError, asyncio.CancelledError:
            pass
        finally:
            writer.close()

    async def accept(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        upstream_reader, upstream_writer = await asyncio.open_connection("127.0.0.1", target)
        await asyncio.gather(forward(reader, upstream_writer), forward(upstream_reader, writer))

    return await asyncio.start_server(accept, "127.0.0.1", 0)


def test_a_slow_connection_is_measured_without_steps() -> None:
    """M-Lab's messages grow to 1 MiB. Counting whole ones, a steady 20 Mbps connection read
    0, 34, 0, 34 Mbps, and the median was off by half (seen in a real run)."""

    async def scenario() -> ThroughputTest:
        big = bytes(1 << 20)

        async def handler(connection: ServerConnection) -> None:
            try:
                while True:
                    await connection.send(big)
            except ConnectionClosed:
                return

        async with serve(
            handler, "127.0.0.1", 0, subprotocols=[Subprotocol(SUBPROTOCOL)], max_size=None
        ) as server:
            port = next(iter(server.sockets)).getsockname()[1]
            async with await _slow_link(port, 2_500_000) as proxy:
                provider = Ndt7Speed()
                base = f"ws://127.0.0.1:{proxy.sockets[0].getsockname()[1]}"
                provider._urls = {"download": f"{base}/download"}
                return await speed_test(
                    provider,
                    ServerInfo(),
                    Direction.DOWNLOAD,
                    duration_s=1.6,
                    streams=1,
                    run_start_ns=time.perf_counter_ns(),
                    warmup_s=0.4,
                    interval_s=0.2,
                )

    test = asyncio.run(scenario())
    assert test.status is ResultStatus.OK, test.error
    steady = [mbps for t_ms, mbps in test.samples if t_ms > 400]
    assert min(steady) > 0, steady  # 1 MiB takes 0.42 s here: every other sample was empty
    assert test.mbps_p50 is not None and test.mbps_mean is not None
    assert abs(test.mbps_p50 - test.mbps_mean) < 0.35 * test.mbps_mean


def test_the_daily_limit_of_mlab_is_told() -> None:
    """Past it, M-Lab answers 204 with nothing inside."""

    async def ask() -> None:
        def nothing(connection: ServerConnection, request: Request) -> Response:
            del connection, request
            return Response(204, "No Content", Headers(), b"")

        async with serve(_handler, "127.0.0.1", 0, process_request=nothing) as server:
            port = next(iter(server.sockets)).getsockname()[1]
            await Ndt7Speed(locate_url=f"http://127.0.0.1:{port}/v2/nearest/ndt").prepare()

    with pytest.raises(ProviderUnavailableError, match="limite de testes de hoje"):
        asyncio.run(ask())
