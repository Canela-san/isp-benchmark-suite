"""The ``ispbench`` command (docs/plano/06-aplicativo.md, 6.10)."""

from ispbench.cli import (  # noqa: F401 - they register commands
    analyze,
    backup,
    campaigns,
    completion,
    data,
    events,
    explore,
    lan,
    measure,
    rooms,
    scenarios,
    tools,
    watch,
)
from ispbench.cli.base import app, main

__all__ = ["app", "main"]
