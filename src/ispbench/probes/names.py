"""Real sites that few people open, to time a DNS on what it does not know by heart.

Asking only for famous names hides the difference a person feels: every DNS has those in memory.
For these it has to go and look, unless some other customer asked in the last minutes, which is
also what happens in real life. Only the address is asked: no site here is ever opened.

The list is long on purpose: a DNS remembers for hours who answers for a domain it looked up. With
a hundred sites, an afternoon of tests taught them all to a slow server, and it looked fast.
``scripts/less_visited.py`` tells which ones no longer exist.

Invented names inside famous domains would always be new, but they are easier than real life (the
DNS already knows who answers for the domain), and a signed domain can be denied from memory.
"""

from __future__ import annotations

import random
from importlib import resources

LESS_VISITED = tuple(
    resources.files("ispbench.data")
    .joinpath("less_visited.txt")
    .read_text(encoding="ascii")
    .split()
)


def less_visited(count: int, servers: int = 2) -> list[tuple[str, ...]]:
    """The same names for every server, drawn now, each one starting at a different point.

    The order matters when a server is only a front for another (a router that forwards to
    Cloudflare, say): whoever asks second finds the answer ready. Starting apart, each gets its
    share of the first times."""
    names = random.sample(LESS_VISITED, min(count, len(LESS_VISITED)))
    starts = (round(i * len(names) / servers) for i in range(servers))
    return [tuple(names[start:] + names[:start]) for start in starts]
