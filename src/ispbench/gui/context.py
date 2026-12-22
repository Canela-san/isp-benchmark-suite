"""What every screen shares: the database, the person's choices, the theme, and the signals that
tell the screens to refresh."""

from __future__ import annotations

import contextlib
import os
from collections.abc import Callable
from pathlib import Path

from PySide6.QtCore import QObject, QTimer, Signal

from ispbench import config as config_module
from ispbench import paths
from ispbench.campaigns import service
from ispbench.campaigns.schedule import MemoryScheduler, Scheduler, SchedulerError, system_scheduler
from ispbench.domain import Scenario
from ispbench.gui.theme import Tokens
from ispbench.storage import Database

WATCH_MS = 5000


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
        self.scheduler: Callable[[], Scheduler] = system_scheduler
        """The system's scheduler, for the campaigns; raises ``SchedulerError`` without one."""
        if self.simulate:
            demo = MemoryScheduler()
            self.scheduler = lambda: demo
        self.measuring: Callable[[], bool] = lambda: False
        """Whether this window is measuring; the main window says."""
        self._seen = self._data_version()
        self._watch = QTimer(self)
        self._watch.setInterval(WATCH_MS)
        self._watch.timeout.connect(self._look_outside)
        self._watch.start()
        self.data_changed.connect(self._noted)

    @classmethod
    def create(cls, tokens: Tokens) -> AppContext:
        return cls(tokens, config_module.load(), paths.database_path())

    # --- changes made by others -----------------------------------------------------------------

    def _data_version(self) -> int:
        """Changes when another connection writes: the command line, a run left going without the
        window. Our own writes do not count."""
        return int(self.db.conn.execute("PRAGMA data_version").fetchone()[0])

    def _noted(self) -> None:
        self._seen = self._data_version()

    def _look_outside(self) -> None:
        if self.measuring():
            return  # our own run writes at the end, and the window refreshes then
        if self._data_version() != self._seen:
            self.data_changed.emit()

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

    def unschedule(self, scenario_id: str | None = None) -> None:
        """Before deleting a scenario (or everything): its campaigns leave the system too. Left
        behind, a timer would only find nothing to do and remove itself."""
        if self.db.campaigns.list(scenario_id=scenario_id):
            with contextlib.suppress(SchedulerError):
                service.unschedule_all(self.db, self.scheduler(), scenario_id)

    def close(self) -> None:
        self._watch.stop()
        self.db.close()
