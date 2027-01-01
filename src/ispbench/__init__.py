"""ISP Bench: measures the quality of an internet connection over time and compares connections."""

import sys

__version__ = "0.9.1"

APP_NAME = "ISP Bench"
APP_ID = "io.github.canela_san.ISPBench"
"""Reverse-DNS id used by the .desktop file, AppStream, the Wayland app_id and the MSIX package."""

METHOD_VERSION = 1
"""Version of the measurement methodology (docs/plano/03-metodologia.md, 3.15)."""


def _when_used(importing: str | None, _imported: str, _names: tuple[str, ...] | None) -> bool:
    """The modules of the app read the others only when they need them: half of them are not, in
    most commands and until each screen opens. ``ispbench.cli`` is the exception, as importing a
    module there is what registers its commands. See ``ispbench.reading`` and ADR 0028."""
    return (importing or "").startswith("ispbench.") and importing != "ispbench.cli"


sys.set_lazy_imports_filter(_when_used)
sys.set_lazy_imports("all")

__all__ = ["APP_ID", "APP_NAME", "METHOD_VERSION", "__version__"]
