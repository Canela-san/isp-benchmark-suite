"""Names shown to people for the closed vocabularies, and the one-line description of a
scenario. Shared by the command line, the reports and the app."""

from __future__ import annotations

from ispbench.domain import AccessTech, Medium, Profile, Scenario, WifiStandard
from ispbench.i18n import N_, language, tr

MEDIUM_LABELS = {
    Medium.ETHERNET: N_("Cabo"),
    Medium.WIFI: N_("Wi-Fi"),
    Medium.CELLULAR: N_("Celular"),
    Medium.OTHER: N_("Outro"),
    Medium.ANY: N_("Todas as conexões"),
}
STANDARD_LABELS = {
    WifiStandard.WIFI4: "Wi-Fi 4",
    WifiStandard.WIFI5: "Wi-Fi 5",
    WifiStandard.WIFI6: "Wi-Fi 6",
    WifiStandard.WIFI6E: "Wi-Fi 6E",
    WifiStandard.WIFI7: "Wi-Fi 7",
}
ACCESS_LABELS = {
    AccessTech.FIBER: N_("Fibra"),
    AccessTech.CABLE: N_("Cabo coaxial"),
    AccessTech.DSL: N_("DSL"),
    AccessTech.FWA_4G: N_("4G residencial"),
    AccessTech.FWA_5G: N_("5G residencial"),
    AccessTech.SATELLITE: N_("Satélite"),
    AccessTech.RADIO: N_("Rádio"),
    AccessTech.OTHER: N_("Outra"),
}

PROFILE_LABELS = {
    Profile.QUICK: N_("Rápido"),
    Profile.STANDARD: N_("Padrão"),
    Profile.STABILITY: N_("Estabilidade"),
    Profile.LEGACY: N_("Ferramenta antiga"),
    Profile.LAN: N_("Rede local"),
    Profile.SWEEP: N_("Varredura"),
}


def describe(scenario: Scenario, connection: str | None = None) -> str:
    """One line with what the scenario declares, in the current language. ``connection``: the one
    in question, instead of the one declared."""
    parts = []
    if scenario.isp_name:
        parts.append(scenario.isp_name)
    if scenario.plan_down_mbps:
        plan = f"{scenario.plan_down_mbps:g}"
        if scenario.plan_up_mbps:
            plan += f"/{scenario.plan_up_mbps:g}"
        parts.append(tr("plano {plan} Mbps").format(plan=plan))
    if scenario.access_tech:
        parts.append(tr(ACCESS_LABELS[scenario.access_tech]))
    parts.append(
        connection or medium_text(scenario.medium, scenario.wifi_standard, scenario.wifi_band_ghz)
    )
    for extra in (scenario.router_label, scenario.location_label, scenario.device_label):
        if extra:
            parts.append(extra)
    return " · ".join(parts)


def medium_text(
    medium: Medium | None, standard: WifiStandard | None = None, band_ghz: float | None = None
) -> str:
    """``Cabo``, ``Wi-Fi 6E 6 GHz``, ``Wi-Fi 5 GHz``."""
    text = tr(MEDIUM_LABELS[medium or Medium.OTHER])
    band = ""
    if band_ghz:
        band = f"{band_ghz:g} GHz"
        if language() != "en":
            band = band.replace(".", ",")
    if standard:
        return f"{STANDARD_LABELS[standard]} ({band})" if band else STANDARD_LABELS[standard]
    return f"{text} {band}" if band else text


__all__ = [
    "ACCESS_LABELS",
    "MEDIUM_LABELS",
    "PROFILE_LABELS",
    "STANDARD_LABELS",
    "describe",
    "medium_text",
]
