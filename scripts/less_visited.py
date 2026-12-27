"""Which sites of ``less_visited.txt`` no longer exist (docs/metodologia.md, "Aviso do DNS").

    uv run python scripts/less_visited.py            # lists the ones without an address
    uv run python scripts/less_visited.py --update   # and takes them out of the list

A name that is gone counts as unanswered for every DNS alike, so a few do no harm. The list is
made of city halls (the names follow the public list of cities of IBGE), universities, newspapers
and free software projects. Only addresses are asked, to two public servers; no site is opened.
"""

from __future__ import annotations

import argparse
import asyncio
from pathlib import Path

from ispbench.probes.names import LESS_VISITED
from ispbench.probes.net import resolve_at

LIST = Path(__file__).resolve().parents[1] / "src" / "ispbench" / "data" / "less_visited.txt"
SERVERS = ("8.8.8.8", "1.1.1.1")
AT_ONCE = 40


async def missing() -> list[str]:
    limit = asyncio.Semaphore(AT_ONCE)

    async def gone(name: str) -> bool:
        async with limit:
            for server in SERVERS * 2:  # a lost answer is not a dead site
                if await resolve_at(server, name, timeout=3.0):
                    return False
            return True

    answers = await asyncio.gather(*(gone(name) for name in LESS_VISITED))
    return [name for name, dead in zip(LESS_VISITED, answers, strict=True) if dead]


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--update", action="store_true")
    update = parser.parse_args().update
    dead = asyncio.run(missing())
    for name in dead:
        print(name)
    print(f"{len(dead)} de {len(LESS_VISITED)} sem endereço")
    if update and dead:
        LIST.write_text("\n".join(n for n in LESS_VISITED if n not in dead) + "\n", "ascii")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
