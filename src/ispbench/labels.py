"""Names shown to people for the closed vocabularies, and the one-line description of a
scenario. Shared by the command line, the reports and the app."""

from __future__ import annotations

from ispbench.domain import AccessTech, Medium, Scenario, WifiStandard

MEDIUM_LABELS = {
    Medium.ETHERNET: "Cabo",
    Medium.WIFI: "Wi-Fi",
    Medium.CELLULAR: "Celular",
    Medium.OTHER: "Outro",
}
STANDARD_LABELS = {
    WifiStandard.WIFI4: "Wi-Fi 4",
    WifiStandard.WIFI5: "Wi-Fi 5",
    WifiStandard.WIFI6: "Wi-Fi 6",
    WifiStandard.WIFI6E: "Wi-Fi 6E",
    WifiStandard.WIFI7: "Wi-Fi 7",
}
ACCESS_LABELS = {
    AccessTech.FIBER: "Fibra",
    AccessTech.CABLE: "Cabo coaxial",
    AccessTech.DSL: "DSL",
    AccessTech.FWA_4G: "4G residencial",
    AccessTech.FWA_5G: "5G residencial",
    AccessTech.SATELLITE: "Satélite",
    AccessTech.RADIO: "Rádio",
    AccessTech.OTHER: "Outra",
}


def describe(scenario: Scenario) -> str:
    """One line with what the scenario declares."""
    parts = []
    if scenario.isp_name:
        parts.append(scenario.isp_name)
    if scenario.plan_down_mbps:
        plan = f"{scenario.plan_down_mbps:g}"
        if scenario.plan_up_mbps:
            plan += f"/{scenario.plan_up_mbps:g}"
        parts.append(f"plano {plan} Mbps")
    if scenario.access_tech:
        parts.append(ACCESS_LABELS[scenario.access_tech])
    medium = MEDIUM_LABELS[scenario.medium]
    if scenario.wifi_standard:
        medium = STANDARD_LABELS[scenario.wifi_standard]
    if scenario.wifi_band_ghz:
        medium += f" {scenario.wifi_band_ghz:g} GHz".replace(".", ",")
    parts.append(medium)
    for extra in (scenario.router_label, scenario.location_label, scenario.device_label):
        if extra:
            parts.append(extra)
    return " · ".join(parts)


__all__ = ["ACCESS_LABELS", "MEDIUM_LABELS", "STANDARD_LABELS", "describe"]
