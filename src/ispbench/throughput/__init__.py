"""Speed tests behind one interface (docs/plano/03-metodologia.md, 3.6).

A provider only moves bytes (``transfer``) and says who it talked to (``prepare``). Timing,
sampling every 250 ms, the warm-up and the summary are the same for all of them, here, so two
providers are measured by the same rules.
"""

from __future__ import annotations

import asyncio
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Protocol

from ispbench.analysis.stats import summarize_throughput
from ispbench.domain import Direction, ResultStatus, ThroughputKind, ThroughputTest
from ispbench.i18n import tr

SAMPLE_INTERVAL_S = 0.25
WARMUP_S = 2.0


class ProviderUnavailableError(RuntimeError):
    """The provider could not be reached or refused the test."""


@dataclass(slots=True)
class ByteCounter:
    total: int = 0
    errors: list[str] = field(default_factory=list)

    def add(self, count: int) -> None:
        self.total += count


@dataclass(frozen=True, slots=True)
class ServerInfo:
    server_id: str | None = None
    server_name: str | None = None
    server_location: str | None = None
    isp_asn: int | None = None
    isp_name: str | None = None
    raw: dict[str, object] = field(default_factory=dict)
    """What the provider said about itself and the connection, without IP or coordinates."""


class ThroughputProvider(Protocol):
    name: str
    """Stored in ``throughput_test.provider``."""
    kind: ThroughputKind
    max_streams: int | None
    """How many connections the provider can use; ``None`` when it takes as many as asked."""

    prepared_for_s: float | None
    """For how long what ``prepare`` returned can be used; ``None`` when it does not expire. The
    runner prepares again when the speed test comes later than that."""

    async def prepare(self) -> ServerInfo: ...

    async def transfer(
        self, direction: Direction, counter: ByteCounter, stop: asyncio.Event, streams: int
    ) -> None:
        """Move bytes in ``direction`` on ``streams`` connections until ``stop`` is set, adding
        each chunk to ``counter`` as it goes."""
        ...


SampleCallback = Callable[[Direction, float, int], None]
"""``(direction, mbps, t_ms)`` for the progress events."""


async def speed_test(
    provider: ThroughputProvider,
    server: ServerInfo,
    direction: Direction,
    *,
    duration_s: float,
    streams: int,
    run_start_ns: int,
    warmup_s: float = WARMUP_S,
    interval_s: float = SAMPLE_INTERVAL_S,
    on_sample: SampleCallback | None = None,
) -> ThroughputTest:
    """Run one direction for ``duration_s`` and summarize it. Never raises for network trouble:
    a test that moved nothing is a failed test with the reason, not 0 Mbps."""
    if provider.max_streams is not None:
        streams = min(streams, provider.max_streams)
    counter = ByteCounter()
    stop = asyncio.Event()
    start_ns = time.perf_counter_ns()
    worker = asyncio.create_task(provider.transfer(direction, counter, stop, streams))
    samples: list[tuple[int, float]] = []
    measured: list[tuple[int, float]] = []
    warm_bytes: int | None = None
    warm_ns = 0
    last_bytes = 0
    last_ns = start_ns
    tick = 0
    try:
        while True:
            tick += 1
            wake = start_ns + round(tick * interval_s * 1e9)
            await asyncio.sleep(max(0.0, (wake - time.perf_counter_ns()) / 1e9))
            now = time.perf_counter_ns()
            # A busy event loop wakes us late. Skip the ticks that already passed instead of
            # catching up with samples a few microseconds apart, which would read as 0 Mbps.
            tick = max(tick, (now - start_ns) // round(interval_s * 1e9))
            if now - last_ns < interval_s * 1e9 / 2 and not worker.done():
                continue
            t_ms = (now - run_start_ns) // 1_000_000
            if samples and t_ms <= samples[-1][0]:
                continue  # one sample per millisecond: the time is the sample's key when stored
            total = counter.total
            mbps = round((total - last_bytes) * 8 / ((now - last_ns) / 1e9) / 1e6, 3)
            samples.append((t_ms, mbps))
            if on_sample is not None:
                on_sample(direction, mbps, t_ms)
            elapsed = (now - start_ns) / 1e9
            if elapsed > warmup_s:
                if warm_bytes is None:
                    warm_bytes, warm_ns = last_bytes, last_ns
                measured.append((t_ms, mbps))
            last_bytes, last_ns = total, now
            if elapsed >= duration_s or worker.done():
                break
    finally:
        stop.set()
        if not worker.done():
            worker.cancel()
        try:
            await asyncio.wait_for(worker, 5)
        except asyncio.CancelledError, TimeoutError:
            pass
        except Exception as exc:
            counter.errors.append(_reason(exc))
    end_ns = last_ns
    # Up to the last sample: closing the connection still brings bytes, and time stopped there.
    measured_bytes = last_bytes - (warm_bytes or 0)
    measured_s = (end_ns - warm_ns) / 1e9 if warm_bytes is not None else 0.0
    summary = summarize_throughput(measured, measured_bytes=measured_bytes, measured_s=measured_s)
    ok = counter.total > 0 and summary.mbps_p50 is not None
    error = None
    if not ok:
        error = counter.errors[0] if counter.errors else tr("nenhum dado transferido")
    return ThroughputTest(
        kind=provider.kind,
        provider=provider.name,
        direction=direction,
        status=ResultStatus.OK if ok else ResultStatus.FAILED,
        server_id=server.server_id,
        server_name=server.server_name,
        server_location=server.server_location,
        streams=streams,
        duration_s=round((end_ns - start_ns) / 1e9, 3),
        bytes=counter.total,
        mbps_mean=summary.mbps_mean if ok else None,
        mbps_p50=summary.mbps_p50 if ok else None,
        mbps_p90=summary.mbps_p90 if ok else None,
        error=error,
        raw=dict(server.raw) or None,
        samples=tuple(samples) if ok else (),
    )


def _reason(exc: BaseException) -> str:
    text = str(exc).strip()
    return f"{type(exc).__name__}: {text}" if text else type(exc).__name__
