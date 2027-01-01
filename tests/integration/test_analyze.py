"""``ispbench analyze``: the same numbers as the analysis screen, for the terminal and for files."""

from __future__ import annotations

import csv
import json
import os
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest
from typer.testing import CliRunner

from ispbench.cli import app
from ispbench.explore.answer import answer
from ispbench.explore.export import document
from ispbench.explore.panels import READY, ready
from ispbench.explore.table import load
from ispbench.storage import Database


def run(path: Path, *args: str, code: int = 0) -> str:
    done = CliRunner().invoke(app, ["analyze", *args, "--db", str(path)])
    assert done.exit_code == code, f"{done.output}\n{done.exception}"
    return f"{done.output}{done.exception or ''}"


def asked(path: Path, *args: str) -> dict[str, Any]:
    found: dict[str, Any] = json.loads(run(path, *args, "--json"))
    return found


@pytest.mark.parametrize("key", [panel.key for panel in READY])
def test_the_terminal_and_the_screen_say_the_same(example_path: Path, key: str) -> None:
    with Database.open(example_path) as db:
        table = load(db)
        screen = document(answer(table, ready(key, table)))
    terminal = asked(example_path, key)
    assert terminal["sides"] == json.loads(json.dumps(screen["sides"]))
    assert terminal["comparisons"] == json.loads(json.dumps(screen["comparisons"]))
    assert terminal["headline"] == screen["headline"]
    assert [c["title"] for c in terminal["charts"]] == [c["title"] for c in screen["charts"]]


def test_the_conclusion_in_words(example_path: Path) -> None:
    said = run(example_path, "Operadoras")
    assert "Operadora B é melhor em download e upload" in " ".join(said.split())
    assert "Estabilidade" in said


def test_only_what_was_asked_for(example_path: Path) -> None:
    everything = asked(example_path, "free")
    some = asked(example_path, "free", "-f", "cômodo=Quarto,Sala", "-f", "download>=100",
                 "--split", "cômodo", "--metric", "latência")  # fmt: skip
    assert {s["name"] for s in some["sides"]} == {"Quarto", "Sala"}
    assert 0 < some["runs"]["shown"] < everything["runs"]["shown"]
    cable = asked(example_path, "free", "--connection", "cabo")
    assert all("Wi-Fi" not in s["name"] for s in cable["sides"])
    night = asked(
        example_path,
        "--side",
        "Noite: período do dia=noite",
        "--side",
        "Manhã: período do dia=manhã",
    )
    assert [s["name"] for s in night["sides"]] == ["Noite", "Manhã"]


def test_files(example_path: Path, tmp_path: Path) -> None:
    for kind in ("html", "json", "csv"):
        run(example_path, "isps", "--out", str(tmp_path / f"x.{kind}"))
    page = (tmp_path / "x.html").read_text("utf-8")
    assert "<svg" in page and "Operadora B é melhor em download e upload" in page
    assert "http://" not in page.replace("http://www.w3.org", "")  # it opens without internet
    text = (tmp_path / "x.csv").read_text("utf-8-sig")
    rows = list(csv.reader(text.splitlines(), delimiter=";"))
    shown = asked(example_path, "isps")["runs"]["shown"]
    assert len(rows) == shown + 1
    assert json.loads((tmp_path / "x.json").read_text("utf-8"))["sides"]


def test_what_it_does_not_know_is_said(example_path: Path, tmp_path: Path) -> None:
    assert "não" in run(example_path, "isps", "-f", "cor=azul", code=1).lower()
    assert "use .html" in run(example_path, "--out", str(tmp_path / "x.docx"), code=1)
    listed = run(example_path, "--list")
    assert all(panel.title in listed for panel in READY)


def test_drawings_without_a_display(example_path: Path, tmp_path: Path) -> None:
    """By SSH there is no screen, and some desktops choose a platform for every program."""
    pytest.importorskip("PySide6")
    target = tmp_path / "sem-tela.png"
    bare = {k: v for k, v in os.environ.items() if k not in ("DISPLAY", "WAYLAND_DISPLAY")}
    done = subprocess.run(  # noqa: S603 - our own program
        [sys.executable, "-m", "ispbench", "analyze", "isps", "--db", str(example_path),
         "--out", str(target)],
        env={**bare, "QT_QPA_PLATFORM": "wayland;xcb"}, capture_output=True, text=True, timeout=60,
        check=False,
    )  # fmt: skip
    assert done.returncode == 0, done.stderr
    assert target.read_bytes().startswith(b"\x89PNG")
