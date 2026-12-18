from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path

import pytest

from ispbench.storage import Database

FIXTURES = Path(__file__).parent / "fixtures"
LEGACY = FIXTURES / "legacy"


@pytest.fixture(autouse=True)
def isolated_data_dir(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """No test touches the real user folders."""
    folder = tmp_path / "ispbench-data"
    monkeypatch.setenv("ISPBENCH_DATA_DIR", str(folder))
    return folder


@pytest.fixture
def db(tmp_path: Path) -> Iterator[Database]:
    with Database.open(tmp_path / "test.db") as database:
        yield database


@pytest.fixture
def legacy_files() -> list[Path]:
    return sorted(LEGACY.glob("Dataset_*.jsonl"))
