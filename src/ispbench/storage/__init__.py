"""SQLite storage: one database per user, outside the repository (docs/plano/04-dados.md)."""

from ispbench.storage.database import Database, SQLiteTooOldError, connect, transaction
from ispbench.storage.migrations import SchemaTooNewError

__all__ = ["Database", "SQLiteTooOldError", "SchemaTooNewError", "connect", "transaction"]
