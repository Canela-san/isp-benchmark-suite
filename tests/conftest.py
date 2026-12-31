from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path

import pytest

from ispbench import example, i18n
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


@pytest.fixture(scope="session")
def example_path(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """Six weeks of two made-up ISPs, by cable and Wi-Fi in four rooms, made once."""
    return example.create(tmp_path_factory.mktemp("example") / "example.db", per_day=6)


@pytest.fixture(autouse=True)
def in_portuguese(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    """The language of the texts the tests look for, whatever the system speaks. The terminal
    changes it for the whole program, so it is also put back."""
    monkeypatch.setenv("LC_ALL", "pt_BR.UTF-8")
    i18n.set_language("pt_BR")
    yield
    i18n.set_language("pt_BR")
