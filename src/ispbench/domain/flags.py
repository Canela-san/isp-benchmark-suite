"""Marks on runs and series (docs/plano/03-metodologia.md, 3.10).

A flag never changes a number: it says why a number deserves care. The values are part of the data
format, so they are never renamed. Each one has a sentence for the interface and the reports.
"""

from __future__ import annotations

from typing import Final

from ispbench.i18n import N_, tr

# --- runs -----------------------------------------------------------------------------------------

BACKGROUND_TRAFFIC: Final = "background_traffic"
BAND_MISMATCH: Final = "band_mismatch"
CONTEXT_CHANGED: Final = "context_changed"
MEDIUM_MISMATCH: Final = "medium_mismatch"
ICMP_UNAVAILABLE: Final = "icmp_unavailable"
OUTAGE: Final = "outage"
VPN: Final = "vpn"
SPEED_TEST_FAILED: Final = "speedtest_failed"
NO_NETWORK: Final = "no_network"
LEGACY_IMPORT: Final = "legacy_import"
LEGACY_TARGET_MISSING: Final = "legacy_target_missing"

# --- series ---------------------------------------------------------------------------------------

ICMP_RATE_LIMIT_SUSPECTED: Final = "icmp_rate_limit_suspected"
ICMP_UNREACHABLE: Final = "icmp_unreachable"
ISP_EDGE: Final = "isp_edge"
"""Loss at the ISP's first public hop: routers there often limit ICMP, so it is not real loss."""

DESCRIPTIONS: Final[dict[str, str]] = {
    BACKGROUND_TRAFFIC: N_("Outros programas usaram a rede durante a medição."),
    BAND_MISMATCH: N_("A conexão estava numa banda de Wi-Fi diferente da que o cenário diz."),
    CONTEXT_CHANGED: N_(
        "A conexão mudou durante a medição (interface, ponto de acesso, banda ou VPN)."
    ),
    MEDIUM_MISMATCH: N_(
        "O computador estava num meio (cabo, Wi-Fi) diferente do que o cenário diz."
    ),
    ICMP_UNAVAILABLE: N_(
        "O sistema não deixou enviar ping; a latência foi medida por conexões TCP."
    ),
    OUTAGE: N_(
        "Houve pelo menos uma queda: nenhum servidor de referência respondeu por 5 s ou mais."
    ),
    VPN: N_("Havia uma VPN ativa."),
    SPEED_TEST_FAILED: N_("O teste de velocidade falhou."),
    NO_NETWORK: N_("Não havia conexão com a rede."),
    LEGACY_IMPORT: N_("Importada da ferramenta antiga, que media de outro jeito."),
    LEGACY_TARGET_MISSING: N_("A ferramenta antiga não gravou algum dos alvos."),
    ICMP_RATE_LIMIT_SUSPECTED: N_(
        "O destino parece limitar o ping: a perda aparece só no ping, não nas conexões TCP."
    ),
    ICMP_UNREACHABLE: N_("O destino não responde a ping."),
    ISP_EDGE: N_(
        "Primeiro equipamento da operadora: perda aqui costuma ser limitação, não defeito."
    ),
}


def describe(flag: str) -> str:
    return tr(DESCRIPTIONS[flag]) if flag in DESCRIPTIONS else flag
