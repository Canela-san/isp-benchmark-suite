"""Where ISP Bench keeps its files (docs/plano/04-dados.md, 4.2).

The locations come from platformdirs, so they follow each system's conventions. Inside an MSIX
package Windows redirects them to the package's private folder, which is removed on uninstall.

``ISPBENCH_DATA_DIR`` overrides every location at once: tests, CI and portable use.
"""

from __future__ import annotations

import os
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


def backup_dir() -> Path:
    """Copies of the database taken before each schema migration."""
    return data_dir() / "backups"
