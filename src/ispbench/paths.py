"""Where ISP Bench keeps its files (docs/plano/04-dados.md, 4.2).

The locations come from platformdirs, so they follow each system's conventions. Inside an MSIX
package Windows redirects them to the package's private folder, which is removed on uninstall.

``ISPBENCH_DATA_DIR`` overrides every location at once: tests, CI and portable use.
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

from platformdirs import PlatformDirs

_ENV_OVERRIDE = "ISPBENCH_DATA_DIR"
_dirs = PlatformDirs(appname="ispbench", appauthor=False)


def _override() -> Path | None:
    value = os.environ.get(_ENV_OVERRIDE, "").strip()
    return Path(value).expanduser() if value else None


def data_dir() -> Path:
    """The folder of the database and its backups."""
    return _override() or Path(_dirs.user_data_dir)


def config_dir() -> Path:
    override = _override()
    return override / "config" if override else Path(_dirs.user_config_dir)


def log_dir() -> Path:
    override = _override()
    return override / "log" if override else Path(_dirs.user_log_dir)


def database_path() -> Path:
    return data_dir() / "ispbench.db"


def watch_state_path() -> Path:
    """What the outage watch is seeing now (``ispbench.watch.state``)."""
    return data_dir() / "watch.json"


def backup_dir() -> Path:
    """Copies of the database taken before each schema migration."""
    return data_dir() / "backups"


def system_environment() -> dict[str, str]:
    """The environment for a program of the system. The packaged app points the loader at its own
    libraries, and a program started from here must get the system's instead."""
    environment = dict(os.environ)
    if getattr(sys, "frozen", False):
        original = environment.pop("LD_LIBRARY_PATH_ORIG", None)
        environment.pop("LD_LIBRARY_PATH", None)
        if original:
            environment["LD_LIBRARY_PATH"] = original
    return environment
