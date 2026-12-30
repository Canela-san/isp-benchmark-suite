"""Guided diagnosis: "Está lento agora?" (docs/plano/11-expansao.md, 11.3, and docs/metodologia.md).

One quick run measures the three stretches of the connection (computer to router, router to the
ISP, ISP to the internet), DNS, the Wi-Fi signal and this computer's own traffic. A documented
decision tree then names the most likely culprit, says how sure it is, and shows the numbers that
led there. The tree has a version, like the methodology: change a limit, bump ``VERSION``.

Order matters. What spoils every other number comes first (no network, other programs using the
connection), then the stretches from the nearest to the farthest, then the symptoms that only show
under load or at the start of each page.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum

from ispbench import textfmt
from ispbench.analysis.cable import is_below
from ispbench.analysis.dns_advice import Problem, dns_advice
from ispbench.analysis.metrics import RunMetrics
from ispbench.domain import Medium, ResultStatus, RunBundle, RunStatus
from ispbench.domain import flags as run_flags
from ispbench.i18n import N_, tr

VERSION = 5
"""2: a run whose speed test failed is no longer called good. 3: a dead internet behind a router
that answers is told apart from a computer without a network. 4: a DNS that is slow only for sites
few people open, or leaves them without an answer, is found too. 5: a cable whose port is slower
than it has been there."""

WIFI_WEAK_DBM = -70.0
CROWDED_PCT = 50.0
"""The neighbours take the channel half of the time: another one is worth trying."""
RETRIES_PCT = 10.0
"""Below this the signal is weak for most homes (between -67 and -70 dBm, by the usual guides)."""
ROUTER_LOSS_PCT = 1.0
ROUTER_P95_MS = 20.0
"""A router a few meters away answers in a few milliseconds; much more points to the Wi-Fi."""
ISP_EXTRA_MS = 30.0
"""Latency the ISP's stretch adds on top of the router before it counts as a problem."""
INTERNET_MS = 80.0
INTERNET_LOSS_PCT = 1.0
BUFFERBLOAT_MS = 60.0
"""From grade D on (docs/metodologia.md, "Bufferbloat")."""
DNS_SLOW_MS = 100.0
DNS_GAP_MS = 50.0
SLOW_LINK_MBPS = 100.0
LINK_SHARE = 0.85
"""Download at 85% of a 100 Mbps cable means the cable is the ceiling."""
PLAN_SHARE = 0.5


class Culprit(StrEnum):
    OFFLINE = "offline"
    BACKGROUND = "background"
    WIFI = "wifi"
    LOCAL_LINK = "local_link"
    SLOW_CABLE = "slow_cable"
    ISP = "isp"
    BUFFERBLOAT = "bufferbloat"
    DNS = "dns"
    BELOW_PLAN = "below_plan"
    NO_SPEED = "no_speed"
    NO_INTERNET = "no_internet"
    NONE = "none"


@dataclass(frozen=True, slots=True)
class Evidence:
    label: str
    value: str


@dataclass(frozen=True, slots=True)
class Diagnosis:
    culprit: Culprit
    title: str
    """What the app says, in one sentence."""
    explanation: str
    suggestions: tuple[str, ...]
    evidence: tuple[Evidence, ...]
    sure: bool
    """``False`` when the title carries a "provavelmente"."""
    version: int = VERSION

    @property
    def good(self) -> bool:
        return self.culprit is Culprit.NONE


def _ev(label: str, value: str) -> Evidence:
    return Evidence(tr(label), value)


def diagnose(
    bundle: RunBundle, metrics: RunMetrics, *, plan_down_mbps: float | None = None
) -> Diagnosis:
    run = bundle.run
    m = metrics
    wifi = run.iface_kind is Medium.WIFI
    rssi = run.wifi_rssi_dbm

    if run.status is RunStatus.FAILED and m.gateway_ms is not None:
        return Diagnosis(
            Culprit.NO_INTERNET,
            tr("O roteador responde, mas a internet não."),
            tr(
                "O seu Wi-Fi ou cabo está bom. O problema está depois do roteador: no modem, na "
                "linha ou na operadora."
            ),
            (
                tr("Veja se o modem tem uma luz vermelha ou apagada."),
                tr("Desligue o modem da tomada por um minuto e espere ele voltar."),
                tr("Se continuar, ligue para a operadora: esta medição serve de registro."),
            ),
            (
                _ev(N_("Até o roteador"), textfmt.ms(m.gateway_ms)),
                _ev(N_("Perda até a internet"), textfmt.pct(m.loss_pct)),
            ),
            sure=True,
        )

    if run_flags.NO_NETWORK in run.flags or run.status is RunStatus.FAILED:
        return Diagnosis(
            Culprit.OFFLINE,
            tr("Sem conexão com a internet."),
            tr("O computador não conseguiu falar com nenhum servidor durante o teste."),
            (
                tr("Verifique o cabo ou se o Wi-Fi está conectado."),
                tr("Reinicie o modem e o roteador e espere uns dois minutos."),
                tr("Se outros aparelhos também estão sem internet, ligue para a operadora."),
            ),
            (),
            sure=True,
        )

    if run_flags.BACKGROUND_TRAFFIC in run.flags:
        evidence = []
        if run.background_mbps is not None:
            evidence.append(
                _ev(N_("Tráfego de outros programas"), textfmt.mbps(run.background_mbps))
            )
        return Diagnosis(
            Culprit.BACKGROUND,
            tr("Este computador está usando a internet enquanto testa."),
            tr(
                "Outros programas baixaram ou enviaram dados durante o teste, então os números "
                "ficaram mais baixos do que a conexão consegue."
            ),
            (
                tr("Pause atualizações, downloads, backups na nuvem e vídeos."),
                tr("Depois, faça o teste de novo."),
            ),
            tuple(evidence),
            sure=True,
        )

    router_bad = (m.gateway_loss_pct is not None and m.gateway_loss_pct >= ROUTER_LOSS_PCT) or (
        m.gateway_p95_ms is not None and m.gateway_p95_ms >= ROUTER_P95_MS
    )
    router_evidence = [
        _ev(N_("Até o roteador (p95)"), textfmt.ms(m.gateway_p95_ms)),
        _ev(N_("Perda até o roteador"), textfmt.pct(m.gateway_loss_pct)),
    ]
    if wifi and (router_bad or (rssi is not None and rssi <= WIFI_WEAK_DBM - 8)):
        weak = rssi is not None and rssi <= WIFI_WEAK_DBM
        evidence = list(router_evidence)
        if rssi is not None:
            evidence.insert(0, _ev(N_("Sinal do Wi-Fi"), f"{textfmt.number(rssi, 0)} dBm"))
        crowded = m.wifi_busy_pct is not None and m.wifi_busy_pct >= CROWDED_PCT
        if crowded:
            evidence.append(_ev(N_("Canal ocupado por outros"), textfmt.pct(m.wifi_busy_pct, 0)))
        if m.wifi_retry_pct is not None and m.wifi_retry_pct >= RETRIES_PCT:
            evidence.append(_ev(N_("Reenvios do Wi-Fi"), textfmt.pct(m.wifi_retry_pct, 0)))
        if weak:
            title = tr("O problema está no Wi-Fi deste cômodo.")
            explanation = tr(
                "O sinal chega fraco, e a demora ou a perda já aparecem entre o computador e o "
                "roteador, antes de chegar à operadora."
            )
        else:
            title = tr("O problema provavelmente está no Wi-Fi.")
            explanation = tr(
                "A demora ou a perda já aparecem entre o computador e o roteador, mesmo com sinal "
                "razoável. Costuma ser interferência de redes vizinhas ou do próprio ambiente."
            )
        return Diagnosis(
            Culprit.WIFI,
            title,
            explanation,
            (
                tr("Chegue mais perto do roteador e teste de novo."),
                tr("Se o roteador tiver, use a rede de 5 GHz ou 6 GHz."),
                *(
                    (tr("Troque o canal do Wi-Fi no roteador: o de agora está cheio."),)
                    if crowded
                    else ()
                ),
                tr(
                    "Para um ponto fixo, passe um cabo de rede ou use um repetidor ou sistema mesh."
                ),
            ),
            tuple(evidence),
            sure=weak and router_bad,
        )

    if router_bad:
        return Diagnosis(
            Culprit.LOCAL_LINK,
            tr("A conexão entre o computador e o roteador está ruim."),
            tr("A perda ou a demora já aparecem antes da operadora, num trecho que é só seu."),
            (
                tr("Troque o cabo de rede ou a porta do roteador."),
                tr("Reinicie o roteador."),
            ),
            tuple(router_evidence),
            sure=True,
        )

    if run.iface_kind is Medium.ETHERNET and is_below(run):
        during = run_flags.PORT_SLOWED in run.flags
        return Diagnosis(
            Culprit.SLOW_CABLE,
            tr("O cabo está mais lento do que pode."),
            tr(
                "A porta de rede baixou de velocidade durante a medição. Isso acontece quando um "
                "dos quatro pares de fios perde o contato."
            )
            if during
            else tr(
                "A porta de rede combinou {now}, e aqui ela já foi mais rápida. Isso acontece "
                "quando um dos quatro pares de fios perde o contato."
            ).format(now=textfmt.link(run.link_mbps)),
            (
                tr("Aperte o conector nas duas pontas: a trava precisa clicar."),
                tr("Troque o cabo por um de categoria 5e ou 6."),
                tr("Teste outra porta do roteador."),
            ),
            (
                _ev(N_("Velocidade do cabo"), textfmt.link(run.link_mbps)),
                _ev(N_("Download"), textfmt.mbps(m.download_mbps)),
            ),
            sure=True,
        )

    if (
        run.iface_kind is Medium.ETHERNET
        and run.link_mbps is not None
        and run.link_mbps <= SLOW_LINK_MBPS
        and (
            (m.download_mbps is not None and m.download_mbps >= LINK_SHARE * run.link_mbps)
            or (plan_down_mbps is not None and plan_down_mbps > run.link_mbps)
        )
    ):
        evidence = [
            _ev(N_("Velocidade do cabo"), textfmt.mbps(run.link_mbps)),
            _ev(N_("Download"), textfmt.mbps(m.download_mbps)),
        ]
        if plan_down_mbps:
            evidence.append(_ev(N_("Plano"), textfmt.mbps(plan_down_mbps)))
        return Diagnosis(
            Culprit.SLOW_CABLE,
            tr("O cabo ou a porta parecem ruins."),
            tr(
                "A placa de rede combinou só 100 Mbps com o roteador, e o download bate nesse "
                "teto. Cabos gastos ou com um par rompido costumam fazer isso."
            ),
            (
                tr("Troque o cabo por um de categoria 5e ou 6."),
                tr("Teste outra porta do roteador."),
            ),
            tuple(evidence),
            sure=plan_down_mbps is not None and plan_down_mbps > run.link_mbps,
        )

    isp_extra = (
        m.isp_edge_ms - m.gateway_ms
        if m.isp_edge_ms is not None and m.gateway_ms is not None
        else None
    )
    internet_bad = (m.latency_ms is not None and m.latency_ms >= INTERNET_MS) or (
        m.loss_pct is not None and m.loss_pct >= INTERNET_LOSS_PCT
    )
    if (isp_extra is not None and isp_extra >= ISP_EXTRA_MS) or internet_bad:
        evidence = [
            _ev(N_("Até o roteador"), textfmt.ms(m.gateway_ms)),
            _ev(N_("Até a operadora"), textfmt.ms(m.isp_edge_ms)),
            _ev(N_("Até a internet"), textfmt.ms(m.latency_ms)),
            _ev(N_("Perda até a internet"), textfmt.pct(m.loss_pct)),
        ]
        sure = isp_extra is not None and isp_extra >= ISP_EXTRA_MS and internet_bad
        return Diagnosis(
            Culprit.ISP,
            tr("O problema começa na operadora.")
            if sure
            else tr("O problema provavelmente está na operadora."),
            tr(
                "Até o roteador está tudo bem, mas a demora ou a perda aparecem a partir do "
                "primeiro equipamento da operadora."
            ),
            (
                tr("Desligue o modem da tomada por 30 segundos e teste de novo."),
                tr("Se continuar, abra um chamado na operadora e mostre o relatório deste teste."),
            ),
            tuple(evidence),
            sure=sure,
        )

    if m.bufferbloat_ms is not None and m.bufferbloat_ms >= BUFFERBLOAT_MS:
        return Diagnosis(
            Culprit.BUFFERBLOAT,
            tr("A conexão engasga quando alguém baixa algo (bufferbloat)."),
            tr(
                "Parada, a conexão responde rápido; com um download ou envio acontecendo, ela "
                "demora bem mais. Chamadas e jogos travam quando outra pessoa usa a internet."
            ),
            (
                tr("Ligue o controle de fila do roteador (SQM, QoS inteligente ou Smart Queue)."),
                tr("Se o roteador não tiver essa opção, um roteador com SQM resolve."),
            ),
            (
                _ev(N_("Latência parada"), textfmt.ms(m.latency_ms)),
                _ev(N_("Latência a mais com a rede ocupada"), textfmt.ms(m.bufferbloat_ms)),
                _ev(N_("Nota de bufferbloat"), m.bufferbloat_grade or textfmt.DASH),
            ),
            sure=True,
        )

    if (
        m.dns_system_ms is not None
        and m.dns_system_ms >= DNS_SLOW_MS
        and (m.dns_public_ms is None or m.dns_system_ms - m.dns_public_ms >= DNS_GAP_MS)
    ):
        return Diagnosis(
            Culprit.DNS,
            tr("As páginas demoram para começar a abrir por causa do DNS."),
            tr(
                "O DNS traduz o nome dos sites em endereços. O da sua rede está demorando para "
                "responder, e cada página nova espera por ele."
            ),
            (
                tr("Reinicie o roteador."),
                tr(
                    "Troque o DNS do roteador ou do computador por um público, como 1.1.1.1 "
                    "(Cloudflare) ou 8.8.8.8 (Google)."
                ),
            ),
            (
                _ev(N_("DNS da sua rede"), textfmt.ms(m.dns_system_ms)),
                _ev(N_("DNS público"), textfmt.ms(m.dns_public_ms)),
            ),
            sure=m.dns_public_ms is not None,
        )

    if (
        plan_down_mbps
        and m.download_mbps is not None
        and m.download_mbps < PLAN_SHARE * plan_down_mbps
    ):
        share = 100 * m.download_mbps / plan_down_mbps
        hint = (
            tr("Se puder, teste por cabo para saber se o Wi-Fi está limitando.")
            if wifi
            else tr("Repita o teste em outros horários para ver se é sempre assim.")
        )
        return Diagnosis(
            Culprit.BELOW_PLAN,
            tr("A velocidade está bem abaixo do plano contratado."),
            tr(
                "A latência e a perda estão normais, mas o download ficou em {share} do plano."
            ).format(share=textfmt.pct(share, 0)),
            (
                hint,
                tr("Se continuar abaixo, guarde as medições e reclame com a operadora."),
            ),
            (
                _ev(N_("Download"), textfmt.mbps(m.download_mbps)),
                _ev(N_("Plano"), textfmt.mbps(plan_down_mbps)),
            ),
            sure=not wifi,
        )

    if any(t.status is ResultStatus.FAILED for t in bundle.throughput) and m.download_mbps is None:
        return Diagnosis(
            Culprit.NO_SPEED,
            tr("O teste de velocidade falhou, então falta parte da resposta."),
            tr(
                "A resposta e a perda até a internet estão normais, mas o servidor do teste de "
                "velocidade não respondeu ou recusou o teste. Isso costuma ser do servidor, não "
                "da sua internet."
            ),
            (
                tr("Teste de novo."),
                tr("Se falhar outra vez, troque quem mede a velocidade em Configurações."),
            ),
            (
                _ev(N_("Latência"), textfmt.ms(m.latency_ms)),
                _ev(N_("Perda"), textfmt.pct(m.loss_pct)),
            ),
            sure=True,
        )

    # Last, because it only shows on some sites: whatever else was wrong explains more.
    advice = dns_advice([m])
    if advice is not None:
        return Diagnosis(
            Culprit.DNS,
            tr("A conexão está boa, mas o DNS atrasa alguns sites.")
            if advice.problem in (Problem.NEW, Problem.LOST)
            else f"{advice.title}.",
            advice.text,
            (
                tr("Compare os DNS em Ferramentas, para saber qual é o melhor aqui."),
                tr("Troque o DNS do roteador, para a casa toda, ou só o deste computador."),
            ),
            (
                _ev(N_("Sites famosos"), textfmt.ms(m.dns_system_ms)),
                _ev(N_("Sites menos visitados"), textfmt.ms(m.dns_system_new_ms)),
                _ev(N_("Sem resposta"), textfmt.pct(m.dns_system_new_loss_pct, 0)),
                _ev(N_("Os mesmos, na Cloudflare"), textfmt.ms(m.dns_public_new_ms)),
            ),
            sure=True,
        )

    return Diagnosis(
        Culprit.NONE,
        tr("Agora a conexão está boa."),
        tr("Nenhum dos trechos mostrou problema neste teste."),
        (
            tr(
                "Se a lentidão volta em certos horários, meça várias vezes ao longo da semana "
                "para mostrar quando acontece."
            ),
        ),
        (
            _ev(N_("Download"), textfmt.mbps(m.download_mbps)),
            _ev(N_("Latência"), textfmt.ms(m.latency_ms)),
            _ev(N_("Perda"), textfmt.pct(m.loss_pct)),
        ),
        sure=True,
    )
