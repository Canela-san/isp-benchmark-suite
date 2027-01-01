"""Every number a run gives, in one catalog (docs/plano/12, 12.5): its name, its unit, whether more
of it is better, how much of a difference people notice, and what it means."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from enum import StrEnum
from operator import attrgetter
from typing import TYPE_CHECKING

from ispbench.analysis import compare
from ispbench.analysis.ceiling import PORT
from ispbench.analysis.emodel import call_mos
from ispbench.analysis.metrics import HIGHER_IS_BETTER, LABELS
from ispbench.calm import unhurried
from ispbench.domain import Medium, Scenario
from ispbench.explore.filters import plain
from ispbench.i18n import N_, tr
from ispbench.measured import Measured

if TYPE_CHECKING:
    from ispbench.explore.table import Table


class Subject(StrEnum):
    SPEED = "speed"
    RESPONSE = "response"
    FAILURES = "failures"
    LEGS = "legs"
    PLACES = "places"
    DNS = "dns"
    USES = "uses"
    LINK = "link"
    LAN = "lan"


SUBJECT_NAMES = {
    Subject.SPEED: N_("Velocidade"),
    Subject.RESPONSE: N_("Resposta"),
    Subject.FAILURES: N_("Falhas"),
    Subject.LEGS: N_("Trechos da conexão"),
    Subject.PLACES: N_("Destinos"),
    Subject.DNS: N_("DNS e sites"),
    Subject.USES: N_("Uso"),
    Subject.LINK: N_("Wi-Fi e cabo"),
    Subject.LAN: N_("Rede local"),
}
Read = Callable[[Measured, Scenario | None], float | None]


@dataclass(frozen=True, slots=True)
class Metric:
    key: str
    subject: Subject
    help: str
    read: Read | None = None
    """Worked out here from what the run has; ``None`` when ``RunMetrics`` already has it."""
    by_wifi: bool = False
    """Whether the Wi-Fi of the home changes it: then it says little about the ISP."""

    @property
    def title(self) -> str:
        return tr(LABELS[self.key][0]) if self.key in LABELS else self.key.partition(":")[2]

    @property
    def unit(self) -> str:
        return LABELS[self.key][1] if self.key in LABELS else "ms"

    @property
    def higher_is_better(self) -> bool:
        return self.key in HIGHER_IS_BETTER

    def notice(self, value: float) -> float:
        """The smallest difference from ``value`` that people notice."""
        return compare.threshold_of(self.key, value)


# --- worked out here ------------------------------------------------------------------------------


def _plan_share(plan: str, speed: str) -> Read:
    """Of the plan. What the port cannot carry is not the ISP's to deliver: in a plan of 1,000
    Mbps, a gigabit port at its 940 is a plan delivered."""

    def read(item: Measured, scenario: Scenario | None) -> float | None:
        promised = getattr(scenario, plan) if scenario else None
        got = item.metrics.get(speed)
        if not promised or got is None:
            return None
        ceiling = item.metrics.ceiling_mbps
        if item.metrics.limited_by == PORT and ceiling:
            promised = min(promised, ceiling)
        return round(100 * got / float(promised), 1)

    return read


def _gap(far: str, near: str) -> Read:
    """How much of ``far`` is after ``near``. Near can come out longer by a hair, which means 0."""

    def read(item: Measured, _: Scenario | None) -> float | None:
        a, b = item.metrics.get(far), item.metrics.get(near)
        return None if a is None or b is None else round(max(0.0, a - b), 3)

    return read


def _agreed(item: Measured, _: Scenario | None) -> float | None:
    if item.run.iface_kind is not Medium.WIFI:
        return None
    rates = [r for r in (item.run.wifi_rx_mbps, item.run.wifi_tx_mbps) if r]
    return item.metrics.wifi_rate_mbps or max(rates, default=None)


def _wifi_use(item: Measured, scenario: Scenario | None) -> float | None:
    agreed, got = _agreed(item, scenario), item.metrics.download_mbps
    if not agreed or got is None or got > agreed:
        return None  # a card at rest says a rate that is not the one of the test
    return round(100 * got / agreed, 1)


def _port(item: Measured, _: Scenario | None) -> float | None:
    run = item.run
    return run.link_mbps if run.iface_kind is Medium.ETHERNET else None


def _calls(item: Measured, _: Scenario | None) -> float | None:
    m = item.metrics
    return call_mos(m.latency_ms, m.jitter_ms, m.loss_pct)


_S = Subject
_LIST = (
    Metric("download_mbps", _S.SPEED, N_("Quanto a conexão recebe por segundo."), by_wifi=True),
    Metric("upload_mbps", _S.SPEED, N_("Quanto a conexão envia por segundo."), by_wifi=True),
    Metric(
        "plan_down_pct", _S.SPEED,
        N_("O download medido em relação ao contratado. Quando o limite é a porta de rede, conta "
           "o máximo que ela deixa passar."),
        _plan_share("plan_down_mbps", "download_mbps"), by_wifi=True,
    ),
    Metric(
        "plan_up_pct", _S.SPEED, N_("O upload medido em relação ao contratado."),
        _plan_share("plan_up_mbps", "upload_mbps"), by_wifi=True,
    ),
    Metric("worst_second_mbps", _S.SPEED,
           N_("O segundo mais lento de cada teste: é nele que o vídeo trava."), by_wifi=True),
    Metric("steadiness_pct", _S.SPEED,
           N_("Quanto a velocidade se mantém durante o teste: 100% é uma linha reta."),
           by_wifi=True),
    Metric("latency_ms", _S.RESPONSE, N_("Tempo que um sinal leva para ir e voltar.")),
    Metric("latency_p95_ms", _S.RESPONSE,
           N_("A latência dos piores momentos: só 5% das respostas demoram mais."), by_wifi=True),
    Metric("jitter_ms", _S.RESPONSE, N_("O quanto a latência varia de um instante para o outro."),
           by_wifi=True),
    Metric("beyond_home_ms", _S.RESPONSE,
           N_("A latência menos o tempo até o roteador: a parte que não é da sua casa. É uma "
              "aproximação."), _gap("latency_ms", "gateway_ms")),
    Metric("loaded_download_ms", _S.RESPONSE, N_("A latência enquanto alguém baixa."),
           by_wifi=True),
    Metric("loaded_upload_ms", _S.RESPONSE, N_("A latência enquanto alguém envia."), by_wifi=True),
    Metric("bufferbloat_ms", _S.RESPONSE,
           N_("Quanto a latência sobe quando a rede está ocupada."), by_wifi=True),
    Metric("ipv4_ms", _S.RESPONSE, N_("A latência pelo IPv4, o endereço de sempre.")),
    Metric("ipv6_ms", _S.RESPONSE, N_("A latência pelo IPv6, o endereço novo.")),
    Metric("stability", _S.FAILURES,
           N_("Uma nota de 0 a 100, a partir de perda, jitter, picos de latência, microcortes, "
              "constância do download e porta do cabo. Metade é a média deles e metade é o pior."),
           by_wifi=True),
    Metric("peaks_ms", _S.FAILURES,
           N_("Quanto a latência sobe nos piores momentos, além da normal."), by_wifi=True),
    Metric("loss_pct", _S.FAILURES, N_("Pacotes que não voltaram."), by_wifi=True),
    Metric("max_loss_burst", _S.FAILURES, N_("A maior sequência de pacotes perdidos seguidos."),
           by_wifi=True),
    Metric("micro_per_min", _S.FAILURES,
           N_("Falhas de um décimo de segundo ou mais, que travam jogos e chamadas."),
           by_wifi=True),
    Metric("outage_s", _S.FAILURES, N_("Tempo sem internet durante as medições.")),
    Metric("gateway_ms", _S.LEGS, N_("Do computador ao roteador: a sua casa."), by_wifi=True),
    Metric("isp_edge_ms", _S.LEGS, N_("Do computador ao primeiro equipamento da operadora."),
           by_wifi=True),
    Metric("within_isp_ms", _S.LEGS, N_("Do roteador ao primeiro equipamento da operadora."),
           _gap("isp_edge_ms", "gateway_ms")),
    Metric("beyond_isp_ms", _S.LEGS, N_("Da entrada da operadora aos servidores de referência."),
           _gap("latency_ms", "isp_edge_ms")),
    Metric("games_ms", _S.PLACES, N_("A latência até servidores de jogos em São Paulo.")),
    Metric("games_p95_ms", _S.PLACES, N_("A latência dos piores momentos até eles."),
           by_wifi=True),
    Metric("international_ms", _S.PLACES, N_("A latência até a costa leste dos EUA.")),
    Metric("dns_system_ms", _S.DNS, N_("Quanto o DNS em uso leva para achar um site conhecido.")),
    Metric("dns_public_ms", _S.DNS, N_("O mesmo, com um DNS público.")),
    Metric("dns_system_new_ms", _S.DNS,
           N_("Quanto o DNS em uso leva para achar um site que pouca gente abre.")),
    Metric("dns_public_new_ms", _S.DNS, N_("O mesmo, com um DNS público.")),
    Metric("dns_system_new_loss_pct", _S.DNS, N_("Perguntas que o DNS em uso não respondeu.")),
    Metric("web_ms", _S.DNS, N_("Quanto uma página leva para começar a chegar.")),
    Metric("call_mos", _S.USES,
           N_("A nota de uma chamada de voz, de 1 a 5, a partir de latência, jitter e perda."),
           _calls, by_wifi=True),
    Metric("signal_dbm", _S.LINK, N_("Força do Wi-Fi: perto de zero é mais forte."),
           lambda m, _: m.seen.signal_dbm, by_wifi=True),
    Metric("wifi_agreed_mbps", _S.LINK,
           N_("A velocidade que a placa e o roteador combinaram, antes dos descontos do Wi-Fi."),
           _agreed, by_wifi=True),
    Metric("wifi_use_pct", _S.LINK,
           N_("Quanto da velocidade combinada pelo Wi-Fi virou download. Mais de 60% é um bom "
              "aproveitamento."), _wifi_use, by_wifi=True),
    Metric("wifi_noise_dbm", _S.LINK, N_("Ruído no canal: quanto mais negativo, melhor."),
           by_wifi=True),
    Metric("wifi_busy_pct", _S.LINK, N_("Quanto do tempo o canal estava ocupado por outros."),
           by_wifi=True),
    Metric("wifi_retry_pct", _S.LINK, N_("Pacotes que a placa precisou mandar de novo."),
           by_wifi=True),
    Metric("port_mbps", _S.LINK,
           N_("A velocidade que a placa e o roteador combinaram pelo cabo. De gigabit para 100 "
              "Mbps costuma ser cabo ou conector com defeito."), _port),
    Metric("ceiling_mbps", _S.LINK,
           N_("O máximo que a porta de rede ou o Wi-Fi deixam um teste mostrar."),
           lambda m, _: m.metrics.ceiling_mbps, by_wifi=True),
    Metric("lan_download_mbps", _S.LAN, N_("Recebendo de outro computador da casa."),
           by_wifi=True),
    Metric("lan_upload_mbps", _S.LAN, N_("Enviando para outro computador da casa."), by_wifi=True),
    Metric("partner_ms", _S.LAN, N_("A latência até outro computador da casa."), by_wifi=True),
    Metric("partner_jitter_ms", _S.LAN, N_("O jitter até outro computador da casa."),
           by_wifi=True),
)  # fmt: skip
CATALOG: dict[str, Metric] = {m.key: m for m in _LIST}
SERVICE = "service:"
"""``service:YouTube``: how long one of the person's services takes to pick up."""
FAILED_TESTS = frozenset(
    {"download_mbps", "upload_mbps", "plan_down_pct", "plan_up_pct", "worst_second_mbps",
     "steadiness_pct"}
)  # fmt: skip
"""What a speed test that failed leaves without a number."""


def named(key: str) -> Metric:
    """Raises ``KeyError`` for one that does not exist."""
    if key.startswith(SERVICE):
        return Metric(key, Subject.PLACES, N_("Quanto este serviço leva para atender."))
    return CATALOG[key]


def known(key: str) -> bool:
    return key in CATALOG or (key.startswith(SERVICE) and len(key) > len(SERVICE))


def find(text: str) -> Metric | None:
    """By its key or by its name, as someone types it."""
    word = plain(text).strip()
    for metric in CATALOG.values():
        names = {metric.key, plain(metric.title), plain(LABELS[metric.key][0])}
        if word in names or f"{word}_mbps" == metric.key or f"{word}_ms" == metric.key:
            return metric
    return next((m for m in CATALOG.values() if plain(m.title).startswith(word)), None)


def column(table: Table, key: str) -> list[float | None]:
    if key.startswith(SERVICE):
        wanted = key.removeprefix(SERVICE)
        return [
            next((v for n, v in m.metrics.services if n == wanted), None)
            for m in unhurried(table.items)
        ]
    read = CATALOG[key].read
    if read is None:
        get = attrgetter(key)
        return [get(m.metrics) for m in unhurried(table.items, 1024)]
    return [read(m, table.scenario(i)) for i, m in enumerate(unhurried(table.items))]


def services(table: Table) -> list[str]:
    """The keys of the services some run measured."""
    names = {name: None for m in table.items for name, _ in m.metrics.services}
    return [SERVICE + name for name in names]


__all__ = [
    "CATALOG",
    "FAILED_TESTS",
    "SERVICE",
    "SUBJECT_NAMES",
    "Metric",
    "Subject",
    "column",
    "find",
    "known",
    "named",
    "services",
]
