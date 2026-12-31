"""Complaining about the ISP with what was measured: what there is to show, in words ready to send,
and the way to go (docs/metodologia.md, "Reclamar com o que foi medido").

The steps are the ones Anatel itself tells, read on 2026-12-31 in
https://www.gov.br/anatel/pt-br/consumidor/quer-reclamar/reclamacao
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta

from ispbench import textfmt
from ispbench.analysis.anatel import MIN_RUNS
from ispbench.deciding import News, Side
from ispbench.domain import Contact, Medium, new_id
from ispbench.domain.clock import format_utc, parse_utc, utc_now
from ispbench.i18n import N_, tr, trn
from ispbench.storage import Database

ANATEL_PHONE = "1331"
ANATEL_PAGE = "https://www.gov.br/anatel/pt-br/consumidor/quer-reclamar/reclamacao"
ANSWER_DAYS = 10
"""Calendar days the ISP has to answer a complaint made at Anatel."""
WHO = (
    ("isp", N_("Operadora")),
    ("ombudsman", N_("Ouvidoria da operadora")),
    ("regulator", N_("Anatel")),
    ("consumer", N_("Procon ou consumidor.gov.br")),
    ("other", N_("Outro")),
)
CHANNELS = (
    ("phone", N_("Telefone")),
    ("chat", N_("Chat ou WhatsApp")),
    ("app", N_("Aplicativo")),
    ("site", N_("Site")),
    ("visit", N_("Visita do técnico")),
    ("other", N_("Outro")),
)
MOST_PROTOCOL = 60
MANY_FALLS, LONG_S = 4, 3600.0
"""In a month. One short outage is no reason to complain."""


def who_text(value: str) -> str:
    return tr(dict(WHO).get(value, "Outro"))


def channel_text(value: str) -> str:
    return tr(dict(CHANNELS).get(value, "Outro"))


# --- the diary ------------------------------------------------------------------------------------


def write(
    db: Database, scenario_id: str, at: datetime, *, who: str = "isp", channel: str = "phone",
    protocol: str = "", notes: str = "", promised_for: date | None = None, solved: bool = False,
    old: Contact | None = None,
) -> Contact:  # fmt: skip
    """Note one, or correct ``old``. Raises ``ValueError`` in the future."""
    if at > datetime.now(UTC) + timedelta(minutes=1):
        raise ValueError(tr("Essa data ainda não chegou."))
    now = utc_now()
    made = Contact(
        id=old.id if old else new_id(),
        scenario_id=scenario_id,
        at=format_utc(at),
        who=who if who in dict(WHO) else "other",
        channel=channel if channel in dict(CHANNELS) else "other",
        protocol=" ".join(protocol.split())[:MOST_PROTOCOL],
        notes=notes.strip(),
        promised_for=promised_for.isoformat() if promised_for else None,
        solved=solved,
        created_at=old.created_at if old else now,
        updated_at=now,
    )
    db.contacts.save(made)
    return made


# --- the way to go --------------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class Step:
    key: str
    title: str
    text: str
    done: bool = False
    now: bool = False
    """The one to do."""


def _late(contact: Contact, today: date) -> bool:
    """Whether what was promised did not come."""
    if contact.solved:
        return False
    if contact.promised_for:
        return date.fromisoformat(contact.promised_for) < today
    return True


def steps(contacts: Sequence[Contact], today: date | None = None) -> list[Step]:
    today = today or datetime.now().astimezone().date()
    of = {who: [c for c in contacts if c.who == who] for who, _ in WHO}
    solved = any(c.solved for c in contacts)
    asked = of["regulator"]
    left = 0
    if asked:
        sent = parse_utc(asked[0].at).astimezone().date()
        left = (sent + timedelta(days=ANSWER_DAYS) - today).days
    answer = tr(
        "A operadora tem {n} dias corridos para responder. Depois você tem mais {n} para avaliar a "
        "resposta ou reabrir a reclamação, uma vez só."
    ).format(n=ANSWER_DAYS)  # fmt: skip
    if asked and left >= 0 and not solved:
        answer = trn("Falta {n} dia do prazo da operadora.", "Faltam {n} dias do prazo da "
                     "operadora.", left).format(n=left) + " " + answer  # fmt: skip
    found = [
        Step("isp", tr("Reclame com a operadora"),
             tr("Peça e anote o número do protocolo: é a prova de que ela sabe do problema."),
             bool(of["isp"])),
        Step("ombudsman", tr("Se não resolver, vá à ouvidoria dela"),
             tr("É um setor à parte, que revê a primeira resposta. Anote também esse protocolo."),
             bool(of["ombudsman"])),
        Step("regulator", tr("Registre na Anatel"),
             tr("No aplicativo ou no site Anatel Consumidor, ou pelo telefone {phone}, de graça, "
                "em dias úteis das 8h às 20h. Tenha o protocolo da operadora em mãos.")
             .format(phone=ANATEL_PHONE), bool(asked)),
        Step("answer", tr("Avalie a resposta"), answer, solved and bool(asked)),
    ]  # fmt: skip
    if solved:
        return found
    waiting = [c for c in contacts if not _late(c, today)]
    if waiting and not asked:
        return found  # someone promised, and the day has not come
    last = max((i for i, s in enumerate(found) if s.done), default=-1)
    for index, step in enumerate(found):
        if index == min(last + 1, len(found) - 1):
            found[index] = Step(step.key, step.title, step.text, step.done, True)
    return found


# --- what there is to show ------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class Fact:
    text: str
    bad: bool
    """Whether it is something to complain about."""


@dataclass(frozen=True, slots=True)
class Evidence:
    facts: tuple[Fact, ...] = ()
    weak: tuple[str, ...] = ()
    """What the ISP could answer to that."""

    @property
    def any_bad(self) -> bool:
        return any(f.bad for f in self.facts)


def evidence(side: Side, news: News) -> Evidence:
    """What the month shows. Only what is of the ISP: by the cable, when there is any."""
    facts, weak = [], []
    held, plan = news.held, side.scenario.plan_down_mbps
    if held is not None and plan and held.average_mbps is not None:
        share = 100 * held.average_mbps / plan
        facts.append(Fact(tr(
            "Das 10h às 22h, o download médio foi de {value}: {share} dos {plan} contratados."
        ).format(value=textfmt.mbps(held.average_mbps), share=textfmt.pct(share, 0),
                 plan=textfmt.mbps(plan)), share < 80))  # fmt: skip
        if held.instant_ok_share is not None and held.instant_ok_share < 1:
            low = round(held.runs * (1 - held.instant_ok_share))
            facts.append(Fact(trn(
                "{n} medição de {total} ficou abaixo de 40% do plano.",
                "{n} medições de {total} ficaram abaixo de 40% do plano.", low,
            ).format(n=low, total=held.runs), held.instant_ok_share < 0.95))  # fmt: skip
        if held.runs < MIN_RUNS:
            weak.append(tr("São poucas medições: com {n} ou mais, a média diz mais.").format(
                n=MIN_RUNS))  # fmt: skip
    elif not plan:
        weak.append(tr("Falta dizer a velocidade contratada."))
    if news.watched_s > 0:
        if news.outages:
            facts.append(Fact(trn(
                "A internet caiu {n} vez por causa da operadora, e ficou {time} fora do ar.",
                "A internet caiu {n} vezes por causa da operadora, e ficou {time} fora do ar.",
                news.outages,
            ).format(n=news.outages, time=textfmt.seconds(news.down_s)),
                news.outages >= MANY_FALLS or news.down_s >= LONG_S))  # fmt: skip
        else:
            facts.append(Fact(tr("Nenhuma queda da operadora enquanto o vigia olhava."), False))
    else:
        weak.append(tr("O vigia de quedas não estava ligado neste mês."))
    if side.medium is not Medium.ETHERNET and side.runs:
        weak.append(tr("As medições não são por cabo, e a operadora pode culpar o Wi-Fi."))
    if side.facts.held_back > 0.2:
        weak.append(tr("A porta do cabo ou o Wi-Fi segurou parte dos testes de velocidade."))
    return Evidence(tuple(facts), tuple(weak))


def letter(side: Side, news: News, contacts: Sequence[Contact], *, month: str) -> str:
    """Ready to paste in the site of the ISP or of Anatel. Nothing here identifies the person."""
    found = evidence(side, news)
    s = side.scenario
    who = s.isp_name or s.title
    lines = [tr("Reclamação sobre a internet fixa da {isp}, referente a {month}.").format(
        isp=who, month=month)]  # fmt: skip
    if s.plan_down_mbps:
        plan = textfmt.mbps(s.plan_down_mbps)
        if s.plan_up_mbps:
            plan = tr("{down} de download e {up} de upload").format(
                down=plan, up=textfmt.mbps(s.plan_up_mbps))  # fmt: skip
        lines.append(tr("Plano contratado: {plan}.").format(plan=plan))
    lines += [f"- {fact.text}" for fact in found.facts if fact.bad]
    if side.medium is Medium.ETHERNET and side.runs:
        lines.append(tr("As medições foram feitas por cabo, com o programa ISP Bench."))
    told = [c for c in contacts if c.protocol]
    if told:
        lines.append(tr("Contatos anteriores:"))
        lines += [f"- {textfmt.when(parse_utc(c.at).astimezone(), year=True)}, {who_text(c.who)}, "
                  + tr("protocolo {number}").format(number=c.protocol)
                  for c in reversed(told)]  # fmt: skip
    lines.append(tr("Peço a correção do problema e o desconto proporcional ao período em que o "
                    "serviço não foi entregue como contratado."))  # fmt: skip
    return "\n".join(lines)


__all__ = [
    "ANATEL_PAGE", "CHANNELS", "WHO", "Evidence", "Fact", "Step", "channel_text", "evidence",
    "letter", "steps", "who_text", "write",
]  # fmt: skip
