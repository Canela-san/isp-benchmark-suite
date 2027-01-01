"""The command line end to end, on the simulated network: create, measure, look, compare,
report, export and import."""

from __future__ import annotations

import json
import re
from pathlib import Path

import pytest

from ispbench.cli import main
from ispbench.domain import Medium
from ispbench.storage import Database
from tests.conftest import shared_by_09


def run_cli(capsys: pytest.CaptureFixture[str], *args: str) -> tuple[int, str]:
    code = main(list(args))
    return code, capsys.readouterr().out


def test_measure_and_look(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    db = str(tmp_path / "cli.db")
    code, out = run_cli(
        capsys, "scenario", "add", "Casa · Wi-Fi 6E", "--isp", "Operadora X",
        "--plan-down", "300", "--plan-up", "30", "--wifi", "wifi6e", "--band", "6", "--db", db,
    )  # fmt: skip
    assert code == 0, out
    for _ in range(2):
        code, out = run_cli(
            capsys, "run", "--simulate", "--profile", "quick", "--time-scale", "0.02",
            "--progress", "json", "--scenario", "Casa", "--db", db,
        )  # fmt: skip
        assert code == 0, out
        events = [json.loads(line) for line in out.splitlines()]
        assert events[0]["event"] == "run_started"
        summary = events[-1]
        assert summary["event"] == "summary"
        assert summary["download_mbps"] == pytest.approx(300, rel=0.3)

    code, out = run_cli(capsys, "history", "--json", "--db", db)
    runs = json.loads(out)
    assert len(runs) == 2
    short = runs[0]["run_id"].replace("-", "")[-8:]
    code, out = run_cli(capsys, "show", short, "--db", db)
    assert code == 0
    assert "Latência por destino" in out
    assert "Rede simulada" not in out

    code, out = run_cli(capsys, "verdict", "--scenario", "Casa", "--db", db)
    assert code == 0
    assert "Jogos" in out and "poucos dados" in out

    report = tmp_path / "relatorio.html"
    code, out = run_cli(capsys, "report", str(report), "--db", db)
    assert code == 0
    html = report.read_text(encoding="utf-8")
    assert "Casa · Wi-Fi 6E" in html
    # A self-contained file: nothing is loaded from anywhere.
    assert not re.search(r"""(src|href)\s*=\s*["']?https?:""", html)
    assert "@import" not in html
    # The font travels inside the file.
    assert "url(data:font/woff2;base64," in html


def test_export_import_and_tables(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    db = str(tmp_path / "cli.db")
    code, out = run_cli(capsys, "import", str(shared_by_09(tmp_path)), "--db", db)
    assert code == 0, out
    target = tmp_path / "tudo.ispbench"
    code, out = run_cli(capsys, "export", str(target), "--db", db)
    assert code == 0, out
    other = str(tmp_path / "other.db")
    code, out = run_cli(capsys, "import", str(target), "--dry-run", "--db", other)
    assert code == 0
    code, out = run_cli(capsys, "history", "--json", "--db", other)
    assert json.loads(out) == []
    code, out = run_cli(capsys, "import", str(target), "--db", other)
    assert code == 0
    code, out = run_cli(capsys, "history", "--json", "--db", other)
    assert len(json.loads(out)) == 14

    csv_file = tmp_path / "medicoes.csv"
    code, _ = run_cli(capsys, "export", str(csv_file), "--db", db)
    assert code == 0
    assert csv_file.read_text(encoding="utf-8-sig").count("\n") == 15
    json_file = tmp_path / "medicoes.jsonl"
    code, _ = run_cli(capsys, "export", str(json_file), "--db", db)
    assert code == 0
    assert len(json_file.read_text(encoding="utf-8").splitlines()) == 14


def test_compare_with_few_runs(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    path = tmp_path / "cli.db"
    fast = ("--simulate", "--profile", "quick", "--time-scale", "0.01", "--progress", "none")
    for title in ("Casa", "Trabalho"):
        assert run_cli(capsys, "scenario", "add", title, "--db", str(path))[0] == 0
        assert run_cli(capsys, "run", *fast, "--scenario", title, "--db", str(path))[0] == 0
    code, out = run_cli(capsys, "compare", "Casa", "Trabalho", "--json", "--db", str(path))
    assert code == 0, out
    result = json.loads(out)
    assert result["summary"].startswith("Ainda é cedo para concluir")
    assert {m["outcome"] for m in result["metrics"]} <= {"few_data", "no_data"}


def test_two_connections_in_one_test(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    """The cable and then the Wi-Fi, in one command, compared inside the same scenario."""
    db = str(tmp_path / "cli.db")
    fast = ("--simulate", "--sim-preset", "cable-and-wifi", "-p", "quick", "--time-scale", "0.01")
    assert run_cli(capsys, "scenario", "add", "Casa", "--db", db)[0] == 0
    code, out = run_cli(capsys, "run", *fast, "--via", "all", "--progress", "json", "--db", db)
    assert code == 0, out
    events = [json.loads(line) for line in out.splitlines()]
    kinds = [e["event"] for e in events]
    assert kinds.count("finished") == kinds.count("summary") == 2
    assert [e["name"] for e in events if e["event"] == "connection_started"] == ["Cabo", "Wi-Fi"]
    with Database.open(Path(db)) as opened:
        runs = opened.runs.select(newest_first=False)
        assert [r.iface_kind for r in runs] == [Medium.ETHERNET, Medium.WIFI]
        assert opened.runs.together(runs[1]) == [r.id for r in runs]
        assert not any(set(r.flags) & {"medium_mismatch", "context_changed"} for r in runs)
    code, out = run_cli(capsys, "run", *fast, "--via", "wifi", "--db", db)
    assert code == 0 and "Medição concluída" in out
    code, out = run_cli(capsys, "compare", "Casa", "--json", "--db", db)
    assert code == 0, out
    result = json.loads(out)
    assert (result["a"]["connection"], result["a"]["runs"]) == ("Cabo", 1)
    assert (result["b"]["connection"], result["b"]["runs"]) == ("Wi-Fi 6 (5 GHz)", 2)
    code, out = run_cli(capsys, "verdict", "--connection", "cabo", "--db", db)
    assert code == 0 and "Casa · Cabo" in out and "Wi-Fi" not in out
    code, out = run_cli(capsys, "history", "--db", db)
    assert "Conexão" in out and "Wi-Fi 6" in out
    page = tmp_path / "r.html"
    assert run_cli(capsys, "report", str(page), "--db", db)[0] == 0
    html = page.read_text(encoding="utf-8")
    assert "A: Casa · Cabo (1 medição em 1 dia) · B: Casa · Wi-Fi 6 (5 GHz)" in html
    assert main(["run", *fast, "--via", "celular", "--db", db]) == 2
    assert "Ligadas: sim0, sim1" in capsys.readouterr().err


def test_unknown_scenario_is_a_clear_error(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    code = main(["compare", "nada", "coisa", "--db", str(tmp_path / "cli.db")])
    captured = capsys.readouterr()
    assert code == 2
    assert "Erro:" in captured.err + captured.out


@pytest.mark.parametrize("sent", ["cancel\n", "\ufeffcancel\r\n"], ids=["plain", "byte-order-mark"])
def test_the_app_can_cancel_a_run_through_standard_input(tmp_path: Path, sent: str) -> None:
    """``--control`` reads commands from stdin: "cancel" stops the run and keeps what was
    measured; the end of the input alone does not (the app may close while a run goes on).
    PowerShell writes a byte-order mark before the first line; it must not hide the command."""
    import subprocess
    import sys

    db_file = tmp_path / "control.db"
    command = [
        sys.executable, "-m", "ispbench", "run", "--simulate", "--db", str(db_file),
        "--progress", "json", "--control", "--profile", "quick", "--time-scale", "0.3",
    ]  # fmt: skip
    with subprocess.Popen(  # noqa: S603 - our own command
        command, stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True, encoding="utf-8"
    ) as process:
        assert process.stdin is not None and process.stdout is not None
        events = []
        for line in process.stdout:
            if not line.startswith("{"):
                continue  # "Criei o cenário..." and other plain lines
            event = json.loads(line)
            events.append(event)
            if event["event"] == "latency":
                process.stdin.write(sent)
                process.stdin.flush()
                break
        events += [json.loads(line) for line in process.stdout if line.startswith("{")]
        process.stdin.close()
        assert process.wait(timeout=60) == 130
    finished = [e for e in events if e["event"] == "finished"]
    assert finished and finished[0]["status"] == "cancelled"
    from ispbench.storage import Database

    with Database.open(db_file) as db:
        run = db.runs.get(finished[0]["run_id"])
        assert run is not None
        assert str(run.status) == "cancelled"


def test_unknown_simulated_network(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    code = main(["run", "--simulate", "--db", str(tmp_path / "x.db"), "--sim-preset", "nope"])
    captured = capsys.readouterr()
    assert code == 2
    assert "rede simulada desconhecida" in captured.err + captured.out


def measured_twice(db: str, capsys: pytest.CaptureFixture[str]) -> list[str]:
    """Two runs in the scenario "Casa"; their short ids, newest first."""
    code, out = run_cli(capsys, "scenario", "add", "Casa", "--wifi", "wifi6e", "--db", db)
    assert code == 0, out
    for _ in range(2):
        code, out = run_cli(
            capsys, "run", "--simulate", "--profile", "quick", "--time-scale", "0.006",
            "--progress", "json", "--scenario", "Casa", "--db", db,
        )  # fmt: skip
        assert code == 0, out
    _, out = run_cli(capsys, "history", "--json", "--db", db)
    return [run["run_id"].replace("-", "")[-8:] for run in json.loads(out)]


def listed(db: str, capsys: pytest.CaptureFixture[str], *args: str) -> int:
    code, out = run_cli(capsys, "history", "--json", *args, "--db", db)
    assert code == 0, out
    return len(json.loads(out))


def test_the_trash_from_the_command_line(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    db = str(tmp_path / "cli.db")
    new, old = measured_twice(db, capsys)
    code, out = run_cli(capsys, "delete", old, "--db", db)
    assert code == 0 and "1 medição foi para a lixeira" in out
    assert listed(db, capsys) == 1
    code, out = run_cli(capsys, "trash", "--db", db)
    assert code == 0 and old in out and new not in out
    code, out = run_cli(capsys, "trash", "restore", new, "--db", db)
    assert code != 0  # it is not there
    code, out = run_cli(capsys, "trash", "restore", old, "--db", db)
    assert code == 0 and listed(db, capsys) == 2
    run_cli(capsys, "delete", old, new, "--db", db)
    code, out = run_cli(capsys, "trash", "empty", "--yes", "--db", db)
    assert code == 0 and "2 medições apagadas de vez" in out
    _, out = run_cli(capsys, "trash", "--db", db)
    assert "vazia" in out


def test_set_aside_move_and_filter(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    db = str(tmp_path / "cli.db")
    new, old = measured_twice(db, capsys)
    code, out = run_cli(capsys, "ignore", old, "--db", db)
    assert code == 0 and "não conta mais" in out
    _, out = run_cli(capsys, "history", "--db", db)
    assert "desconsiderada" in out and old in out and new in out  # in 80 columns
    code, out = run_cli(capsys, "ignore", old, "--undo", "--db", db)
    assert code == 0 and "voltou a contar" in out

    run_cli(capsys, "scenario", "add", "Depois da troca", "--wifi", "wifi6e", "--db", db)
    code, out = run_cli(capsys, "move", new, "--to", "Depois", "--db", db)
    assert code == 0 and "Depois da troca" in out
    assert listed(db, capsys, "--scenario", "Depois") == 1

    assert listed(db, capsys, "--computer", "notebook simulado") == 2
    assert listed(db, capsys, "--adapter", "ax211", "--network", "rede sim") == 2
    assert listed(db, capsys, "--computer", "outro") == 0
    code, out = run_cli(capsys, "show", new, "--db", db)
    text = " ".join(out.split())  # wherever the lines broke
    assert "Intel Wi-Fi 6E AX211" in text and "Simulada AX3000" in text
    assert "02:00:00" not in out


def test_the_computer_gets_a_name(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    db = str(tmp_path / "cli.db")
    code, out = run_cli(capsys, "computer", "--name", "PC do escritório", "--db", db)
    assert code == 0, out
    code, out = run_cli(capsys, "computer", "--db", db)
    assert code == 0 and "PC do escritório" in out


def test_what_the_disk_refuses_is_said_in_a_sentence(
    example_path: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """A folder that cannot be made, a file that is no database, a number out of the calendar."""
    wall = tmp_path / "arquivo"
    wall.write_text("não sou uma pasta nem um banco de dados", encoding="utf-8")
    db = ["--db", str(example_path)]
    for args in (
        ["report", str(wall / "x.html"), *db],
        ["export", str(wall / "x.ispbench"), *db],
        ["history", "--db", str(wall)],
        ["campaign", "pause", "--hours", "1e12"],
    ):
        assert main(args) != 0
        said = capsys.readouterr().err
        assert said.strip() and "Traceback" not in said, args
