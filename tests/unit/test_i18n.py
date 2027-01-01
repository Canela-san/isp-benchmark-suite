"""Languages: every text of the code has its translation, and numbers follow the language."""

from __future__ import annotations

import sys
from datetime import datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest

from ispbench import i18n, labels, textfmt
from ispbench.domain import Medium, WifiStandard

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts"))

import i18n as catalog_tool  # noqa: E402  - scripts/i18n.py


@pytest.fixture(autouse=True)
def portuguese() -> object:
    i18n.set_language("pt_BR")
    yield None
    i18n.set_language("pt_BR")


@pytest.mark.parametrize("code", [p.stem for p in (catalog_tool.LOCALE).glob("*.json")])
def test_every_text_has_a_translation(code: str) -> None:
    missing, extra, wrong = catalog_tool.check(code)
    assert not missing, f"sem tradução em {code}: {missing[:10]}"
    assert not wrong, f"campos diferentes em {code}: {wrong[:10]}"
    assert not extra, f"traduções que o código não usa mais em {code}: {extra[:10]}"


def test_the_extractor_finds_marked_texts() -> None:
    found = catalog_tool.texts()
    assert "Testar agora" in found  # tr()
    assert "Cabo coaxial" in found  # N_()
    assert "{n} medições" in found  # trn(), plural
    assert "Jogos online" in found  # thresholds.toml


def test_switching_and_falling_back() -> None:
    assert i18n.tr("Testar agora") == "Testar agora"
    i18n.set_language("en")
    assert i18n.tr("Testar agora") == "Test now"
    assert i18n.tr("um texto que não existe") == "um texto que não existe"
    assert i18n.trn("{n} medição", "{n} medições", 1).format(n=1) == "1 measurement"
    assert i18n.trn("{n} medição", "{n} medições", 3).format(n=3) == "3 measurements"
    with i18n.using("pt_BR"):
        assert i18n.tr("Testar agora") == "Testar agora"
    assert i18n.language() == "en"


@pytest.mark.parametrize(
    ("code", "expected"),
    [
        ("pt", "pt_BR"),
        ("pt-BR", "pt_BR"),
        ("pt_PT.UTF-8", "pt_BR"),
        ("en_US", "en"),
        ("de", "pt_BR"),
        (None, "pt_BR"),
    ],
)
def test_normalize(code: str | None, expected: str) -> None:
    assert i18n.normalize(code) == expected


def test_system_language(monkeypatch: pytest.MonkeyPatch) -> None:
    for name in ("LC_ALL", "LC_MESSAGES", "LANG", "LANGUAGE"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("LANG", "pt_BR.UTF-8")
    assert i18n.system_language() == "pt_BR"
    monkeypatch.setenv("LANG", "en_GB.UTF-8")
    assert i18n.system_language() == "en"


def test_numbers_and_dates_follow_the_language() -> None:
    moment = datetime(2026, 12, 17, 22, 14, tzinfo=ZoneInfo("America/Sao_Paulo"))
    assert textfmt.mbps(1486.2) == "1.486 Mbps"
    assert textfmt.ms(31.25) == "31,2 ms"
    assert textfmt.when(moment) == "17/12 às 22:14"
    i18n.set_language("en")
    assert textfmt.mbps(1486.2) == "1,486 Mbps"
    assert textfmt.ms(31.25) == "31.2 ms"
    assert textfmt.when(moment) == "Dec 17, 22:14"
    assert textfmt.day(moment) == "Dec 17"


def test_relative_times() -> None:
    now = datetime(2026, 12, 17, 22, 14, tzinfo=ZoneInfo("America/Sao_Paulo"))
    assert textfmt.ago(now - timedelta(seconds=20), now) == "agora"
    assert textfmt.ago(now - timedelta(minutes=5), now) == "há 5 min"
    assert textfmt.ago(now - timedelta(hours=2), now) == "há 2 horas"
    assert textfmt.ago(now - timedelta(hours=1), now) == "há 1 hora"
    assert textfmt.ago(now.replace(hour=8, minute=3), now) == "hoje às 08:03"
    assert textfmt.ago(now - timedelta(days=1), now) == "ontem às 22:14"
    assert textfmt.ago(now - timedelta(days=4), now) == "13/12 às 22:14"


def test_medium_text() -> None:
    assert labels.medium_text(Medium.WIFI, WifiStandard.WIFI6E, 6.0) == "Wi-Fi 6E (6 GHz)"
    assert labels.medium_text(Medium.WIFI, None, 2.4) == "Wi-Fi 2,4 GHz"
    assert labels.medium_text(Medium.ETHERNET) == "Cabo"
    i18n.set_language("en")
    assert labels.medium_text(Medium.ETHERNET) == "Ethernet"
    assert labels.medium_text(Medium.WIFI, None, 2.4) == "Wi-Fi 2.4 GHz"


def test_another_language_for_a_moment_is_only_for_who_asked() -> None:
    """A report made in another thread does not change the language of the window."""
    import threading

    inside, leave, seen = threading.Event(), threading.Event(), []

    def report() -> None:
        with i18n.using("en"):
            seen.append(i18n.tr("Configurações"))
            inside.set()
            leave.wait(5)

    made = threading.Thread(target=report)
    made.start()
    assert inside.wait(5)
    assert i18n.tr("Configurações") == "Configurações" and i18n.language() == "pt_BR"
    leave.set()
    made.join()
    assert seen == ["Settings"]
