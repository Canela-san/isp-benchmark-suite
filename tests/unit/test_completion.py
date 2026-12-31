"""Tab in the terminal: the scripts know every command, option and choice, and the shells take
them."""

from __future__ import annotations

import os
import shutil
import subprocess
from pathlib import Path

import pytest
from typer.main import get_command

from ispbench.cli import app, main
from ispbench.cli.completion import Shell, bash, every, fish, tree, zsh


def script(shell: Shell, folder: Path) -> Path:
    root = tree(get_command(app))
    path = folder / f"ispbench.{shell}"
    path.write_text({Shell.BASH: bash, Shell.ZSH: zsh, Shell.FISH: fish}[shell](root), "utf-8")
    return path


def test_every_command_is_there(capsys: pytest.CaptureFixture[str]) -> None:
    paths = [" ".join(n.path) for n in every(tree(get_command(app)))]
    assert "scenario add" in paths and "run" in paths and "tool dns" in paths
    for shell in Shell:
        assert main(["completion", shell.value]) == 0
        text = capsys.readouterr().out
        assert all(path in text for path in paths)


def said(*command: str) -> list[str]:
    done = subprocess.run(  # noqa: S603 - the shells of this computer
        command, capture_output=True, text=True, check=True, env={"HOME": "/", "PATH": os.defpath}
    )
    assert not done.stderr
    return done.stdout.splitlines()


def ask_bash(path: Path, *typed: str) -> list[str]:
    words = " ".join(f"'{w}'" for w in ("ispbench", *typed))
    code = (f"source '{path}'; COMP_WORDS=({words}); COMP_CWORD={len(typed)}; _ispbench; "
            'printf "%s\\n" "${COMPREPLY[@]}"')  # fmt: skip
    return [line for line in said("bash", "-c", code) if line]


@pytest.mark.skipif(not Path("/bin/bash").exists(), reason="needs bash 4 or newer")
def test_bash(tmp_path: Path) -> None:
    path = script(Shell.BASH, tmp_path)
    assert ask_bash(path, "sc") == ["scenario"]
    assert set(ask_bash(path, "scenario", "a")) == {"add", "archive"}
    assert "--profile" in ask_bash(path, "run", "--p")
    assert ask_bash(path, "run", "--profile", "st") == ["standard", "stability"]
    assert ask_bash(path, "run", "--db", "") == []  # left to the files
    assert ask_bash(path, "completion", "f") == ["fish"]


def ask_fish(path: Path, typed: str) -> list[str]:
    lines = said("fish", "--no-config", "-c", f"source '{path}'; complete -C '{typed}'")
    return [line.split("\t")[0] for line in lines]


@pytest.mark.skipif(shutil.which("fish") is None, reason="needs fish")
def test_fish(tmp_path: Path) -> None:
    path = script(Shell.FISH, tmp_path)
    assert ask_fish(path, "ispbench sc") == ["scenario"]
    assert set(ask_fish(path, "ispbench scenario a")) == {"add", "archive"}
    assert "--profile" in ask_fish(path, "ispbench run --p")
    assert set(ask_fish(path, "ispbench run --profile st")) == {"standard", "stability"}


@pytest.mark.skipif(shutil.which("zsh") is None, reason="needs zsh")
def test_zsh_reads_it(tmp_path: Path) -> None:
    path = script(Shell.ZSH, tmp_path)
    assert said("zsh", "-n", str(path)) == []
