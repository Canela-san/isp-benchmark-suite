"""The terminal speaks the language of the app, its help included."""

from __future__ import annotations

import pytest

from ispbench import config
from ispbench.cli import main


def test_the_help_and_the_messages_follow_the_choice(capsys: pytest.CaptureFixture[str]) -> None:
    config.save(config.Config(language="en"))
    assert main(["--help"]) == 0
    assert "Checks whether this computer is ready to measure" in capsys.readouterr().out
    assert main(["history"]) == 0
    assert "No measurements yet" in capsys.readouterr().out
    config.save(config.Config(language="pt_BR"))
    assert main(["history"]) == 0
    assert "Nenhuma medição ainda" in capsys.readouterr().out
