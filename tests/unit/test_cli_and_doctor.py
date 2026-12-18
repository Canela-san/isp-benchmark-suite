from __future__ import annotations

import json
from pathlib import Path

import pytest

from ispbench import __version__, doctor
from ispbench.cli import main
from ispbench.doctor import Check, Level, Report, run_checks


def test_version(capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["--version"]) == 0
    assert capsys.readouterr().out.strip() == f"ISP Bench {__version__}"


def test_no_arguments_shows_help(capsys: pytest.CaptureFixture[str]) -> None:
    assert main([]) != 0 or "doctor" in capsys.readouterr().out


def test_doctor_json_and_output_file(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    target = tmp_path / "out" / "doctor.json"
    code = main(["doctor", "--json", "--output", str(target)])
    printed = json.loads(capsys.readouterr().out)
    saved = json.loads(target.read_text(encoding="utf-8"))
    assert printed == saved
    assert printed["version"] == __version__
    assert printed["install"] == "python"
    ids = {c["id"] for c in printed["checks"]}
    assert {"data_dir", "sqlite", "database", "icmp", "wifi", "route", "scheduler"} == ids
    assert code == (0 if printed["ok"] else 1)


def test_doctor_human_output(capsys: pytest.CaptureFixture[str]) -> None:
    main(["doctor"])
    out = capsys.readouterr().out
    assert "Pasta de dados" in out
    assert "Banco de dados (SQLite)" in out


def test_unwritable_data_dir_is_an_error(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    blocker = tmp_path / "a-file"
    blocker.write_text("not a folder")
    monkeypatch.setenv("ISPBENCH_DATA_DIR", str(blocker / "inside"))
    check = doctor.check_data_dir()
    assert check.level is Level.ERROR
    assert "ISPBENCH_DATA_DIR" in check.hint


def test_database_check_reads_without_creating(isolated_data_dir: Path) -> None:
    assert doctor.check_database().level is Level.INFO
    assert not (isolated_data_dir / "ispbench.db").exists()


def test_a_crashing_check_does_not_hide_the_others(monkeypatch: pytest.MonkeyPatch) -> None:
    def broken() -> Check:
        raise RuntimeError("boom")

    monkeypatch.setattr(doctor, "CHECKS", (broken, doctor.check_sqlite))
    report = run_checks()
    assert [c.level for c in report.checks] == [Level.ERROR, Level.OK]
    assert not report.ok


def test_warnings_do_not_fail_the_report() -> None:
    report = Report("1", "3.15", "Linux", "python", (Check("x", "X", Level.WARNING, "hmm"),))
    assert report.ok
    assert report.as_dict()["ok"] is True


def test_import_then_list(capsys: pytest.CaptureFixture[str], legacy_files: list[Path]) -> None:
    files = [str(p) for p in legacy_files]
    assert main(["import-legacy", "--dry-run", *files]) == 0
    assert "Simulação" in capsys.readouterr().out
    assert main(["scenario", "list", "--json"]) == 0
    assert json.loads(capsys.readouterr().out) == []

    assert main(["import-legacy", *files]) == 0
    captured = capsys.readouterr()
    assert "8 medições importadas" in captured.out
    assert "linha 2" in captured.err  # the broken file's bad line is reported

    assert main(["scenario", "list", "--json"]) == 0
    listed = json.loads(capsys.readouterr().out)
    assert sorted(s["runs"] for s in listed) == [1, 3, 4]
    assert {s["origin"] for s in listed} == {"legacy"}


def test_newer_database_gives_a_sentence_not_a_traceback(
    isolated_data_dir: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    import sqlite3

    isolated_data_dir.mkdir(parents=True)
    conn = sqlite3.connect(isolated_data_dir / "ispbench.db")
    conn.execute("PRAGMA user_version = 99")
    conn.close()
    assert main(["scenario", "list"]) == 2
    assert "atualize" in capsys.readouterr().err
