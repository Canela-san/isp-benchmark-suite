"""The diary of the contacts, the way to go and the words ready to send."""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta
from pathlib import Path

import pytest

from ispbench import complaint
from ispbench.analysis.anatel import MonthIndicators
from ispbench.analysis.fairness import Facts
from ispbench.analysis.scoreboard import board
from ispbench.deciding import News, Side
from ispbench.domain import Contact, Medium
from ispbench.reports.html import ComplaintView, build
from ispbench.storage import Database
from tests.factories import make_scenario
from tests.unit.test_scoreboard import runs

NOW = datetime(2026, 12, 20, 12, tzinfo=UTC)


def side(**changes: object) -> Side:
    scenario = make_scenario(title="B · Casa", isp_name="Operadora B", plan_down_mbps=500.0,
                             plan_up_mbps=250.0)  # fmt: skip
    values = {"medium": Medium.ETHERNET, "facts": Facts("B")} | changes
    found = tuple(runs())
    return Side(scenario, found, left_out=0, board=board(found), price=None, **values)  # type: ignore[arg-type]


def held(average: float, ok: float = 1.0, count: int = 40) -> MonthIndicators:
    return MonthIndicators("2026-12", count, ok, average, average / 500, ok >= 0.95, average >= 400)


def note(db: Database, scenario: str, who: str = "isp", days_ago: float = 3, **more: object
         ) -> Contact:  # fmt: skip
    return complaint.write(db, scenario, NOW - timedelta(days=days_ago), who=who, **more)  # type: ignore[arg-type]


def test_the_diary(tmp_path: Path) -> None:
    with Database.open(tmp_path / "a.db") as db:
        scenario = make_scenario()
        db.scenarios.add(scenario)
        first = note(db, scenario.id, protocol=" 2026  123 ", notes="Vão ligar",
                     promised_for=date(2026, 12, 18))  # fmt: skip
        second = note(db, scenario.id, "ombudsman", 1, channel="who knows")
        assert first.protocol == "2026 123" and second.channel == "other"
        assert db.contacts.list(scenario.id) == [second, first] == db.contacts.list()
        changed = complaint.write(db, scenario.id, NOW, solved=True, old=first)
        assert changed.id == first.id and changed.created_at == first.created_at
        assert db.contacts.list()[0].solved and len(db.contacts.list()) == 2
        with pytest.raises(ValueError, match="chegou"):
            complaint.write(db, scenario.id, datetime.now(UTC) + timedelta(days=1))
        assert db.contacts.delete(second.id) and not db.contacts.delete(second.id)
        db.scenarios.delete(scenario.id)
        assert db.contacts.list() == []


def test_the_way_to_go(tmp_path: Path) -> None:
    today = NOW.date()

    def now(contacts: list[Contact]) -> list[str]:
        return [s.key for s in complaint.steps(contacts, today) if s.now]

    with Database.open(tmp_path / "a.db") as db:
        scenario = make_scenario()
        db.scenarios.add(scenario)
        assert now([]) == ["isp"]
        waiting = note(db, scenario.id, promised_for=today + timedelta(days=2))
        assert now([waiting]) == []  # they still have time
        late = note(db, scenario.id, promised_for=today - timedelta(days=1))
        assert now([late]) == ["ombudsman"]
        told = note(db, scenario.id, "ombudsman")
        assert now([told, late]) == ["regulator"]
        asked = note(db, scenario.id, "regulator", 2)
        assert now([asked, told, late]) == ["answer"]
        answer = complaint.steps([asked, told, late], today)[-1]
        assert "Faltam 8 dias" in answer.text and not answer.done
        over = complaint.write(db, scenario.id, NOW, who="regulator", solved=True)
        assert now([over, told]) == [] and complaint.steps([over], today)[-1].done


def test_what_there_is_to_complain_about() -> None:
    fine = complaint.evidence(side(), News(held=held(480), watched_s=9e5, outages=1, down_s=180))
    assert not fine.any_bad and len(fine.facts) == 2 and not fine.weak
    bad = complaint.evidence(
        side(), News(held=held(300, 0.8), watched_s=9e5, outages=6, down_s=900)
    )
    assert [f.bad for f in bad.facts] == [True, True, True]
    assert "60%" in bad.facts[0].text and "8 medições de 40" in bad.facts[1].text
    weak = complaint.evidence(side(medium=Medium.WIFI, facts=Facts("B", held_back=0.4)),
                              News(held=held(300, count=4)))  # fmt: skip
    assert len(weak.weak) == 4 and any("Wi-Fi" in w for w in weak.weak)


def test_the_words_and_the_report(tmp_path: Path) -> None:
    with Database.open(tmp_path / "a.db") as db:
        found = side()
        db.scenarios.add(found.scenario)
        contact = note(db, found.scenario.id, protocol="ABC-1", notes="<b>nada</b>")
        news = News(held=held(300), watched_s=9e5)
        text = complaint.letter(found, news, [contact], month="dezembro de 2026")
        assert "Operadora B" in text and "ABC-1" in text and "por cabo" in text
        assert "Nenhuma queda" not in text  # only what is bad goes in a complaint
        view = ComplaintView(text, ("Um limite.",), [("01/12", "Operadora", "Telefone", "ABC-1",
                                                      contact.notes)])  # fmt: skip
        page = build(db, [found.scenario], complaint=view)
        assert "Reclamação" in page and "&lt;b&gt;nada" in page and "Um limite." in page
        assert "<h2>Reclamação</h2>" not in build(db, [found.scenario])
