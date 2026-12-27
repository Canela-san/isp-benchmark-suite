"""What the app can fill in by itself: the connections in use, the router and the ISP."""

from __future__ import annotations

import asyncio
import re
from dataclasses import dataclass

from ispbench.netinfo import NetContext

BRANDS = (
    ("telefonica", "Vivo"), ("vivo", "Vivo"), ("claro", "Claro"), ("embratel", "Claro"),
    ("tim s", "TIM"), ("tim celular", "TIM"), ("v.tal", "Oi"), ("oi s", "Oi"),
    ("telemar", "Oi"), ("brisanet", "Brisanet"), ("desktop sigmanet", "Desktop"),
    ("algar", "Algar"), ("starlink", "Starlink"), ("space exploration", "Starlink"),
)  # fmt: skip
"""How the biggest ones sign the network, and what people call them."""
_COMPANY = re.compile(
    r"[\s,.-]+(s\.?\s?/?\.?a\.?|ltda\.?|me|epp|eireli|inc\.?|llc|gmbh|ltd\.?)$", re.IGNORECASE
)


@dataclass(frozen=True, slots=True)
class Provider:
    """What is behind the connection, when it can be told."""

    isp: str | None = None
    router: str | None = None


def isp_label(name: str) -> str:
    """``TELEFONICA BRASIL S.A`` is what the network says; ``Vivo`` is on the bill."""
    lowered = name.casefold().strip()
    for start, brand in BRANDS:
        if lowered.startswith(start):
            return brand
    short = name.strip()
    while (cut := _COMPANY.sub("", short)) != short:
        short = cut
    return short.title() if short.isupper() and len(short) > 4 else short


def find_provider(context: NetContext | None, *, ask_internet: bool) -> Provider:
    """The router, asked at home; and the ISP, asked to the server of the speed test, which sees
    from which network the question came."""
    from ispbench.netinfo.router import find_router

    router = isp = None
    if context is not None and context.gateway_v4 is not None:
        found = find_router(context.gateway_v4)
        router = found.name if found is not None else None
    if ask_internet and (context is None or not context.vpn):  # a VPN answers for itself
        seen = _seen_by_the_internet()
        isp = isp_label(seen) if seen else None
    return Provider(isp, router)


def _seen_by_the_internet() -> str | None:
    from ispbench.throughput import ProviderUnavailableError
    from ispbench.throughput.cloudflare import CloudflareSpeed

    async def ask() -> str | None:
        async with asyncio.timeout(6):
            return (await CloudflareSpeed().prepare()).isp_name

    try:
        return asyncio.run(ask())
    except ProviderUnavailableError, TimeoutError, OSError:
        return None


__all__ = ["Provider", "find_provider", "isp_label"]
