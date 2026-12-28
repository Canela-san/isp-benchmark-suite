"""Profiles: how long each phase lasts (docs/plano/03-metodologia.md, 3.2 and 3.3)."""

from __future__ import annotations

from dataclasses import dataclass, replace

from ispbench.domain import Profile
from ispbench.i18n import N_


@dataclass(frozen=True, slots=True)
class ProfileSpec:
    profile: Profile
    idle_s: float
    """Idle latency phase (the long "stability" phase in the Stability profile)."""
    speed_s: float | None
    """Seconds per direction of the speed test; ``None`` skips it."""
    dns: bool
    route: bool
    route_at_start: bool = False
    speed_at_end: bool = False
    probe_interval_s: float = 1.0
    """One probe per second per target while idle, so destinations do not rate-limit us."""
    loaded_interval_s: float = 0.2
    """Five probes per second during the speed test (latency under load)."""
    warmup_s: float = 2.0
    sample_interval_s: float = 0.25
    streams: int = 6
    timeout_s: float = 2.0
    outage_s: float = 5.0
    dns_queries: int = 10
    https_requests: int = 5
    dns_interval_s: float = 1.0
    dns_new_names: int = 10
    """Rarely visited sites asked to each DNS, in the same time as ``dns_queries``."""
    path_hops: int = 8
    route_rounds: int = 3
    route_gap_s: float = 0.5
    around: bool = True
    """Count the other Wi-Fi networks at the end: a scan of some seconds."""
    patience_s: float = 0.0
    """How long the speed test waits while this computer uses the internet; 0 does not look."""
    look_s: float = 5.0
    """For how long the traffic is watched to say the network is free."""
    retry_s: float = 25.0
    """Between two looks."""
    signal_interval_s: float = 2.0
    """How often the strength of the Wi-Fi is read."""

    @property
    def dns_new_interval_s(self) -> float:
        return self.dns_queries * self.dns_interval_s / max(1, self.dns_new_names)

    @property
    def planned_s(self) -> float:
        """Rough length of a run, for the progress bar."""
        speed = 2 * (self.speed_s or 0) * (2 if self.speed_at_end else 1)
        dns = self.dns_queries * self.dns_interval_s if self.dns else 0
        route = (2 if self.route_at_start else 1) * 4 if self.route else 0
        around = 5 if self.around else 0  # only on Wi-Fi, but the profile does not know that
        return 6 + self.idle_s + speed + dns + route + around

    def scaled(self, factor: float) -> ProfileSpec:
        """The same profile with every duration multiplied by ``factor`` (tests and demos)."""
        return replace(
            self,
            idle_s=self.idle_s * factor,
            speed_s=None if self.speed_s is None else self.speed_s * factor,
            probe_interval_s=self.probe_interval_s * factor,
            loaded_interval_s=self.loaded_interval_s * factor,
            warmup_s=self.warmup_s * factor,
            sample_interval_s=self.sample_interval_s * factor,
            timeout_s=self.timeout_s * factor,
            outage_s=self.outage_s * factor,
            dns_interval_s=self.dns_interval_s * factor,
            route_gap_s=self.route_gap_s * factor,
            signal_interval_s=self.signal_interval_s * factor,
            patience_s=self.patience_s * factor,
            look_s=self.look_s * factor,
            retry_s=self.retry_s * factor,
        )

    def with_duration(self, minutes: float) -> ProfileSpec:
        """Stability profile of a chosen length (15 to 60 minutes)."""
        return replace(self, idle_s=minutes * 60)


PROFILES: dict[Profile, ProfileSpec] = {
    Profile.QUICK: ProfileSpec(
        Profile.QUICK,
        idle_s=10,
        speed_s=10,
        dns=True,
        route=False,
        dns_queries=5,
        https_requests=3,
    ),
    Profile.STANDARD: ProfileSpec(Profile.STANDARD, idle_s=180, speed_s=15, dns=True, route=True),
    Profile.STABILITY: ProfileSpec(
        Profile.STABILITY,
        idle_s=30 * 60,
        speed_s=15,
        dns=True,
        route=True,
        route_at_start=True,
        speed_at_end=True,
    ),
}

PROFILES[Profile.LAN] = ProfileSpec(
    Profile.LAN,
    idle_s=15,
    speed_s=10,
    dns=False,
    route=False,
    probe_interval_s=0.25,  # our own two computers: nobody to bother
    streams=4,
)

PROFILES[Profile.SWEEP] = ProfileSpec(
    Profile.SWEEP,
    idle_s=5,
    speed_s=5,
    dns=False,
    route=False,
    probe_interval_s=0.5,
    warmup_s=1.0,
    around=False,
    signal_interval_s=0.5,
)

DESCRIPTIONS: dict[Profile, str] = {
    Profile.QUICK: N_("Rápido: cerca de 1 minuto, latência, velocidade e DNS."),
    Profile.STANDARD: N_("Padrão: cerca de 4 minutos, com DNS e rota. A unidade das campanhas."),
    Profile.LAN: N_("Rede local: menos de 1 minuto, contra outro computador da casa."),
    Profile.SWEEP: N_("Varredura: cerca de 20 segundos em cada ponto da casa, para o mapa."),
    Profile.STABILITY: N_("Estabilidade: de 15 a 60 minutos, para achar quedas e picos."),
}
