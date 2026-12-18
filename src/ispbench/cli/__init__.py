"""The ``ispbench`` command (docs/plano/06-aplicativo.md, 6.10)."""

from ispbench.cli import analyze, data, measure, scenarios  # noqa: F401 - they register commands
from ispbench.cli.base import app, main

__all__ = ["app", "main"]
