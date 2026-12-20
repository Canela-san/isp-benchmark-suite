"""What every screen shares: the database, the person's choices, the theme, and the signals that
tell the screens to refresh."""

from __future__ import annotations

import os
from pathlib import Path

from PySide6.QtCore import QObject, Signal

from ispbench import config as config_module
from ispbench import paths
from ispbench.domain import Scenario
from ispbench.gui.theme import Tokens
from ispbench.storage import Database


class AppContext(QObject):
    data_changed = Signal()
    """Runs or scenarios were added, changed or removed."""
    active_changed = Signal()
    """Another scenario became the active one."""

    def __init__(self, tokens: Tokens, settings: config_module.Config, db_path: Path) -> None:
        super().__init__()
        self.tokens = tokens
        self.config = settings
        self.db_path = db_path
        self.db = Database.open(db_path)
        # A demo or a test measures a simulated network instead of the real one.
        self.simulate = os.environ.get("ISPBENCH_SIMULATE", "") not in ("", "0")
        self.sim_preset = os.environ.get("ISPBENCH_SIM_PRESET") or None
        self.sim_scale = os.environ.get("ISPBENCH_SIM_SCALE") or None

    @classmethod
    def create(cls, tokens: Tokens) -> AppContext:
        return cls(tokens, config_module.load(), paths.database_path())

    def save_config(self, settings: config_module.Config) -> None:
        self.config = settings
        config_module.save(settings)

    # --- the active scenario --------------------------------------------------------------------

    def active_scenario(self) -> Scenario | None:
        """The scenario of the manual measurements: the chosen one, or else the first."""
        chosen = self.config.active_scenario
        if chosen:
            scenario = self.db.scenarios.get(chosen)
            if scenario is not None and not scenario.archived:
                return scenario
        scenarios = self.db.scenarios.list()
        return scenarios[0] if scenarios else None

    def set_active(self, scenario_id: str | None) -> None:
        if scenario_id == self.config.active_scenario:
            return
        self.save_config(self.config.with_(active_scenario=scenario_id))
        self.active_changed.emit()

    def close(self) -> None:
        self.db.close()
