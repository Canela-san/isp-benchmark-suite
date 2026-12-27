"""The catalog of measurement targets (docs/plano/03-metodologia.md, 3.5).

The catalog ships inside the package (``data/targets.toml``). Two targets are not in it because
they differ for every connection and are discovered on each run: the router (``gateway``) and the
ISP's first public hop (``isp-edge``).
"""

from __future__ import annotations

import ipaddress
import tomllib
from dataclasses import dataclass
from enum import StrEnum
from functools import cache
from importlib import resources
from typing import Any

from ispbench.domain import ProbeKind
from ispbench.i18n import N_, tr

GATEWAY = "gateway"
ISP_EDGE = "isp-edge"
PARTNER = "partner"
"""The other computer of a test of the home network (``ispbench.lan``)."""
DNS_SYSTEM = "dns-system"
DNS_PUBLIC = "dns-cloudflare"
PUBLIC_DNS = "1.1.1.1"
"""Address of ``DNS_PUBLIC``."""
DNS_SYSTEM_NEW = "dns-system-new"
"""The same servers, asked for sites few people open (``ispbench.probes.names``)."""
DNS_PUBLIC_NEW = "dns-cloudflare-new"
DNS_OWNERS = {
    "cloudflare": ("1.1.1.", "1.0.0.", "2606:4700:4700:"),
    "google": ("8.8.8.8", "8.8.4.4", "2001:4860:4860:"),
    "quad9": ("9.9.9.", "149.112.112.", "2620:fe:"),
    "opendns": ("208.67.222.", "208.67.220.", "2620:119:"),
    "adguard": ("94.140.14.", "94.140.15.", "2a10:50c0:"),
}


def dns_owner(address: str | None, gateway: str | None) -> str | None:
    """Who answers for the DNS in use: ``router``, one of ``DNS_OWNERS`` or ``other`` (most often
    the ISP)."""
    if address is None:
        return None
    for owner, starts in DNS_OWNERS.items():
        if address.startswith(starts):
            return owner
    if address == gateway or not ipaddress.ip_address(address).is_global:
        return "router"
    return "other"


class Category(StrEnum):
    LOCAL = "local"
    ACCESS = "access"
    REFERENCE = "reference"
    NATIONAL = "national"
    CLOUD = "cloud"
    GAMES = "games"
    INTERNATIONAL = "international"
    WEB = "web"


@dataclass(frozen=True, slots=True)
class Target:
    id: str
    label: str
    category: Category
    hosts: tuple[str, ...]
    hosts_v6: tuple[str, ...] = ()
    probes: tuple[ProbeKind, ...] = (ProbeKind.ICMP,)
    tcp_port: int | None = None
    https_path: str = "/"
    enabled: bool = True
    note: str = ""

    def __post_init__(self) -> None:
        if not self.hosts:
            raise ValueError(f"target {self.id} has no host")
        if ProbeKind.TCP in self.probes and self.tcp_port is None:
            raise ValueError(f"target {self.id} probes TCP without a port")

    @property
    def is_reference(self) -> bool:
        return self.category is Category.REFERENCE


@dataclass(frozen=True, slots=True)
class Catalog:
    version: int
    targets: tuple[Target, ...]

    def get(self, target_id: str) -> Target:
        for target in self.targets:
            if target.id == target_id:
                return target
        raise KeyError(target_id)

    @property
    def enabled(self) -> tuple[Target, ...]:
        return tuple(t for t in self.targets if t.enabled)

    @property
    def references(self) -> tuple[Target, ...]:
        return tuple(t for t in self.enabled if t.is_reference)


LABELS: dict[str, str] = {
    GATEWAY: N_("Seu roteador"),
    ISP_EDGE: N_("Rede da operadora"),
    PARTNER: N_("Computador parceiro"),
    DNS_SYSTEM: N_("DNS do sistema"),
    DNS_PUBLIC: N_("DNS público (Cloudflare)"),
    DNS_SYSTEM_NEW: N_("DNS do sistema, sites menos visitados"),
    DNS_PUBLIC_NEW: N_("DNS público (Cloudflare), sites menos visitados"),
}


def _target(raw: dict[str, Any]) -> Target:
    return Target(
        id=str(raw["id"]),
        label=str(raw["label"]),
        category=Category(raw["category"]),
        hosts=tuple(raw["hosts"]),
        hosts_v6=tuple(raw.get("hosts_v6", ())),
        probes=tuple(ProbeKind(p) for p in raw.get("probes", ("icmp",))),
        tcp_port=raw.get("tcp_port"),
        https_path=str(raw.get("https_path", "/")),
        enabled=bool(raw.get("enabled", True)),
        note=str(raw.get("note", "")),
    )


def parse_catalog(text: str) -> Catalog:
    data = tomllib.loads(text)
    targets = tuple(_target(raw) for raw in data.get("target", ()))
    ids = [t.id for t in targets]
    if len(ids) != len(set(ids)):
        raise ValueError("duplicate target ids in the catalog")
    if {GATEWAY, ISP_EDGE, PARTNER} & set(ids):
        raise ValueError("gateway and isp-edge are discovered, not listed")
    return Catalog(version=int(data["catalog_version"]), targets=targets)


@cache
def builtin_catalog() -> Catalog:
    text = resources.files("ispbench.data").joinpath("targets.toml").read_text(encoding="utf-8")
    return parse_catalog(text)


def label(target_id: str) -> str:
    """The name shown in the interface, for catalog and discovered targets alike."""
    if target_id in LABELS:
        return tr(LABELS[target_id])
    try:
        return builtin_catalog().get(target_id).label
    except KeyError:
        return target_id
