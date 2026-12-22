"""A run between two computers of the same home: the engine of every other run, with the partner in
the place of the internet."""

from __future__ import annotations

import asyncio
from dataclasses import replace
from typing import Any

from ispbench.domain import ProbeKind, RunBundle, flags
from ispbench.lan.client import PartnerEcho
from ispbench.probes import ProbeResult
from ispbench.runner.core import Runner, SeriesPlan
from ispbench.runner.toolkit import Toolkit
from ispbench.targets import GATEWAY, PARTNER


class LanRunner(Runner):
    def __init__(self, toolkit: Toolkit, *args: Any, echo: PartnerEcho, **kwargs: Any) -> None:
        super().__init__(toolkit, *args, **kwargs)
        self.echo = echo

    async def _prepare(self) -> None:
        kit = self.kit
        context = await asyncio.to_thread(kit.context)
        self._ctx_start = context
        self._emit("context", **context.public())
        await self._prepare_server()
        partner = SeriesPlan(PARTNER, "", ProbeKind.ECHO)
        plans = [partner]
        if context.gateway_v4 is not None and kit.icmp is not None:
            plans.insert(0, SeriesPlan(GATEWAY, context.gateway_v4, ProbeKind.ICMP))
        self._idle_plans = plans
        self._load_plans = list(plans)

    async def _probe(self, plan: SeriesPlan) -> ProbeResult:
        if plan.target_id == PARTNER:
            return await self.echo.echo(self.spec.timeout_s)
        return await super()._probe(plan)

    def _finish(self, *, cancelled: bool) -> RunBundle:
        """A partner that stopped answering says nothing about the internet."""
        bundle = super()._finish(cancelled=cancelled)
        kept = tuple(f for f in bundle.run.flags if f != flags.NO_NETWORK)
        return replace(bundle, run=replace(bundle.run, flags=kept))
