"""NDT7 against a local fake of M-Lab: the real one publishes the IP of whoever tests, so the
tests never talk to it."""

from __future__ import annotations

import asyncio
import json
import time
from http import HTTPStatus

from websockets.asyncio.server import ServerConnection, serve
from websockets.exceptions import ConnectionClosed
from websockets.http11 import Request, Response
from websockets.typing import Subprotocol

from ispbench.domain import Direction, ResultStatus, ThroughputTest
from ispbench.throughput import speed_test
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
